"""Algorithmes Processing du fournisseur « StreetCam2Panoramax ».

Toute la logique metier est dans `core/` (Python pur) ; ces algorithmes ne font que l'adapter a QGIS :
parametres, avancement, annulation, couches de sortie. Ils sont donc utilisables dans la boite a outils,
le modeleur graphique, le traitement par lots et `qgis_process`. L'assistant du plugin les lance lui aussi.
"""
from __future__ import annotations

import json
import os
import time
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from qgis.core import (QgsProcessingParameterRasterLayer, Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsFeatureSink, QgsField, QgsFields,
                       QgsGeometry, QgsPointXY, QgsProcessing, QgsProcessingAlgorithm, QgsProcessingException,
                       QgsCoordinateTransform, QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterBoolean, QgsProcessingParameterDefinition, QgsProcessingParameterEnum, QgsProcessingParameterFeatureSink,
                       QgsProcessingParameterFile, QgsProcessingParameterFileDestination,
                       QgsProcessingParameterFolderDestination, QgsProcessingUtils,
                       QgsCategorizedSymbolRenderer, QgsRendererCategory, QgsLineSymbol,
                       QgsSimpleLineSymbolLayer, QgsProcessingLayerPostProcessorInterface,
                       QgsProcessingParameterMultipleLayers, QgsProcessingParameterNumber,
                       QgsProcessingParameterString, QgsProcessingOutputNumber, QgsProcessingOutputString,
                       QgsProcessingOutputFolder, QgsProcessingParameterPoint, QgsWkbTypes, QgsSettings)
from qgis.PyQt.QtCore import QMetaType, Qt, QVariant
from qgis.PyQt.QtGui import QColor

from . import external, qt_sharpness
from .core import __version__, attitude, calibration, catalog, curation, geocodage, itineraire, lens, meteo, outing, precheck, retag, review, service, services_velo, tags as pano_tags, terrain
from .core.auth import login
from .core.export import frames_geojson, quality_summary, track_geojson
from .core.history import UploadHistory
from .core.panoramax_api import ApiError, PanoramaxClient, licence_for, normalize_url
from .qgis_io import ServiceKeys, QgisTokenStore, QgisTransport, history_path

VISIBILITIES = [None, "owner-only", "logged-only", "anyone"]
VISIBILITY_LABELS = ["Par défaut (compte / instance)", "Moi seul",
                     "Utilisateurs connectés", "Tout le monde"]
WGS84 = "EPSG:4326"
VIDEO_FILTER = "Vidéos (*.mp4 *.MP4 *.mov *.MOV *.glv *.GLV *.insv *.INSV *.360)"
TRACK_FILTER = "Traces (*.gpx *.GPX *.fit *.FIT)"
if Qgis.QGIS_VERSION_INT >= 33800:  # types des champs : QMetaType (seul valable avec Qt6)
    BOOL, INTEGER = QMetaType.Type.Bool, QMetaType.Type.LongLong
    REAL, TEXT = QMetaType.Type.Double, QMetaType.Type.QString
else:
    BOOL, INTEGER, REAL, TEXT = QVariant.Bool, QVariant.LongLong, QVariant.Double, QVariant.String
TRANSPORT_LABELS = ["Non renseigné", "À pied", "À vélo", "En voiture"]  # meme ordre que tags.TRANSPORTS


# ---------------------------------------------------------------- outils communs --

def _field_type(value):
    if isinstance(value, bool):
        return BOOL
    if isinstance(value, int):
        return INTEGER
    if isinstance(value, float):
        return REAL
    return TEXT


def rows_from_geojson(data: dict) -> List[tuple]:
    """FeatureCollection -> [(proprietes scalaires, QgsGeometry|None)]."""
    rows = []
    for feat in (data or {}).get("features", []):
        props = {}
        for k, v in (feat.get("properties") or {}).items():
            props[k] = v if isinstance(v, (str, int, float, bool)) or v is None else json.dumps(v, ensure_ascii=False)
        if feat.get("id") is not None:
            props.setdefault("id", str(feat["id"]))
        g = feat.get("geometry")
        geom = None
        if g and g.get("type") == "Point":
            geom = QgsGeometry.fromPointXY(QgsPointXY(g["coordinates"][0], g["coordinates"][1]))
        elif g and g.get("type") == "LineString":
            geom = QgsGeometry.fromPolylineXY([QgsPointXY(c[0], c[1]) for c in g["coordinates"]])
        rows.append((props, geom))
    return rows


class PanoramaxAlgorithm(QgsProcessingAlgorithm):
    """Base : metadonnees communes, client authentifie, sorties vectorielles."""

    GROUP = ("compte", "0. Compte")
    NAME = ""
    TITLE = ""
    HELP = ""
    NEEDS_TOKEN = False

    # decimales affichees dans la fenetre du traitement (QGIS en montre six par defaut)
    DECIMALS = {"DETOUR": 0, "OFFSET_MS": 0, "HEADING_OFFSET": 0, "TRIM_START": 0, "TRIM_END": 0, "MIN_SCORE": 0,
                "CLOCK_OFFSET": 0, "START_M": 0, "END_M": 0, "RATIO": 2}

    def addParameter(self, parameter, *args):
        if (isinstance(parameter, QgsProcessingParameterNumber)
                and parameter.dataType() == QgsProcessingParameterNumber.Type.Double):
            parameter.setMetadata({"widget_wrapper": {"decimals": self.DECIMALS.get(parameter.name(), 1)}})
        return super().addParameter(parameter, *args)

    def name(self):
        return self.NAME

    def displayName(self):
        return self.TITLE

    def group(self):
        return self.GROUP[1]

    def groupId(self):
        return self.GROUP[0]

    def shortHelpString(self):
        return self.HELP

    def helpUrl(self):
        from .external import doc_url

        return doc_url("algorithmes/")

    def tags(self):
        return ["panoramax", "gopro", "photo360", "street-level"]

    def createInstance(self):
        return type(self)()

    # -- parametres communs
    def add_instance_params(self):
        self.addParameter(QgsProcessingParameterString(
            "INSTANCE", "Instance Panoramax (ign, osm-fr ou URL)",
            defaultValue=QgsSettings().value("streetcam2panoramax/instance", "ign")))
        p = QgsProcessingParameterString("TOKEN", "Jeton (sinon : celui enregistré dans QGIS)", optional=True)
        p.setFlags(p.flags() | QgsProcessingParameterDefinition.Flag.FlagAdvanced)
        self.addParameter(p)

    def prepareAlgorithm(self, parameters, context, feedback):
        # Thread principal : c'est ici que le mot de passe maitre de QGIS peut etre demande.
        if self.NEEDS_TOKEN and not self.parameterAsString(parameters, "TOKEN", context):
            am = QgsApplication.authManager()
            if not am.masterPasswordIsSet() and not am.setMasterPassword(True):
                feedback.reportError("Mot de passe maître QGIS non saisi : impossible de lire le jeton enregistre.", True)
                return False
        return True

    def client(self, parameters, context, need_token=True) -> PanoramaxClient:
        url = normalize_url(self.parameterAsString(parameters, "INSTANCE", context))
        client = PanoramaxClient(url, transport=QgisTransport())
        client.token = self.parameterAsString(parameters, "TOKEN", context) or QgisTokenStore().load(url)
        if need_token and not client.token:
            raise QgsProcessingException(
                "Non connecté à %s : lancez d'abord « Se connecter à Panoramax » (ou fournissez un jeton)." % url)
        return client

    def history(self) -> UploadHistory:
        return UploadHistory(history_path())

    # -- sorties vectorielles
    def add_sink(self, name, description, geometry_type, optional=True):
        self.addParameter(QgsProcessingParameterFeatureSink(name, description, geometry_type, optional=optional,
                                                            createByDefault=not optional))

    def fill_sink(self, parameters, context, name, geometry_type, rows) -> Dict[str, str]:
        """Remplit la sortie `name` si elle est demandee. Les champs sont deduits des proprietes."""
        if name not in parameters or parameters[name] is None:
            return {}
        keys: Dict[str, int] = {}
        for props, _ in rows:
            for k, v in props.items():
                kind = _field_type(v) if v is not None else None
                if k not in keys:
                    keys[k] = kind or TEXT
                elif kind is not None and kind != keys[k]:
                    keys[k] = REAL if {keys[k], kind} == {INTEGER, REAL} else TEXT
        fields = QgsFields()
        for k, t in keys.items():
            fields.append(QgsField(k, t))
        sink, dest = self.parameterAsSink(parameters, name, context, fields, geometry_type,
                                          QgsCoordinateReferenceSystem(WGS84))
        if sink is None:
            return {}
        for props, geom in rows:
            f = QgsFeature(fields)
            if geom is not None:
                f.setGeometry(geom)
            f.setAttributes([props.get(k) for k in keys])
            sink.addFeature(f, QgsFeatureSink.Flag.FastInsert)
        return {name: dest}


def _folder(self, parameters, context, name="FOLDER"):
    path = self.parameterAsString(parameters, name, context)
    if not path or not os.path.isdir(path):
        raise QgsProcessingException("Dossier introuvable : %s" % path)
    return path


# ----------------------------------------------------------------------- compte --

class LoginAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "login", "Se connecter à Panoramax", ("compte", "0. Compte")
    HELP = ("Ouvre le navigateur pour valider la connexion à l'instance, puis range le jeton dans le gestionnaire "
            "d'authentification de QGIS (chiffré par le mot de passe maître). À faire une fois par instance.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterString(
            "INSTANCE", "Instance Panoramax (ign, osm-fr ou URL)", defaultValue=QgsSettings().value("streetcam2panoramax/instance", "ign")))
        self.addOutput(QgsProcessingOutputString("USER", "Utilisateur connecté"))

    def prepareAlgorithm(self, parameters, context, feedback):
        am = QgsApplication.authManager()
        if not am.masterPasswordIsSet() and not am.setMasterPassword(True):
            feedback.reportError("Mot de passe maître QGIS requis pour enregistrer le jeton.", True)
            return False
        return True

    def processAlgorithm(self, parameters, context, feedback):
        import webbrowser

        client = self.client(parameters, context, need_token=False)

        class Mem:
            token = None

            def save(self, api_url, token, token_id="", user=""):
                self.token = token

        mem = Mem()

        def sleep(seconds):
            if feedback.isCanceled():
                raise QgsProcessingException("Connexion annulée.")
            time.sleep(seconds)

        def open_browser(url):
            feedback.pushInfo("Validez la connexion dans le navigateur : %s" % url)
            webbrowser.open(url)

        try:
            user = login(client, mem, open_browser, sleep=sleep)
        except Exception as e:
            raise QgsProcessingException("Échec de la connexion : %s" % e)
        QgisTokenStore().save(client.base_url, mem.token, user=user.get("name", ""))
        QgsSettings().setValue("streetcam2panoramax/instance", self.parameterAsString(parameters, "INSTANCE", context))
        feedback.pushInfo("Connecté en tant que %s." % user.get("name", "?"))
        return {"USER": user.get("name", "")}


# ------------------------------------------------------------------------ video --

class InspectVideoAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "inspect_video", "Vérifier le GPS d'une vidéo", ("video", "1. Vidéo")
    HELP = ("Lit le GPS enregistré dans la vidéo (GoPro, piste CAMM, Insta360) et produit la trace. Sans GPS "
            "exploitable, fournissez une trace GPX (téléphone, montre) ou FIT (caméra Garmin) : elle est calée sur "
            "l'horloge de la caméra.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("VIDEO", "Vidéo", fileFilter=VIDEO_FILTER))
        self.addParameter(QgsProcessingParameterFile("GPX", "Trace (GPX, ou FIT Garmin) si la vidéo n'a pas de GPS", optional=True, fileFilter=TRACK_FILTER))
        self.addParameter(QgsProcessingParameterNumber("OFFSET_MS", "Décalage trace/video (ms)",
                                                       QgsProcessingParameterNumber.Type.Double, 0.0))
        self.addParameter(QgsProcessingParameterNumber(
            "MAX_DOP", "Précision GPS exigée (DOP maximal : plus grand = plus tolerant)",
            QgsProcessingParameterNumber.Type.Double, 5.0, minValue=1.0, maxValue=50.0))
        self.addParameter(QgsProcessingParameterString(
            "START", "Début de la vidéo (UTC, ex. 2026-12-03T08:00:00Z) si le fichier ne le dit pas", optional=True))
        self.add_sink("TRACK", "Trace GPS", QgsProcessing.TypeVectorLine, optional=False)
        self.addOutput(QgsProcessingOutputString("REPORT", "Compte rendu"))
        self.addOutput(QgsProcessingOutputNumber("DISTANCE_M", "Distance (m)"))

    def processAlgorithm(self, parameters, context, feedback):
        video = self.parameterAsString(parameters, "VIDEO", context)
        gpx = self.parameterAsString(parameters, "GPX", context) or None
        try:
            r = service.resolve_track(video, gpx=gpx, offset_ms=self.parameterAsDouble(parameters, "OFFSET_MS", context),
                                      max_dop=self.parameterAsDouble(parameters, "MAX_DOP", context),
                                      start_utc=self.parameterAsString(parameters, "START", context).strip() or None)
        except (service.TrackError, ValueError) as e:
            raise QgsProcessingException(str(e))
        q = quality_summary(r.raw, r.points)
        lines = ["%s  [%s, trace %s]" % (os.path.basename(video), r.device or "?", r.source)]
        lines += ["  - " + n for n in r.notes]
        lines.append("  échantillons : %d, utilisables : %d, distance : %.0f m" % (q["samples"], q["kept"], q["length_m"]))
        report = "\n".join(lines)
        feedback.pushInfo(report)
        out = self.fill_sink(parameters, context, "TRACK", QgsWkbTypes.Type.LineString,
                             rows_from_geojson(track_geojson(r.points, os.path.basename(video))))
        out.update({"REPORT": report, "DISTANCE_M": round(q["length_m"])})
        return out


class ExtractVideoAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "extract_video", "Extraire des images d'une vidéo", ("video", "1. Vidéo")
    HELP = ("Extrait une image géolocalisée tous les N mètres le long du trajet (GPS de la caméra, ou trace GPX de "
            "secours), puis écarte les images floues. Le décodage vidéo est confie à l'outil externe "
            "<i>streetcam2panoramax</i> (à installer une fois : voir l'onglet Configuration de l'assistant) ; il tourne en "
            "arrière-plan et l'avancement est suivi ici.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterMultipleLayers("VIDEOS", "Video(s)", QgsProcessing.TypeFile))
        self.addParameter(QgsProcessingParameterFile("GPX", "Trace (GPX, ou FIT Garmin) si la vidéo n'a pas de GPS", optional=True, fileFilter=TRACK_FILTER))
        self.addParameter(QgsProcessingParameterNumber("EVERY", "Une image tous les (m)",
                                                       QgsProcessingParameterNumber.Type.Double, 5.0, minValue=1.0))
        self.addParameter(QgsProcessingParameterNumber("OFFSET_MS", "Décalage trace/video (ms)",
                                                       QgsProcessingParameterNumber.Type.Double, 0.0))
        self.addParameter(QgsProcessingParameterBoolean("BLUR_FILTER", "Écarter les images floues", True))
        self.addParameter(QgsProcessingParameterNumber(
            "MAX_DOP", "Précision GPS exigée (DOP maximal : plus grand = plus tolerant)",
            QgsProcessingParameterNumber.Type.Double, 5.0, minValue=1.0, maxValue=50.0))
        self.addParameter(QgsProcessingParameterNumber(
            "HEADING_OFFSET", "Orientation de la caméra (degrés : 0 avant, 90 droite, 180 arrière, -90 gauche)",
            QgsProcessingParameterNumber.Type.Double, 0.0, minValue=-180.0, maxValue=360.0))
        for name, label in (("TRIM_START", "Ne rien extraire sur les premiers mètres (domicile...)"),
                            ("TRIM_END", "Ne rien extraire sur les derniers mètres")):
            self.addParameter(QgsProcessingParameterNumber(name, label, QgsProcessingParameterNumber.Type.Double,
                                                           0.0, minValue=0.0))
        for name, label in (("MAKE", "Marque de la caméra (vide : GoPro reconnue automatiquement)"),
                            ("MODEL", "Modèle de la caméra (vide : lu dans la vidéo GoPro)")):
            self.addParameter(QgsProcessingParameterString(name, label, optional=True))
        self.addParameter(QgsProcessingParameterString(
            "PYTHON", "Python de l'outil (vide = détection automatique)", optional=True))
        self.addParameter(QgsProcessingParameterString(
            "START", "Début de la vidéo (UTC, ex. 2026-12-03T08:00:00Z) si le fichier ne le dit pas", optional=True))
        self.addParameter(QgsProcessingParameterFolderDestination("OUTPUT_FOLDER", "Dossier des images"))
        self.add_sink("IMAGES", "Images (points)", QgsProcessing.TypeVectorPoint)
        self.addOutput(QgsProcessingOutputNumber("COUNT", "Nombre d'images"))

    def processAlgorithm(self, parameters, context, feedback):
        videos = self.parameterAsFileList(parameters, "VIDEOS", context)
        if not videos:
            raise QgsProcessingException("Aucune vidéo choisie.")
        out = self.parameterAsString(parameters, "OUTPUT_FOLDER", context)
        diag = external.diagnose(self.parameterAsString(parameters, "PYTHON", context))
        if not diag["ready"]:
            raise QgsProcessingException(
                "L'outil d'extraction n'est pas installé (streetcam2panoramax[extract] dans un Python 3.10+). "
                "Voir l'onglet Configuration de l'assistant StreetCam2Panoramax.")
        found = diag["info"].get("streetcam2panoramax_cli")
        if found != __version__:
            feedback.pushWarning("Outil d'extraction %s, extension %s : mettez l'outil à jour (onglet Configuration)."
                                 % (found, __version__))
        args = ["extract"] + list(videos) + ["-o", out, "--every", "%g" % self.parameterAsDouble(parameters, "EVERY", context)]
        gpx = self.parameterAsString(parameters, "GPX", context)
        if gpx:
            args += ["--gpx", gpx]
        off = self.parameterAsDouble(parameters, "OFFSET_MS", context)
        if off:
            args += ["--offset-ms", "%g" % off]
        heading = self.parameterAsDouble(parameters, "HEADING_OFFSET", context)
        if heading:
            args += ["--heading-offset", "%g" % heading]
        max_dop = self.parameterAsDouble(parameters, "MAX_DOP", context)
        if max_dop != 5.0:
            args += ["--max-dop", "%g" % max_dop]
        if not self.parameterAsBool(parameters, "BLUR_FILTER", context):
            args.append("--no-blur-filter")
        start = self.parameterAsString(parameters, "START", context).strip()
        if start:
            args += ["--start", start]
        for name, option in (("TRIM_START", "--trim-start"), ("TRIM_END", "--trim-end")):
            meters = self.parameterAsDouble(parameters, name, context)
            if meters > 0:
                args += [option, "%g" % meters]
        for name, option in (("MAKE", "--make"), ("MODEL", "--model")):
            text = self.parameterAsString(parameters, name, context).strip()
            if text:
                args += [option, text]
        code, tail = external.run_blocking(
            diag["cmd"], args, on_line=feedback.pushInfo,
            on_progress=lambda d, n: feedback.setProgress(100.0 * d / n if n else 0),
            should_cancel=feedback.isCanceled)
        if code is None:
            raise QgsProcessingException("Extraction annulée.")
        if code != 0:
            raise QgsProcessingException("L'outil d'extraction a échoué (code %s) :\n%s" % (code, "\n".join(tail)))
        rows, count = [], 0
        gj = os.path.join(out, "images.geojson")
        if os.path.exists(gj):
            with open(gj, encoding="utf-8") as f:
                data = json.load(f)
            rows = rows_from_geojson(data)
            count = len(rows)
        res = self.fill_sink(parameters, context, "IMAGES", QgsWkbTypes.Type.Point, rows)
        res.update({"OUTPUT_FOLDER": out, "COUNT": count})
        return res


# ----------------------------------------------------------------------- images --

class CameraHeightAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "camera_height", "Noter la hauteur de la caméra", ("images", "2. Photos")
    HELP = ("Hauteur mesurée au mètre, de l'objectif au sol, caméra en place. Elle est gardée dans "
            "<i>calibration.json</i> à côté des photos et jointe à l'envoi (tag <i>camera:height</i>). Elle vaut pour "
            "toutes les photos du dossier : un autre montage de la caméra demande un autre dossier. 0 : la retirer. "
            "Les photos ne sont pas modifiées.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.addParameter(QgsProcessingParameterNumber("HEIGHT", "Hauteur de la caméra (m ; 0 : retirer)",
                                                       QgsProcessingParameterNumber.Type.Double, 0.0, minValue=0.0,
                                                       maxValue=5.0))
        self.addOutput(QgsProcessingOutputNumber("COUNT", "Photos concernées"))

    def processAlgorithm(self, parameters, context, feedback):
        files = service.jpeg_files(_folder(self, parameters, context))
        meters = self.parameterAsDouble(parameters, "HEIGHT", context)
        if not files:
            raise QgsProcessingException("Aucune image dans ce dossier.")
        try:
            count = calibration.set_height(files, meters) if meters else calibration.remove_height(files)
        except (OSError, ValueError) as e:
            raise QgsProcessingException(str(e))
        feedback.pushInfo("Hauteur %s : %d photo(s)." % ("%.2f m notée" % meters if meters else "retirée", count))
        return {"COUNT": count}


def _photo(self, parameters, context):
    """(toutes les photos du dossier, celle demandee)."""
    folder = _folder(self, parameters, context)
    files = service.jpeg_files(folder)
    path = os.path.join(folder, os.path.basename(self.parameterAsString(parameters, "PHOTO", context)))
    if path not in files:
        raise QgsProcessingException("Photo absente du dossier : %s" % path)
    return files, path


def _terrain_parameter():
    return QgsProcessingParameterRasterLayer("TERRAIN", "Terrain (altitudes) ; vide : altimétrie de l'IGN", optional=True)


def _ground(self, parameters, context):
    """(lon, lat) -> altitudes : le raster choisi, sinon le service de la Géoplateforme."""
    layer = self.parameterAsRasterLayer(parameters, "TERRAIN", context) if "TERRAIN" in parameters else None
    if layer is None:
        transport = QgisTransport()
        return lambda points: terrain.altitudes(points, transport)
    provider = layer.dataProvider().clone()
    transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), layer.crs(), context.transformContext())

    def sample(points):
        out = []
        for lon, lat in points:
            value, found = provider.sample(transform.transform(QgsPointXY(lon, lat)), 1)
            out.append(float(value) if found else None)
        return out

    return sample


def _first(text):
    """« nom,u,v » d'une visée précédente, ou None."""
    if not text:
        return None
    name, u, v = text.rsplit(",", 2)
    return os.path.basename(name), float(u), float(v)


def _lens_parameter():
    return QgsProcessingParameterFile("LENS", "Objectif (cameras.json) ; vide : automatique", extension="json",
                                      optional=True)


class CalibrationStatusAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "calibration_status", "État du calage d'une sortie", ("images", "2. Photos")
    HELP = ("Ce que les photos d'un dossier porteront à l'envoi : objectif, hauteur de la caméra, repères et "
            "recalage, inclinaison. Le résultat est un texte JSON. Rien n'est modifié.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.addParameter(_lens_parameter())
        self.addOutput(QgsProcessingOutputString("RESULT", "État (JSON)"))

    def processAlgorithm(self, parameters, context, feedback):
        files = service.jpeg_files(_folder(self, parameters, context))
        chosen = self.parameterAsString(parameters, "LENS", context) or None
        try:
            status = calibration.status(files)
            refused = {}
            found = lens.detect(files, chosen, refused)
            tilts = attitude.tags(files)
        except (OSError, ValueError) as e:
            raise QgsProcessingException(str(e))
        sources = sorted({json.loads(t[0]["value"])["source"] for t in tilts.values()})
        status["objectif"] = {"photos": len(found), "texte": lens.describe(found, len(files)) if found else "",
                              "refus": lens.describe_refused(refused) if refused else ""}
        status["inclinaison"] = {"photos": len(tilts), "sources": sources}
        status["dossier"] = os.path.dirname(files[0]) if files else ""
        return {"RESULT": json.dumps(status, ensure_ascii=False)}


class MeasureHeightAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "measure_height", "Mesurer la hauteur de la caméra sur une photo", ("images", "2. Photos")
    METHODS = (calibration.BANDE, calibration.OBJET)
    HELP = ("Points visés dans la photo, en pixels depuis le coin haut gauche, « u,v » séparés par des "
            "points-virgules. Bande de passage piéton : deux points d'un même bord puis un point de l'autre bord. "
            "Objet connu : son pied puis son sommet. La hauteur retenue est la médiane des mesures du dossier ; elle "
            "part avec les photos (tag <i>camera:height</i>).")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.addParameter(QgsProcessingParameterString("PHOTO", "Nom de la photo"))
        self.addParameter(QgsProcessingParameterEnum("METHOD", "Ce qui est visé", ["Bande piétonne", "Objet connu"],
                                                     defaultValue=0))
        self.addParameter(QgsProcessingParameterString("POINTS", "Points visés (u,v;u,v)"))
        self.addParameter(QgsProcessingParameterNumber("SIZE", "Largeur de la bande ou hauteur de l'objet (m)",
                                                       QgsProcessingParameterNumber.Type.Double, 0.5, minValue=0.01))
        self.addParameter(_lens_parameter())
        self.addOutput(QgsProcessingOutputNumber("MEASURE", "Hauteur de cette mesure (m)"))
        self.addOutput(QgsProcessingOutputNumber("HEIGHT", "Hauteur retenue (m)"))

    def processAlgorithm(self, parameters, context, feedback):
        files, path = _photo(self, parameters, context)
        method = self.METHODS[self.parameterAsEnum(parameters, "METHOD", context)]
        try:
            points = [tuple(float(x) for x in point.split(",")) for point in
                      self.parameterAsString(parameters, "POINTS", context).split(";") if point.strip()]
            if any(len(point) != 2 for point in points):
                raise ValueError("Points à écrire « u,v;u,v ».")
            meters = calibration.measure_height(path, method, points,
                                                self.parameterAsDouble(parameters, "SIZE", context),
                                                self.parameterAsString(parameters, "LENS", context) or None, fetch=_ground(self, parameters, context))
            kept = calibration.add_measure(files, os.path.basename(path), method, meters, points)
        except (OSError, ValueError) as e:
            raise QgsProcessingException(str(e))
        feedback.pushInfo("Mesure : %.2f m. Hauteur retenue : %.2f m." % (meters, kept))
        return {"MEASURE": meters, "HEIGHT": kept}


class LocatePointAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "locate_point", "Situer un point du sol visé dans une photo", ("images", "2. Photos")
    HELP = ("Où tombe au sol le pixel visé : objectif, inclinaison, cap, hauteur de la caméra et profil du terrain "
            "(raster choisi, sinon altimétrie de l'IGN). Avec une première visée de la même marque depuis une autre "
            "photo (« nom,u,v »), les deux sont croisées, sans terrain ni hauteur. Rien n'est modifié.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.addParameter(QgsProcessingParameterString("PHOTO", "Nom de la photo"))
        self.addParameter(QgsProcessingParameterNumber("U", "Colonne (pixels)", QgsProcessingParameterNumber.Type.Double,
                                                       0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterNumber("V", "Ligne (pixels)", QgsProcessingParameterNumber.Type.Double,
                                                       0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterString("FIRST", "Première visée (nom,u,v)", "", optional=True))
        self.addParameter(_lens_parameter())
        self.addParameter(_terrain_parameter())
        self.addOutput(QgsProcessingOutputString("RESULT", "Point (JSON)"))

    def processAlgorithm(self, parameters, context, feedback):
        _files, path = _photo(self, parameters, context)
        try:
            found = calibration.locate(
                path, self.parameterAsDouble(parameters, "U", context), self.parameterAsDouble(parameters, "V", context),
                self.parameterAsString(parameters, "LENS", context) or None,
                _first(self.parameterAsString(parameters, "FIRST", context)), _ground(self, parameters, context))
        except (OSError, ValueError) as e:
            raise QgsProcessingException(str(e))
        return {"RESULT": json.dumps({"vise": found["vise"], "croise": bool(found.get("croise"))})}


class AddLandmarkAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "add_landmark", "Ajouter un repère de recalage", ("images", "2. Photos")
    HELP = ("Un élément au sol visé dans une photo (pixels) et le même élément pointé sur une vue de dessus de "
            "référence. L'écart donne le décalage des positions, qui part avec les photos (tags <i>position:shift</i> "
            "et <i>position:landmark</i>). Les photos et leurs coordonnées ne changent pas. La hauteur de la caméra "
            "doit être renseignée.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.addParameter(QgsProcessingParameterString("PHOTO", "Nom de la photo"))
        self.addParameter(QgsProcessingParameterNumber("U", "Élément dans la photo : colonne (pixels)",
                                                       QgsProcessingParameterNumber.Type.Double, 0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterNumber("V", "Élément dans la photo : ligne (pixels)",
                                                       QgsProcessingParameterNumber.Type.Double, 0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterPoint("TRUE", "Même élément sur la vue de dessus"))
        self.addParameter(QgsProcessingParameterString("REFERENCE", "Nom de la référence", "", optional=True))
        self.addParameter(QgsProcessingParameterString("FIRST", "Première visée (nom,u,v)", "", optional=True))
        self.addParameter(_lens_parameter())
        self.addParameter(_terrain_parameter())
        self.addOutput(QgsProcessingOutputString("ID", "Repère"))

    def processAlgorithm(self, parameters, context, feedback):
        files, path = _photo(self, parameters, context)
        true = self.parameterAsPoint(parameters, "TRUE", context, QgsCoordinateReferenceSystem("EPSG:4326"))
        try:
            entry = calibration.add_landmark(
                files, path, self.parameterAsDouble(parameters, "U", context),
                self.parameterAsDouble(parameters, "V", context), (true.x(), true.y()),
                self.parameterAsString(parameters, "REFERENCE", context),
                self.parameterAsString(parameters, "LENS", context) or None,
                _first(self.parameterAsString(parameters, "FIRST", context)), _ground(self, parameters, context))
        except (OSError, ValueError) as e:
            raise QgsProcessingException(str(e))
        feedback.pushInfo("Repère %s : décalage de %.2f m vers l'est, %.2f m vers le nord."
                          % (entry["id"], entry["e"], entry["n"]))
        return {"ID": entry["id"]}


class RemoveCalibrationAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "remove_calibration", "Retirer une mesure ou un repère", ("images", "2. Photos")
    HELP = "Retire une mesure de hauteur ou un repère de recalage, puis recalcule ce qui en dépend."

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.addParameter(QgsProcessingParameterEnum("KIND", "Quoi", ["Mesure de hauteur", "Repère"], defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber("NUMBER", "Numéro (mesure : rang à partir de 1 ; repère : r3 = 3)",
                                                       QgsProcessingParameterNumber.Type.Integer, 1, minValue=1))

    def processAlgorithm(self, parameters, context, feedback):
        files = service.jpeg_files(_folder(self, parameters, context))
        number = self.parameterAsInt(parameters, "NUMBER", context)
        if not files:
            raise QgsProcessingException("Aucune image dans ce dossier.")
        try:
            if self.parameterAsEnum(parameters, "KIND", context) == 0:
                calibration.remove_measure(files, number - 1)
            else:
                calibration.remove_landmark(files, "r%d" % number)
        except (OSError, ValueError) as e:
            raise QgsProcessingException(str(e))
        return {}


class FilterBlurAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "filter_blur", "Écarter les images floues", ("images", "2. Photos")
    HELP = ("Mesure la netteté de chaque JPEG (variance du Laplacien, bas de l'image ignoré) et déplace les images "
            "floues dans le sous-dossier <i>_flous</i> : une image est écartée si son score est sous le seuil absolu "
            "ou sous la moitié de celui de ses voisines. Rien n'est supprimé ; le détail est écrit dans sharpness.csv.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.addParameter(QgsProcessingParameterNumber("MIN_SCORE", "Seuil absolu de netteté",
                                                       QgsProcessingParameterNumber.Type.Double, 80.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterNumber("RATIO", "Ratio vs voisines (0 = désactivé)",
                                                       QgsProcessingParameterNumber.Type.Double, 0.5, minValue=0.0, maxValue=1.0))
        self.addParameter(QgsProcessingParameterBoolean("DRY_RUN", "Simulation (ne rien déplacer)", False))
        self.addOutput(QgsProcessingOutputNumber("REJECTED", "Images écartées"))
        self.addOutput(QgsProcessingOutputNumber("TOTAL", "Images mesurées"))
        self.addOutput(QgsProcessingOutputFolder("OUTPUT_FOLDER", "Dossier traite"))

    def processAlgorithm(self, parameters, context, feedback):
        folder = _folder(self, parameters, context)
        scorer = qt_sharpness.qt_sharpness_of_file if qt_sharpness.available() else None
        try:
            res = service.filter_folder(
                folder, ratio=self.parameterAsDouble(parameters, "RATIO", context),
                min_score=self.parameterAsDouble(parameters, "MIN_SCORE", context),
                apply=not self.parameterAsBool(parameters, "DRY_RUN", context),
                progress=lambda d, n: feedback.setProgress(100.0 * d / n if n else 0),
                should_cancel=feedback.isCanceled, scorer=scorer)
        except service.Cancelled:
            raise QgsProcessingException("Mesure interrompue.")
        except ImportError:
            raise QgsProcessingException("Ni numpy ni Pillow ne sont disponibles dans cette installation de QGIS.")
        bad = res["rejected"]
        feedback.pushInfo("%d images mesurées, floues : %d (détail : sharpness.csv)." % (res["total"], len(bad)))
        if res["unreadable"]:
            feedback.pushWarning("Fichiers illisibles, laissés en place : %s" % ", ".join(res["unreadable"][:10]))
        return {"REJECTED": len(bad), "TOTAL": res["total"], "OUTPUT_FOLDER": folder}


class GeotagAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "geotag", "Positionner des images avec une trace GPX", ("images", "2. Photos")
    HELP = ("Pour des images prises autrement (appareil photo, téléphone) : chaque image est rapprochée de la trace GPX "
            "par son heure de prise de vue. Les originaux ne sont jamais modifiés : le résultat est une copie, sans "
            "recompression, dans le dossier de sortie. Les images déjà positionnées sont recopiées telles quelles.")

    def initAlgorithm(self, config=None):
        from datetime import datetime

        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.addParameter(QgsProcessingParameterFile("GPX", "Trace (GPX ou FIT Garmin)", fileFilter=TRACK_FILTER))
        self.addParameter(QgsProcessingParameterNumber(
            "TZ", "Fuseau de l'heure des images par rapport à UTC (h)", QgsProcessingParameterNumber.Type.Double,
            datetime.now().astimezone().utcoffset().total_seconds() / 3600.0, minValue=-12.0, maxValue=14.0))
        self.addParameter(QgsProcessingParameterNumber(
            "CLOCK_OFFSET", "Avance de l'horloge de l'appareil (s)", QgsProcessingParameterNumber.Type.Double, 0.0))
        self.addParameter(QgsProcessingParameterBoolean("OVERWRITE", "Recalculer aussi les images déjà positionnées", False))
        self.addParameter(QgsProcessingParameterFolderDestination("OUTPUT_FOLDER", "Dossier des copies positionnées"))
        self.add_sink("IMAGES", "Images (points)", QgsProcessing.TypeVectorPoint)
        self.addOutput(QgsProcessingOutputNumber("TAGGED", "Images positionnées"))
        self.addOutput(QgsProcessingOutputNumber("OUTSIDE", "Images hors de la trace"))

    def processAlgorithm(self, parameters, context, feedback):
        try:
            from .core.geotag import geotag_folder, load_track
        except ImportError as e:
            raise QgsProcessingException(str(e))
        folder = _folder(self, parameters, context)
        out = self.parameterAsString(parameters, "OUTPUT_FOLDER", context)
        try:
            pts = load_track(self.parameterAsString(parameters, "GPX", context))
        except (OSError, ValueError) as e:
            raise QgsProcessingException("GPX illisible : %s" % e)
        if len(pts) < 2:
            raise QgsProcessingException("Le GPX contient moins de 2 points horodates.")
        try:
            res = geotag_folder(
                folder, out, pts, tz_hours=self.parameterAsDouble(parameters, "TZ", context),
                clock_offset_s=self.parameterAsDouble(parameters, "CLOCK_OFFSET", context),
                overwrite_gps=self.parameterAsBool(parameters, "OVERWRITE", context),
                progress=lambda d, n: feedback.setProgress(100.0 * d / n if n else 0), should_cancel=feedback.isCanceled)
        except service.Cancelled:
            raise QgsProcessingException("Positionnement interrompu.")
        except (ValueError, ImportError) as e:
            raise QgsProcessingException(str(e))
        for n in res.notes:
            feedback.pushInfo("  - " + n)
        feedback.pushInfo("Images : %d. Positionnées : %d, déjà positionnées : %d, hors de la trace : %d, sans heure : %d."
                          % (res.total, len(res.tagged), len(res.already_gps), len(res.outside_track), len(res.no_time)))
        if res.outside_track:
            feedback.pushWarning("Hors trace (vérifiez le fuseau et l'horloge) : %s" % ", ".join(res.outside_track[:5]))
        data = frames_geojson(res.tagged)
        if res.tagged:
            with open(os.path.join(out, "images.geojson"), "w", encoding="utf-8") as f:
                json.dump(data, f)
            with open(os.path.join(out, "track.geojson"), "w", encoding="utf-8") as f:
                json.dump(track_geojson(pts, "trace"), f)
        out_res = self.fill_sink(parameters, context, "IMAGES", QgsWkbTypes.Type.Point, rows_from_geojson(data))
        out_res.update({"OUTPUT_FOLDER": out, "TAGGED": len(res.tagged), "OUTSIDE": len(res.outside_track)})
        return out_res


class LoadFolderAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "load_folder", "Charger les photos d'un dossier", ("images", "2. Photos")
    HELP = ("Crée la couche des photos géolocalisées d'un dossier (extraction, caméra à GPS, smartphone, appareil "
            "360), avec leur cap, et la trace si le dossier en contient une. Rien n'est modifie.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.add_sink("IMAGES", "Images (points)", QgsProcessing.TypeVectorPoint, optional=False)
        self.add_sink("TRACK", "Trace", QgsProcessing.TypeVectorLine)
        self.addOutput(QgsProcessingOutputNumber("COUNT", "Nombre d'images"))
        self.addOutput(QgsProcessingOutputFolder("OUTPUT_FOLDER", "Dossier traite"))

    def processAlgorithm(self, parameters, context, feedback):
        folder = _folder(self, parameters, context)

        def read(name):
            path = os.path.join(folder, name)
            if not os.path.exists(path):
                return None
            with open(path, encoding="utf-8") as f:
                return json.load(f)

        data = read("images.geojson")
        if data is not None:  # les photos retirees ne sont plus affichees
            present = {os.path.basename(p) for p in service.jpeg_files(folder)}
            data["features"] = [f for f in data.get("features", []) if (f.get("properties") or {}).get("file") in present]
        if data is None:
            try:
                from .core.geotag import exif_geojson

                data = exif_geojson(folder)
            except ImportError as e:
                raise QgsProcessingException(str(e))
        rows = rows_from_geojson(data)
        if not rows:
            feedback.pushWarning("Aucune photo géolocalisée dans ce dossier.")
        res = self.fill_sink(parameters, context, "IMAGES", QgsWkbTypes.Type.Point, rows)
        res.update(self.fill_sink(parameters, context, "TRACK", QgsWkbTypes.Type.LineString,
                                  rows_from_geojson(read("track.geojson"))))
        res.update({"COUNT": len(rows), "OUTPUT_FOLDER": folder})
        return res


class RemovePhotosAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "remove_photos", "Retirer des photos avant l'envoi", ("images", "2. Photos")
    HELP = ("Écarte des photos de l'envoi : celles dont vous donnez le nom, et celles prises près du départ ou de "
            "l'arrivée (pour ne pas montrer votre domicile). Elles sont déplacées dans <i>_retirees</i>, rien n'est "
            "supprimé ; « Remettre » les ramène toutes.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.addParameter(QgsProcessingParameterString("FILES", "Noms des photos, séparés par ;", optional=True,
                                                       multiLine=True))
        for name, label in (("START_M", "Retirer les premiers mètres"), ("END_M", "Retirer les derniers mètres")):
            self.addParameter(QgsProcessingParameterNumber(name, label, QgsProcessingParameterNumber.Type.Double,
                                                           0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterBoolean("RESTORE", "Remettre toutes les photos retirées", False))
        self.addOutput(QgsProcessingOutputNumber("COUNT", "Photos retirées (ou remises)"))
        self.addOutput(QgsProcessingOutputString("FILES_MOVED", "Noms de ces photos"))
        self.addOutput(QgsProcessingOutputFolder("OUTPUT_FOLDER", "Dossier traite"))

    def processAlgorithm(self, parameters, context, feedback):
        folder = _folder(self, parameters, context)
        try:
            if self.parameterAsBool(parameters, "RESTORE", context):
                moved = curation.restore_photos(folder)
                feedback.pushInfo("%d photo(s) remise(s)." % len(moved))
            else:
                text = self.parameterAsString(parameters, "FILES", context).replace("\n", ";")
                names = [n.strip() for n in text.split(";") if n.strip()]
                start = self.parameterAsDouble(parameters, "START_M", context)
                end = self.parameterAsDouble(parameters, "END_M", context)
                unknown = [n for n in names if not os.path.isfile(os.path.join(folder, n))]
                if unknown:  # sans cela, une faute de frappe passe pour un succes
                    feedback.pushWarning("Photos introuvables dans le dossier : %s" % ", ".join(unknown[:10]))
                if start > 0 or end > 0:
                    names += curation.near_ends(folder, start, end)
                moved = curation.remove_photos(folder, names)
                feedback.pushInfo("%d photo(s) retirée(s) de l'envoi (dossier _retirees)." % len(moved))
        except (OSError, ValueError, ImportError) as e:
            raise QgsProcessingException(str(e))
        return {"COUNT": len(moved), "FILES_MOVED": ";".join(moved), "OUTPUT_FOLDER": folder}


class SyncTrackAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "sync_offset", "Caler une trace sur la vidéo", ("video", "1. Vidéo")
    HELP = ("Calcule le décalage à appliquer à une trace GPX ou FIT : donnez l'heure écrite dans une image extraite et "
            "l'endroit où elle a été prise. Le résultat se reporte dans « Décalage trace/video » avant de reprendre "
            "l'extraction.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("GPX", "Trace (GPX ou FIT Garmin)", fileFilter=TRACK_FILTER))
        self.addParameter(QgsProcessingParameterString("TIME", "Heure écrite dans l'image (UTC)"))
        self.addParameter(QgsProcessingParameterPoint("POINT", "Endroit où l'image a été prise"))
        self.addParameter(QgsProcessingParameterNumber("OFFSET_MS", "Décalage déjà appliqué (ms)",
                                                       QgsProcessingParameterNumber.Type.Double, 0.0))
        self.addOutput(QgsProcessingOutputNumber("NEW_OFFSET_MS", "Nouveau décalage (ms)"))

    def processAlgorithm(self, parameters, context, feedback):
        point = self.parameterAsPoint(parameters, "POINT", context, QgsCoordinateReferenceSystem(WGS84))
        try:
            when = datetime.fromisoformat(self.parameterAsString(parameters, "TIME", context).strip()
                                          .replace("Z", "+00:00").replace(" ", "T"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            from .core.geotag import load_track

            points = load_track(self.parameterAsString(parameters, "GPX", context))
            offset = curation.sync_offset(points, when, point.y(), point.x(),
                                          self.parameterAsDouble(parameters, "OFFSET_MS", context))
        except (OSError, ValueError) as e:
            raise QgsProcessingException(str(e))
        feedback.pushInfo("Décalage à appliquer : %d ms (%.1f s)." % (offset, offset / 1000.0))
        return {"NEW_OFFSET_MS": offset}


class CoverageAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "add_coverage", "Afficher la couverture Panoramax", ("compte", "0. Compte")
    HELP = ("Ajoute à la carte les séquences et photos publiques déjà présentes sur l'instance (tuiles vectorielles), "
            "pour voir ce qu'il reste à photographier.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterString(
            "INSTANCE", "Instance Panoramax (ign, osm-fr ou URL)",
            defaultValue=QgsSettings().value("streetcam2panoramax/instance", "ign")))
        self.addOutput(QgsProcessingOutputString("URL", "Adresse des tuiles"))

    def processAlgorithm(self, parameters, context, feedback):
        self.url = normalize_url(self.parameterAsString(parameters, "INSTANCE", context))
        return {"URL": self.url + "/api/map/{z}/{x}/{y}.mvt"}

    def postProcessAlgorithm(self, context, feedback):  # fil principal : on peut toucher au projet
        from . import layers

        if not layers.add_coverage(self.url, context.project()):
            feedback.reportError("La couche de couverture n'a pas pu être créée.")
        return {"URL": self.url + "/api/map/{z}/{x}/{y}.mvt"}


class TagPicturesAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "tag_pictures", "Ajouter des tags à des photos", ("images", "2. Photos")
    HELP = ("Ajoute des tags (clé=valeur) à certaines photos d'un dossier : ils seront envoyés avec elles. "
            "Ils sont gardes dans <i>panoramax_tags.json</i>. Exemples : osm|amenity=bench, osm|highway=street_lamp.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.addParameter(QgsProcessingParameterString(
            "FILES", "Noms des photos, séparés par ; (* = toutes)", multiLine=True))
        self.addParameter(QgsProcessingParameterString("TAGS", "Tags à ajouter (clé=valeur ; ...)", multiLine=True,
                                                       optional=True))
        self.addParameter(QgsProcessingParameterBoolean("CLEAR", "D'abord retirer les tags et cadres de ces photos",
                                                        False))
        self.addOutput(QgsProcessingOutputNumber("COUNT", "Photos modifiées"))
        self.addOutput(QgsProcessingOutputFolder("OUTPUT_FOLDER", "Dossier traite"))

    def processAlgorithm(self, parameters, context, feedback):
        folder = _folder(self, parameters, context)
        all_names = [os.path.basename(f) for f in service.jpeg_files(folder)]
        wanted = self.parameterAsString(parameters, "FILES", context).replace("\n", ";").split(";")
        wanted = [w.strip() for w in wanted if w.strip()]
        names = all_names if wanted == ["*"] else [n for n in wanted if n in all_names]
        if not names:
            raise QgsProcessingException("Aucune de ces photos n'est dans le dossier.")
        try:
            new = pano_tags.parse_tags(self.parameterAsString(parameters, "TAGS", context))
            if self.parameterAsBool(parameters, "CLEAR", context):
                pano_tags.clear(folder, names)
            if new:
                pano_tags.add_tags(folder, names, new)
        except ValueError as e:
            raise QgsProcessingException(str(e))
        feedback.pushInfo("%d photo(s) modifiée(s)." % len(names))
        return {"COUNT": len(names), "OUTPUT_FOLDER": folder}


# ------------------------------------------------------------------------ envoi --

class UploadAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "upload", "Envoyer des images sur Panoramax", ("envoi", "3. Envoi")
    HELP = ("Envoie tous les JPEG du dossier dans un nouveau lot, puis le termine. Un envoi interrompu reprend là où il "
            "s'etait arrête (relancer avec le même dossier). La licence appliquée est celle de l'instance ; le flou des "
            "visages et plaques est appliqué par le serveur. Premier essai : visibilité « moi seul ».")
    NEEDS_TOKEN = True

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.add_instance_params()
        self.addParameter(QgsProcessingParameterString("TITLE", "Titre de la séquence", optional=True))
        self.addParameter(QgsProcessingParameterEnum("VISIBILITY", "Visibilité", VISIBILITY_LABELS, defaultValue=1))
        self.addParameter(QgsProcessingParameterEnum("TRANSPORT", "Mode de déplacement", TRANSPORT_LABELS,
                                                     defaultValue=0))
        self.addParameter(QgsProcessingParameterString(
            "TAGS", "Autres tags de la séquence (clé=valeur, séparés par ;)", multiLine=True, optional=True))
        self.addParameter(QgsProcessingParameterBoolean(
            "WEATHER", "Ajouter la météo (position et date envoyées à Open-Meteo.com)", False))
        self.addParameter(QgsProcessingParameterFile(
            "LENS", "Modèle d'objectif (cameras.json OpenSfM / OpenDroneMap ; vide : automatique)",
            optional=True, fileFilter="JSON (*.json)"))
        self.addParameter(QgsProcessingParameterBoolean(
            "SKIP_REFUSED", "Ne pas envoyer les photos que le serveur refuserait (déjà envoyées, trop proches)", True))
        self.addOutput(QgsProcessingOutputString("UPLOAD_SET", "Identifiant du lot"))

    def processAlgorithm(self, parameters, context, feedback):
        folder = _folder(self, parameters, context)
        files = service.jpeg_files(folder)
        if not files:
            aside = os.path.join(folder, service.REJECT_DIR)
            flou = os.path.isdir(aside) and len(service.jpeg_files(aside))
            raise QgsProcessingException("Aucun JPEG dans %s.%s" % (folder, " Les %d photos ont été jugées floues : elles "
                                                                    "sont dans %s." % (flou, service.REJECT_DIR) if flou else ""))
        client = self.client(parameters, context)
        if self.parameterAsBool(parameters, "SKIP_REFUSED", context):
            found = precheck.refused(files, client.base_url, precheck.server_rules(client), self.history(),
                                     service.current_lot(folder))
            if found:
                feedback.pushInfo("Non envoyées, le serveur les refuserait : %s (%s)."
                                  % (precheck.describe(found), ", ".join(sorted(found)[:10])))
                files = [f for f in files if os.path.basename(f) not in found]
            if not files:
                raise QgsProcessingException("Aucune image à envoyer : le serveur les refuserait toutes.")
        vis = VISIBILITIES[self.parameterAsEnum(parameters, "VISIBILITY", context)]
        title = self.parameterAsString(parameters, "TITLE", context) or os.path.basename(os.path.normpath(folder))
        mode = self.parameterAsEnum(parameters, "TRANSPORT", context)
        try:
            semantics = pano_tags.sequence_tags(([""] + list(pano_tags.TRANSPORTS))[mode],
                                                self.parameterAsString(parameters, "TAGS", context))
            n_tagged, n_boxes = pano_tags.summary(folder, [os.path.basename(f) for f in files])
        except ValueError as e:
            raise QgsProcessingException(str(e))
        extra = {}
        if self.parameterAsBool(parameters, "WEATHER", context):
            try:
                weather = meteo.observe(files, QgisTransport())
                semantics, extra = meteo.merge(weather, semantics, pano_tags.load(folder))
            except (OSError, ValueError) as e:
                raise QgsProcessingException("Météo indisponible, rien n'a été envoyé : %s. Décochez la météo "
                                             "pour envoyer sans elle." % e)
            feedback.pushInfo("Météo : %s." % (weather.summary or "aucune donnée"))
            if weather.missing:
                feedback.pushWarning("%d photo(s) sans météo (position ou heure absente)." % weather.missing)
        lens_file = self.parameterAsString(parameters, "LENS", context).strip() or None
        refused_lens = {}
        try:
            objective = lens.describe(lens.detect(files, lens_file, refused_lens), len(files))
        except ValueError as e:
            raise QgsProcessingException(str(e))
        feedback.pushInfo("Objectif : %s." % (objective or "inconnu, envoi sans modèle de distorsion"))
        if refused_lens:
            feedback.pushWarning("Objectif refusé : %s. Ces photos partent sans ce modèle."
                                 % lens.describe_refused(refused_lens))
        feedback.pushInfo("Tags de la séquence : %s ; photos taguées : %d ; cadres : %d."
                          % (pano_tags.format_tags(semantics) or "aucun", n_tagged, n_boxes))
        feedback.pushInfo("Instance : %s ; licence : %s ; visibilité : %s ; %d images."
                          % (client.base_url, licence_for(client.base_url) or "inconnue", vis or "defaut", len(files)))
        try:
            us_id = service.upload_folder(
                client, folder, files, title, visibility=vis, semantics=semantics, history=self.history(),
                log=feedback.pushInfo,
                progress=lambda d, n: feedback.setProgress(100.0 * d / n if n else 0), should_cancel=feedback.isCanceled, extra=extra,
                lens_file=lens_file)
        except service.Cancelled as e:
            raise QgsProcessingException(str(e))
        except ApiError as e:
            raise QgsProcessingException("Erreur API : %s (relancez pour reprendre)." % e)
        self.history().update(client.base_url, us_id, visibility=vis or "")
        feedback.pushInfo("Envoi terminé : lot %s. Suivez le traitement avec « Lister mes envois »." % us_id)
        return {"UPLOAD_SET": us_id}


class CheckUploadAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "check_upload", "Vérifier un dossier avant l'envoi", ("envoi", "3. Envoi")
    HELP = ("Sans rien envoyer ni déplacer : photos que le serveur refuserait (déjà envoyées depuis ce poste, ou trop "
            "proches de la précédente), objectif reconnu dans les photos et, si demandé, météo des prises de vue.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.add_instance_params()
        self.addParameter(QgsProcessingParameterBoolean("SKIP_REFUSED", "Chercher les doublons", True))
        self.addParameter(QgsProcessingParameterFile(
            "LENS", "Modèle d'objectif (cameras.json ; vide : automatique)", optional=True, fileFilter="JSON (*.json)"))
        self.addParameter(QgsProcessingParameterBoolean(
            "WEATHER", "Chercher la météo (position et date envoyées à Open-Meteo.com)", False))
        self.addOutput(QgsProcessingOutputString("RESULT", "Compte rendu"))

    def processAlgorithm(self, parameters, context, feedback):
        folder = _folder(self, parameters, context)
        # aucun jeton necessaire : ne pas toucher au coffre de QGIS depuis la tache de fond
        client = PanoramaxClient(normalize_url(self.parameterAsString(parameters, "INSTANCE", context)),
                                 transport=QgisTransport())
        files = service.jpeg_files(folder)
        report = {"refused": {}}
        if self.parameterAsBool(parameters, "SKIP_REFUSED", context):
            try:
                report["refused"] = precheck.refused(files, client.base_url, precheck.server_rules(client),
                                                     self.history(), service.current_lot(folder))
            except OSError as e:
                raise QgsProcessingException("Contrôle des doublons impossible : %s" % e)
            files = [f for f in files if os.path.basename(f) not in report["refused"]]
        feedback.setProgress(30)
        lens_file = self.parameterAsString(parameters, "LENS", context).strip() or None
        try:
            refused_lens = {}
            found = lens.detect(files, lens_file, refused_lens)
            warped = {n: w for n, w in lens.warped_pictures(files).items() if n not in found}
            report.update(files=len(files), known=len(found), warped=len(warped),
                          warped_reasons=sorted(set(warped.values())),
                          chosen=any(origin == lens.CHOSEN for _camera, origin in found.values()),
                          lens=lens.describe(found, len(files)) if found else "",
                          refused_lens=lens.describe_refused(refused_lens))
        except (OSError, ValueError) as e:
            report["lens_error"] = str(e)
        feedback.setProgress(60)
        if files and self.parameterAsBool(parameters, "WEATHER", context):
            try:
                report["weather"] = meteo.observe(files, QgisTransport()).summary or "aucune donnée"
            except (OSError, ValueError) as e:
                report["weather_error"] = str(e)
        return {"RESULT": json.dumps(report, ensure_ascii=False)}


class OutingStatusAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "outing_status", "Avancement d'une sortie", ("gestion", "4. Suivi")
    HELP = ("Où en est un dossier d'images : extrait, netteté contrôlée, envoyé, publié. D'après le dossier et le journal "
            "des envois de ce poste.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier d'images", QgsProcessingParameterFile.Behavior.Folder))
        self.add_instance_params()
        self.addOutput(QgsProcessingOutputString("RESULT", "Étapes et prochaine action"))

    def processAlgorithm(self, parameters, context, feedback):
        folder = _folder(self, parameters, context)
        url = normalize_url(self.parameterAsString(parameters, "INSTANCE", context))
        return {"RESULT": json.dumps(outing.status(folder, self.history().all(url)), ensure_ascii=False)}


class WaitUploadAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "wait_upload", "Attendre le traitement d'un envoi", ("envoi", "3. Envoi")
    HELP = ("Attend que le serveur ait fini de traiter un lot (floutage, miniatures). A placer après l'envoi dans un "
            "modèle, avant de charger la séquence ou de lire les objets repérés.")
    NEEDS_TOKEN = True

    def initAlgorithm(self, config=None):
        self.add_instance_params()
        self.addParameter(QgsProcessingParameterString("UPLOAD_SET", "Identifiant du lot"))
        self.addParameter(QgsProcessingParameterNumber(
            "TIMEOUT", "Attente maximale (s)", QgsProcessingParameterNumber.Type.Integer, 900, minValue=0))
        self.addOutput(QgsProcessingOutputString("UPLOAD_SET", "Identifiant du lot"))
        self.addOutput(QgsProcessingOutputString("STATE", "État du lot"))
        self.addOutput(QgsProcessingOutputString("ERRORS", "Motifs des refus"))

    def processAlgorithm(self, parameters, context, feedback):
        client = self.client(parameters, context)
        us_id = self.parameterAsString(parameters, "UPLOAD_SET", context)
        timeout = self.parameterAsInt(parameters, "TIMEOUT", context)
        start = time.time()
        try:
            while True:
                us = client.get_upload_set(us_id)
                status, total = us.get("items_status") or {}, us.get("nb_items") or 0
                bad = (status.get("rejected") or 0) + (status.get("broken") or 0)
                if total:
                    feedback.setProgress(100.0 * ((status.get("prepared") or 0) + bad) / total)
                if us.get("ready") or (us.get("completed") and total and bad >= total):
                    break
                if time.time() - start >= timeout:
                    feedback.pushWarning("Attente maximale atteinte : le serveur n'a pas fini.")
                    break
                for _ in range(10):
                    if feedback.isCanceled():
                        raise QgsProcessingException("Attente interrompue.")
                    time.sleep(0.5)
            errors = service.with_errors(client, us)
        except ApiError as e:
            raise QgsProcessingException("Erreur API : %s" % e)
        state = service.state_label(us)
        feedback.pushInfo("Lot %s : %s" % (us_id, state))
        if errors:
            feedback.pushWarning(errors)
        return {"UPLOAD_SET": us_id, "STATE": state, "ERRORS": errors}


# ---------------------------------------------------------------------- gestion --

class ListUploadsAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "list_uploads", "Lister mes envois", ("gestion", "4. Suivi")
    HELP = "Liste vos lots (serveur + journal local) avec leur état, leur visibilité et leur dossier source."
    NEEDS_TOKEN = True

    def initAlgorithm(self, config=None):
        self.add_instance_params()
        self.add_sink("OUTPUT", "Envois", QgsProcessing.TypeVector, optional=False)
        self.addOutput(QgsProcessingOutputString("SERVER_ERROR", "Serveur indisponible (message)"))

    def processAlgorithm(self, parameters, context, feedback):
        client = self.client(parameters, context)
        trouble = []

        def warn(message):
            trouble.append(message)
            feedback.pushWarning(message)

        try:
            rows = service.list_rows(client, self.history(), log=warn)
        except ApiError as e:
            raise QgsProcessingException("Erreur API : %s" % e)
        history = self.history()
        for r in rows:
            history.update(client.base_url, r["id"], visibility=r["visibilite"] or "")
        table = [({"id": r["id"], "titre": r["titre"], "cree": r["cree"], "images": int(r["images"] or 0), "etat": r["etat"],
                   "visibilite": r["visibilite"], "sequences": ",".join(r["sequences"]), "dossier": r["dossier"],
                   "erreurs": r["erreurs"]}, None)
                 for r in rows]
        feedback.pushInfo("%d envoi(s)." % len(table))
        res = self.fill_sink(parameters, context, "OUTPUT", QgsWkbTypes.Type.NoGeometry, table)
        res["SERVER_ERROR"] = " ".join(trouble)
        return res


class SetVisibilityAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "set_visibility", "Changer la visibilité d'un envoi", ("gestion", "4. Suivi")
    HELP = "Change la visibilité d'un lot et de ses séquences. Rendre le lot public exige de cocher la confirmation."
    NEEDS_TOKEN = True

    def initAlgorithm(self, config=None):
        self.add_instance_params()
        self.addParameter(QgsProcessingParameterString("UPLOAD_SET", "Identifiant du lot"))
        self.addParameter(QgsProcessingParameterEnum("VISIBILITY", "Nouvelle visibilité", VISIBILITY_LABELS[1:], defaultValue=0))
        self.addParameter(QgsProcessingParameterBoolean("CONFIRM", "Je confirme la publication (si « Tout le monde »)", False))
        self.addOutput(QgsProcessingOutputString("UPLOAD_SET", "Identifiant du lot"))

    def processAlgorithm(self, parameters, context, feedback):
        client = self.client(parameters, context)
        vis = VISIBILITIES[1 + self.parameterAsEnum(parameters, "VISIBILITY", context)]
        if vis == "anyone" and not self.parameterAsBool(parameters, "CONFIRM", context):
            raise QgsProcessingException("Rendre le lot public demande de cocher la confirmation.")
        try:
            n = service.set_visibility(client, self.parameterAsString(parameters, "UPLOAD_SET", context), vis)
        except ApiError as e:
            raise QgsProcessingException("Modification refusée : %s" % e)
        feedback.pushInfo("Visibilité : %s (lot et %d séquence(s))." % (vis, n))
        return {"UPLOAD_SET": self.parameterAsString(parameters, "UPLOAD_SET", context)}


class PublishAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "publish_pictures", "Publier ou retirer des photos", ("gestion", "4. Suivi")
    HELP = ("Rend publiques, ou retire du public, toutes les photos d'un lot ou seulement certaines (identifiants "
            "séparés par des virgules). Les photos non choisies d'un lot prive sont masquées avant la publication.")
    NEEDS_TOKEN = True

    def initAlgorithm(self, config=None):
        self.add_instance_params()
        self.addParameter(QgsProcessingParameterString("UPLOAD_SET", "Identifiant du lot"))
        self.addParameter(QgsProcessingParameterString("PICTURES", "Photos (vide = tout le lot)", optional=True))
        self.addParameter(QgsProcessingParameterBoolean("PUBLIC", "Rendre public (sinon : retirer)", False))
        self.addParameter(QgsProcessingParameterBoolean("CONFIRM", "Je confirme la publication", False))
        self.addOutput(QgsProcessingOutputString("RESULT", "État des photos"))
        self.addOutput(QgsProcessingOutputString("UPLOAD_SET", "Identifiant du lot"))

    def processAlgorithm(self, parameters, context, feedback):
        public = self.parameterAsBool(parameters, "PUBLIC", context)
        if public and not self.parameterAsBool(parameters, "CONFIRM", context):
            raise QgsProcessingException("Cochez « Je confirme la publication » : les photos seront visibles de tous.")
        ids = [i.strip() for i in self.parameterAsString(parameters, "PICTURES", context).split(",") if i.strip()]
        client = self.client(parameters, context)
        try:
            state = service.publish(client, self.parameterAsString(parameters, "UPLOAD_SET", context), ids, public,
                                    progress=lambda d, t: feedback.setProgress(100.0 * d / t))
        except (ValueError, RuntimeError, ApiError) as e:
            raise QgsProcessingException(str(e))
        feedback.pushInfo("Photos publiques : %d / %d" % (state["public"], state["total"]))
        return {"RESULT": json.dumps(state), "UPLOAD_SET": self.parameterAsString(parameters, "UPLOAD_SET", context)}


class DeleteUploadAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "delete_upload", "Supprimer un envoi", ("gestion", "4. Suivi")
    HELP = ("Supprime un lot, ses images et ses séquences sur le serveur. IRRÉVERSIBLE : la case de confirmation est "
            "obligatoire. Les originaux de votre disque ne sont pas touches.")
    NEEDS_TOKEN = True

    def initAlgorithm(self, config=None):
        self.add_instance_params()
        self.addParameter(QgsProcessingParameterString("UPLOAD_SET", "Identifiant du lot"))
        self.addParameter(QgsProcessingParameterBoolean("CONFIRM", "Je confirme la suppression définitive", False))

    def processAlgorithm(self, parameters, context, feedback):
        if not self.parameterAsBool(parameters, "CONFIRM", context):
            raise QgsProcessingException("Suppression non confirmée : cochez la confirmation.")
        client = self.client(parameters, context)
        us_id = self.parameterAsString(parameters, "UPLOAD_SET", context)
        try:
            client.delete_upload_set(us_id)
        except ApiError as e:
            raise QgsProcessingException("Suppression refusée : %s" % e)
        history = self.history()
        history.forget_sent(client.base_url, us_id)
        entry = history.update(client.base_url, us_id, status="supprime")
        if entry and entry.get("folder"):
            state = os.path.join(entry["folder"], service.STATE_FILE)
            if os.path.exists(state):
                os.remove(state)
        feedback.pushInfo("Lot %s supprimé." % us_id)
        return {}


class LoadSequenceAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "load_sequence", "Charger une séquence envoyée", ("gestion", "4. Suivi")
    HELP = "Charge les images (points) d'une séquence Panoramax comme couche, pour comparer le résultat à votre trace."
    NEEDS_TOKEN = True

    def initAlgorithm(self, config=None):
        self.add_instance_params()
        self.addParameter(QgsProcessingParameterString("UPLOAD_SET", "Identifiant du lot (ou de la séquence)"))
        self.add_sink("OUTPUT", "Sequence", QgsProcessing.TypeVectorPoint, optional=False)

    def processAlgorithm(self, parameters, context, feedback):
        client = self.client(parameters, context)
        ident = self.parameterAsString(parameters, "UPLOAD_SET", context)
        try:
            cols = _sequences(client, ident)
            rows = []
            for cid in cols:
                rows += rows_from_geojson(photo_features(client.collection_items(cid)))
        except ApiError as e:
            raise QgsProcessingException("Erreur API : %s" % e)
        feedback.pushInfo("%d images dans %d séquence(s)." % (len(rows), len(cols)))
        return self.fill_sink(parameters, context, "OUTPUT", QgsWkbTypes.Type.Point, rows)


def photo_features(items: dict) -> dict:
    """Photos d'une sequence avec ce qu'il faut au visualiseur : nom, cap, image reduite, cadres."""
    out = []
    for f in items.get("features", []):
        p = f.get("properties") or {}
        size = (p.get("pers:interior_orientation") or {}).get("sensor_array_dimensions") or [0]
        heading = p.get("view:azimuth")
        out.append({"id": f.get("id"), "geometry": f.get("geometry"), "properties": {
            "file": p.get("original_file:name") or "", "heading": -1.0 if heading is None else float(heading),
            "datetime": p.get("datetime") or "", "rank": p.get("geovisio:rank_in_collection") or 0,
            "width": int(size[0]), "sd": ((f.get("assets") or {}).get("sd") or {}).get("href", ""),
            "annotations": p.get("annotations") or [], "picture": f.get("id"),
            "visibility": p.get("geovisio:visibility") or "anyone"}})
    return {"features": out}


def _sequences(client, ident):
    """Sequences d'un lot ; l'identifiant peut aussi etre directement celui d'une sequence."""
    try:
        return [c["id"] for c in client.get_upload_set(ident).get("associated_collections") or []] or [ident]
    except ApiError as e:
        if e.status != 404:
            raise
        return [ident]


class ListObjectsAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "list_objects", "Objets repérés sur le serveur", ("gestion", "4. Suivi")
    HELP = ("Liste les objets encadrés sur les images d'un envoi : détections automatiques du serveur (panneaux...) "
            "et cadres saisis à la main. La détection a lieu après l'envoi : revenez plus tard si la liste est vide.")
    NEEDS_TOKEN = True

    def initAlgorithm(self, config=None):
        self.add_instance_params()
        self.addParameter(QgsProcessingParameterString("UPLOAD_SET", "Identifiant du lot (ou de la séquence)"))
        self.add_sink("OUTPUT", "Objets repérés", QgsProcessing.TypeVectorPoint, optional=False)
        self.addOutput(QgsProcessingOutputNumber("COUNT", "Objets"))
        self.addOutput(QgsProcessingOutputString("PICTURES", "Photos du serveur (JSON)"))
        self.addOutput(QgsProcessingOutputString("TAGS", "Tags de chaque photo (JSON)"))

    def processAlgorithm(self, parameters, context, feedback):
        client = self.client(parameters, context)
        objects, pictures, labels = [], {}, {}
        try:
            for cid in _sequences(client, self.parameterAsString(parameters, "UPLOAD_SET", context)):
                items = client.collection_items(cid)
                objects += review.server_objects(items, cid)
                for f in items.get("features", []):
                    name = f.get("properties", {}).get("original_file:name")
                    if name:
                        pictures[name] = [cid, f.get("id", "")]
                        labels[name] = [[t["key"], t["value"]] for t in f["properties"].get("semantics") or []
                                        if not t["key"].startswith(("camera:", "position:"))]
        except ApiError as e:
            raise QgsProcessingException("Erreur API : %s" % e)
        features = []
        for o in objects:
            props = {k: o[k] for k in ("file", "rank", "tags", "source", "collection", "picture", "annotation")}
            props["box"] = ",".join(str(v) for v in o["box"])
            props["confidence"] = -1 if o["confidence"] is None else o["confidence"]  # -1 : saisie
            features.append({"geometry": o["geometry"], "properties": props})
        feedback.pushInfo("%d objet(s) repère(s)." % len(features))
        out = self.fill_sink(parameters, context, "OUTPUT", QgsWkbTypes.Type.Point,
                             rows_from_geojson({"features": features}))
        out.update({"COUNT": len(features), "PICTURES": json.dumps(pictures), "TAGS": json.dumps(labels)})
        return out


class EditObjectAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "edit_object", "Ajouter, corriger ou supprimer un objet", ("gestion", "4. Suivi")
    HELP = ("Modifie les objets d'une photo déjà envoyée. Un ajout qui recouvre un cadre de même nature le complete "
            "au lieu de créer un doublon. La suppression demande de cocher la confirmation.")
    NEEDS_TOKEN = True

    def initAlgorithm(self, config=None):
        self.add_instance_params()
        self.addParameter(QgsProcessingParameterEnum("ACTION", "Action", ["Ajouter", "Corriger", "Supprimer"],
                                                     defaultValue=0))
        self.addParameter(QgsProcessingParameterString("COLLECTION", "Identifiant de la séquence"))
        self.addParameter(QgsProcessingParameterString("PICTURE", "Identifiant de la photo"))
        self.addParameter(QgsProcessingParameterString("ANNOTATION", "Identifiant du cadre (corriger, supprimer)",
                                                       optional=True))
        self.addParameter(QgsProcessingParameterString("SHAPE", "Cadre minx,miny,maxx,maxy (ajouter)",
                                                       optional=True))
        self.addParameter(QgsProcessingParameterString("TAGS", "Tags (clé=valeur ; ...)", multiLine=True,
                                                       optional=True))
        self.addParameter(QgsProcessingParameterBoolean("CONFIRM", "Je confirme la suppression", False))
        self.addOutput(QgsProcessingOutputString("MESSAGE", "Resultat"))

    def processAlgorithm(self, parameters, context, feedback):
        action = self.parameterAsEnum(parameters, "ACTION", context)
        text = {k: self.parameterAsString(parameters, k, context)
                for k in ("COLLECTION", "PICTURE", "ANNOTATION", "SHAPE", "TAGS")}
        if action == 2 and not self.parameterAsBool(parameters, "CONFIRM", context):
            raise QgsProcessingException("Suppression non confirmée : cochez la confirmation.")
        try:
            new = pano_tags.parse_tags(text["TAGS"])
            box = [int(v) for v in text["SHAPE"].split(",") if v.strip()]
        except ValueError as e:
            raise QgsProcessingException(str(e))
        if action < 2 and not new:
            raise QgsProcessingException("Indiquez au moins un tag.")
        if action == 0 and len(box) != 4:
            raise QgsProcessingException("Indiquez le cadre : minx,miny,maxx,maxy.")
        client = self.client(parameters, context)
        try:
            objects = [o for o in review.server_objects(client.collection_items(text["COLLECTION"]),
                                                        text["COLLECTION"]) if o["picture"] == text["PICTURE"]]
            target = next((o for o in objects if o["annotation"] == text["ANNOTATION"]), None)
            if action == 0:
                target = review.same_object(objects, box, new)
                if target is None:
                    client.add_annotation(text["COLLECTION"], text["PICTURE"], box, new)
                    return {"MESSAGE": "Objet ajouté."}
            elif target is None:
                raise QgsProcessingException("Cet objet n'est plus sur le serveur : relisez la liste.")
            if action == 2:
                client.delete_annotation(target["annotation"])
                return {"MESSAGE": "Objet supprimé."}
            types = {b.split("=", 1)[0] for names in catalog.CATALOG.values() for b, _ in names.values()}
            changes = review.correction(target["semantics"], new, types if action == 1 else ())
            if not changes:
                return {"MESSAGE": "Rien à changer : le serveur a déjà cette description."}
            client.patch_annotation(target["annotation"], changes)
        except ApiError as e:
            raise QgsProcessingException("Erreur API : %s" % e)
        return {"MESSAGE": "Cadre existant complété, sans doublon." if action == 0 else "Objet corrigé."}


class EditTagsAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "edit_tags", "Compléter ou corriger les tags d'une campagne envoyée", ("gestion", "4. Suivi")
    HELP = ("Met à jour les tags d'une campagne déjà envoyée, publiée ou non, même envoyée sans cette extension : "
            "tags de la campagne (déplacement, météo...), et sur toutes les photos ou quelques-unes : tags libres, "
            "modèle d'objectif et hauteur de caméra (photogrammétrie). Avec un dossier, reprend aussi le calage lu "
            "dans les fichiers de même nom. Seules les différences sont envoyées : une clé donnée remplace sa valeur, "
            "les clés absentes ne sont pas touchées. « Simuler » compte les changements sans rien écrire.")
    NEEDS_TOKEN = True

    def initAlgorithm(self, config=None):
        self.add_instance_params()
        self.addParameter(QgsProcessingParameterString("UPLOAD_SET", "Identifiant du lot (ou de la séquence)"))
        for name, label in (("CAMPAIGN", "Tags de la campagne (clé=valeur ; ...)"),
                            ("CAMPAIGN_REMOVE", "Clés à retirer de la campagne (séparées par ;)"),
                            ("TAGS", "Tags des photos (clé=valeur ; ...)"),
                            ("REMOVE", "Clés à retirer des photos (séparées par ;)"),
                            ("PICTURES", "Photos concernées (noms séparés par ; vide : toutes)")):
            self.addParameter(QgsProcessingParameterString(name, label, optional=True, multiLine=name != "PICTURES"))
        self.addParameter(QgsProcessingParameterFile("LENS", "Modèle d'objectif (cameras.json)", optional=True,
                                                     extension="json"))
        self.addParameter(QgsProcessingParameterNumber("HEIGHT", "Hauteur de caméra en mètres (0 : ne pas changer)",
                                                       QgsProcessingParameterNumber.Type.Double, 0.0, True, 0.0, 10.0))
        self.addParameter(QgsProcessingParameterFile("FOLDER", "Dossier des images (reprendre leur calage)",
                                                     QgsProcessingParameterFile.Behavior.Folder, optional=True))
        self.addParameter(QgsProcessingParameterBoolean("DRY_RUN", "Simuler (ne rien écrire)", False))
        self.addOutput(QgsProcessingOutputNumber("PHOTOS", "Photos modifiées"))
        self.addOutput(QgsProcessingOutputNumber("CHANGES", "Changements de campagne"))
        self.addOutput(QgsProcessingOutputString("INFO", "Campagne : tags actuels et appareil (JSON)"))
        self.addOutput(QgsProcessingOutputString("MESSAGE", "Résultat"))

    def processAlgorithm(self, parameters, context, feedback):
        text = {k: self.parameterAsString(parameters, k, context).strip() for k in
                ("UPLOAD_SET", "CAMPAIGN", "CAMPAIGN_REMOVE", "TAGS", "REMOVE", "PICTURES", "LENS", "FOLDER")}
        split = lambda value: [v.strip() for v in value.replace("\n", ";").split(";") if v.strip()]  # noqa: E731
        dry = self.parameterAsBool(parameters, "DRY_RUN", context)
        meters = self.parameterAsDouble(parameters, "HEIGHT", context)
        client = self.client(parameters, context)
        try:
            campaign = retag.as_wanted(pano_tags.parse_tags(text["CAMPAIGN"]), split(text["CAMPAIGN_REMOVE"]))
            common = retag.as_wanted(pano_tags.parse_tags(text["TAGS"]), split(text["REMOVE"]))
            if meters:
                common.update(retag.height_wanted(meters))
            camera = next(iter(lens.load_cameras(text["LENS"]).values())) if text["LENS"] else None
            if camera:
                retag.lens_wanted(camera)  # refuse tout de suite un modele inutilisable
            ident, ident_campaign = text["UPLOAD_SET"], campaign
            found = retag.pictures(client, ident)
            by_name = retag.from_folder(text["FOLDER"], [p["name"] for p in found],
                                       {p["name"]: p["id"] for p in found}) if text["FOLDER"] else {}
            todo = retag.plan(found, common, by_name, split(text["PICTURES"]), camera)
            count = retag.campaign(client, ident, ident_campaign, dry_run=True)
            info = {"campaign": retag.campaign_tags(client, ident), "device": retag.device(found), "total": len(found)}
            done = len(todo)
            if not dry:
                retag.campaign(client, ident, ident_campaign)
                done = retag.apply(client, todo, lambda i, n: feedback.setProgress(100.0 * i / n), feedback.isCanceled)
        except ValueError as e:
            raise QgsProcessingException(str(e))
        except ApiError as e:
            raise QgsProcessingException("Erreur API : %s" % e)
        message = "%s%d photo(s) sur %d, %d changement(s) de campagne." % (
            "À modifier : " if dry else "Modifié : ", done, len(found), count)
        unfit = sum(1 for p in found if camera and not (p["size"][0] and lens.fits(camera, *p["size"])))
        if unfit:
            message += " Objectif non appliqué à %d photo(s) : proportions différentes de celles du modèle." % unfit
        feedback.pushInfo(message)
        return {"PHOTOS": done, "CHANGES": count, "INFO": json.dumps(info), "MESSAGE": message}


# ------------------------------------------------------------ preparer une sortie --

ROUTE_PROPERTY = "panoramax/route"  # reglages du calcul, gardes sur la couche de l'itineraire


class _AfterLoad(QgsProcessingLayerPostProcessorInterface):
    """Une fois l'itineraire sur la carte : traces dessous, onglet Itineraire ouvert."""

    def postProcessLayer(self, layer, context, feedback):
        from qgis import utils

        from . import layers

        layers.lower_traces(layer)
        plugin = utils.plugins.get("streetcam2panoramax")
        if plugin is not None:
            plugin.show_route()


class PlanRouteAlgorithm(PanoramaxAlgorithm):
    NAME, TITLE, GROUP = "plan_route", "Calculer un itinéraire vélo de collecte", ("preparer", "Préparer une sortie")
    HELP = ("Trajet à vélo de A à B qui fait des détours, dans la limite choisie, par les rues <b>jamais "
            "photographiées</b> ou dont la dernière prise de vue est <b>ancienne</b>. Rues : OpenStreetMap "
            "(service Overpass) ; prises de vue : couverture des instances Panoramax indiquées. La zone du "
            "trajet est envoyée à ces services. Départ, arrivée et étapes : texte (avec suggestions) "
            "ou point sur la carte. 25 km au plus entre deux points, 100 km au total. Vérifiez le trajet avant de partir.")
    # couleurs absentes des cartes velo, cernees de noir pour rester lisibles sur tout fond
    COLOURS = ((itineraire.NEVER, "Jamais photographié", "#ff00aa", 2.4),
               (itineraire.OLD, "Ancien", "#ffd500", 2.4), (itineraire.RECENT, "Récent", "#ffffff", 1.6))
    ENGINES = [(None, "Calcul interne (gratuit, sans compte)"), ("geovelo", "Geovelo (clé nécessaire)"),
               ("graphhopper", "GraphHopper (clé nécessaire)")]
    BASEMAP_CHOICES = [(None, "Ne rien ajouter"), ("cyclosm", "CyclOSM (carte vélo)"),
                       ("opencyclemap", "OpenCycleMap (clé Thunderforest)")]

    def initAlgorithm(self, config=None):
        self._add_place("START_TEXT", "Départ : adresse, lieu ou commune")
        self.addParameter(QgsProcessingParameterPoint("START", "... ou point de départ sur la carte", optional=True))
        self._add_place("END_TEXT", "Arrivée : adresse, lieu ou commune")
        self.addParameter(QgsProcessingParameterPoint("END", "... ou point d'arrivée sur la carte", optional=True))
        self.addParameter(QgsProcessingParameterString(
            "STEPS_TEXT", "Étapes : adresses ou lieux, séparés par des points-virgules", optional=True))
        self.addParameter(QgsProcessingParameterFeatureSource(
            "STEPS", "... ou couche de points, dans l'ordre de passage", [QgsProcessing.SourceType.TypeVectorPoint],
            optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            "DETOUR", "Détour maximal (% de plus que le trajet direct)",
            QgsProcessingParameterNumber.Type.Double, 30.0, minValue=0.0, maxValue=200.0))
        self.addParameter(QgsProcessingParameterNumber(
            "YEARS", "Refaire les prises de vue de plus de (années)",
            QgsProcessingParameterNumber.Type.Double, 2.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterString(
            "INSTANCES", "Instances Panoramax à consulter (séparées par des virgules)", defaultValue="ign,osm-fr"))
        self.addParameter(QgsProcessingParameterEnum("ENGINE", "Calculateur d'itinéraire",
                                                     [label for _, label in self.ENGINES], defaultValue=0))
        self.addParameter(QgsProcessingParameterBoolean("TRACES", "Afficher les traces Panoramax déjà présentes",
                                                        True))
        self.addParameter(QgsProcessingParameterEnum("BASEMAP", "Carte vélo en fond",
                                                     [label for _, label in self.BASEMAP_CHOICES], defaultValue=1))
        self.add_sink("OUTPUT", "Itinéraire de collecte", QgsProcessing.SourceType.TypeVectorLine, optional=False)
        self.addParameter(QgsProcessingParameterFileDestination("GPX", "Trace GPX pour le téléphone",
                                                                "GPX (*.gpx)", optional=True,
                                                                createByDefault=False))
        for name, label in (("LENGTH", "Longueur (m)"), ("DIRECT", "Trajet direct (m)"),
                            ("NEW", "Jamais photographié (m)"), ("OLD", "Ancien (m)")):
            self.addOutput(QgsProcessingOutputNumber(name, label))

    def processAlgorithm(self, parameters, context, feedback):
        crs = QgsCoordinateReferenceSystem(WGS84)
        start, end = self._ends(parameters, context, crs, feedback)
        instances = [i.strip() for i in self.parameterAsString(parameters, "INSTANCES", context).split(",")
                     if i.strip()]
        if not instances:
            raise QgsProcessingException("Indiquez au moins une instance Panoramax.")
        typed, near = [], start
        for text in self.parameterAsString(parameters, "STEPS_TEXT", context).split(";"):
            if text.strip():
                near = self._place(text.strip(), near, "étape", feedback)
                typed.append(near)
        steps = []
        source = self.parameterAsSource(parameters, "STEPS", context)
        if source is not None:
            to_wgs = QgsCoordinateTransform(source.sourceCrs(), crs, context.transformContext())
            for feature in source.getFeatures():
                geometry = feature.geometry()
                if not geometry.isEmpty():
                    geometry.transform(to_wgs)
                    point = geometry.centroid().asPoint()
                    steps.append((point.x(), point.y()))
        steps = typed + steps
        engine = self.ENGINES[self.parameterAsEnum(parameters, "ENGINE", context)][0]
        self._basemap = self.BASEMAP_CHOICES[self.parameterAsEnum(parameters, "BASEMAP", context)][0]
        years = self.parameterAsDouble(parameters, "YEARS", context)
        self._settings = {
            "start": list(start), "end": list(end), "steps": [list(p) for p in steps],
            "detour": self.parameterAsDouble(parameters, "DETOUR", context), "years": years,
            "instances": ",".join(instances), "engine": self.parameterAsEnum(parameters, "ENGINE", context),
            "basemap": self.parameterAsEnum(parameters, "BASEMAP", context),
            "traces": self.parameterAsBool(parameters, "TRACES", context)}
        self._traces = []
        if self.parameterAsBool(parameters, "TRACES", context):
            limit = (date.today() - timedelta(days=round(365.25 * years))).isoformat()
            self._traces = [(normalize_url(i), i, limit) for i in instances]
        try:
            external_service = None
            if engine:
                external_service = services_velo.SERVICES[engine](ServiceKeys().key(engine), QgisTransport())
            route = itineraire.plan_route(
                start, end,
                self.parameterAsDouble(parameters, "DETOUR", context) / 100.0,
                self.parameterAsDouble(parameters, "YEARS", context), instances,
                transport=QgisTransport(), log=feedback.pushInfo, steps=steps, service=external_service,
                cancelled=feedback.isCanceled,
                progress=lambda done, total: feedback.setProgress(95.0 * done / total))
        except itineraire.Cancelled as e:
            raise QgsProcessingException(str(e))
        except (ApiError, OSError, ValueError) as e:
            raise QgsProcessingException(str(e))
        rows = [({"ordre": i + 1, "etat": p["status"], "rue": p["name"],
                  "derniere_vue": p["last"].isoformat() if p["last"] else None, "longueur_m": round(p["length"])},
                 QgsGeometry.fromPolylineXY([QgsPointXY(*c) for c in p["points"]]))
                for i, p in enumerate(route.parts)]
        result = self.fill_sink(parameters, context, "OUTPUT", QgsWkbTypes.Type.LineString, rows)
        self._dest = result.get("OUTPUT")
        self._settings.update(length=route.length, new=route.new_length)
        gpx = self.parameterAsFileOutput(parameters, "GPX", context)
        if gpx:
            with open(gpx, "w", encoding="utf-8") as f:
                f.write(itineraire.to_gpx(route))
            result["GPX"] = gpx
        feedback.pushInfo(
            "Trajet : %.1f km (direct : %.1f km). À photographier : %.1f km jamais vus et %.1f km anciens "
            "(le trajet direct en aurait couvert %.1f km)."
            % (route.length / 1000, route.direct_length / 1000, route.new_length / 1000,
               route.old_length / 1000, route.direct_collect / 1000))
        result.update({"LENGTH": round(route.length), "DIRECT": round(route.direct_length),
                       "NEW": round(route.new_length), "OLD": round(route.old_length)})
        return result

    def _add_place(self, name, label):
        kind, wrapper = QgsProcessingParameterString, None
        try:  # suggestions pendant la frappe, dans l'interface seulement
            from . import place_widget

            wrapper = place_widget.PlaceWrapper
            if place_widget.field_registered():  # QGIS 4
                kind = place_widget.PlaceParameter
        except ImportError:
            pass
        parameter = kind(name, label, None, False, True)
        if wrapper is not None:
            parameter.setMetadata({"widget_wrapper": {"class": wrapper}})
        self.addParameter(parameter)

    def _ends(self, parameters, context, crs, feedback):
        """Depart et arrivee : texte saisi (prioritaire) ou point de la carte."""
        points = {}
        for name in ("START", "END"):
            if parameters.get(name) not in (None, ""):
                point = self.parameterAsPoint(parameters, name, context, crs)
                points[name] = (point.x(), point.y())
        for name, label in (("START", "départ"), ("END", "arrivée")):
            text = self.parameterAsString(parameters, name + "_TEXT", context).strip()
            if text:
                near = points.get("END" if name == "START" else "START")
                points[name] = self._place(text, near, label, feedback)
            if name not in points:
                raise QgsProcessingException("Indiquez le point de %s : texte ou clic sur la carte." % label)
        return points["START"], points["END"]

    @staticmethod
    def _place(text, near, label, feedback):
        try:
            place = geocodage.resolve(text, near, QgisTransport())
        except (ApiError, OSError, ValueError) as e:
            raise QgsProcessingException(str(e))
        feedback.pushInfo("%s : %s (%.5f, %.5f) - %s" % (label.capitalize(), place.label, place.lat, place.lon,
                                                         place.source))
        return (place.lon, place.lat)

    def postProcessAlgorithm(self, context, feedback):  # fil principal : style de la couche
        from . import layers

        route = QgsProcessingUtils.mapLayerFromString(self._dest, context) if self._dest else None
        if route is not None:  # de quoi recalculer depuis le panneau des etapes
            route.setCustomProperty(ROUTE_PROPERTY, json.dumps(dict(self._settings, computed=time.time())))
        if context.willLoadLayerOnCompletion(self._dest):
            self._after = _AfterLoad()
            context.layerToLoadOnCompletionDetails(self._dest).setPostProcessor(self._after)
        choice = getattr(self, "_basemap", None)
        if choice and not layers.show_basemap(choice):
            feedback.pushWarning("Carte vélo non ajoutée : clé Thunderforest absente ou service injoignable.")
        for url, name, limit in getattr(self, "_traces", []):
            if not layers.add_traces(url, name, limit):
                feedback.pushWarning("Traces Panoramax de %s non affichées." % name)
        layer = QgsProcessingUtils.mapLayerFromString(getattr(self, "_dest", None) or "", context)
        if layer is not None:
            categories = []
            for value, label, colour, width in self.COLOURS:
                symbol = QgsLineSymbol.createSimple({"capstyle": "round", "joinstyle": "round"})
                symbol.setColor(QColor(colour))
                symbol.setWidth(width)
                casing = QgsSimpleLineSymbolLayer(QColor("#000000"), width + 1.4)
                casing.setPenCapStyle(Qt.PenCapStyle.RoundCap)
                casing.setPenJoinStyle(Qt.PenJoinStyle.RoundJoin)
                casing.setRenderingPass(0)  # tout le contour d'abord, les couleurs par-dessus
                symbol.symbolLayer(0).setRenderingPass(1)
                symbol.insertSymbolLayer(0, casing)
                categories.append(QgsRendererCategory(value, symbol, label))
            renderer = QgsCategorizedSymbolRenderer("etat", categories)
            renderer.setUsingSymbolLevels(True)
            layer.setRenderer(renderer)
        return {}


ALGORITHMS = [PlanRouteAlgorithm, LoginAlgorithm, InspectVideoAlgorithm, ExtractVideoAlgorithm, FilterBlurAlgorithm, CameraHeightAlgorithm, GeotagAlgorithm,
              CalibrationStatusAlgorithm, MeasureHeightAlgorithm, LocatePointAlgorithm, AddLandmarkAlgorithm, RemoveCalibrationAlgorithm,
              TagPicturesAlgorithm, LoadFolderAlgorithm, RemovePhotosAlgorithm, SyncTrackAlgorithm, CoverageAlgorithm,
              UploadAlgorithm, CheckUploadAlgorithm, OutingStatusAlgorithm, WaitUploadAlgorithm, ListUploadsAlgorithm, SetVisibilityAlgorithm, PublishAlgorithm, DeleteUploadAlgorithm, LoadSequenceAlgorithm,
              ListObjectsAlgorithm, EditObjectAlgorithm, EditTagsAlgorithm]
