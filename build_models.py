"""Genere les modeles Processing livres avec l'extension (a lancer avec le Python de QGIS 3.44).

    "C:/Program Files/QGIS 3.44.8/bin/python-qgis-ltr.bat" build_models.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "qgis_streetcam2panoramax"))

from qgis.core import (QgsApplication, QgsProcessingModelAlgorithm, QgsProcessingModelChildAlgorithm,  # noqa: E402
                       QgsProcessingModelChildParameterSource as Source, QgsProcessingModelOutput,
                       QgsProcessingModelParameter, QgsProcessingParameterEnum, QgsProcessingParameterFile,
                       QgsProcessingParameterNumber, QgsProcessingParameterString)
from qgis.PyQt.QtCore import QPointF  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from streetcam2panoramax import provider  # noqa: E402
from streetcam2panoramax.algorithms import TRACK_FILTER, TRANSPORT_LABELS, VIDEO_FILTER, VISIBILITY_LABELS  # noqa: E402

provider.MODELS = ""  # ne pas charger les anciens modeles pendant la generation
prov = provider.PanoramaxProvider()
QgsApplication.processingRegistry().addProvider(prov)
FOLDER = QgsProcessingParameterFile.Behavior.Folder
NUMBER = QgsProcessingParameterNumber.Type.Double


class Model:
    def __init__(self, name, title, help_text):
        self.m = QgsProcessingModelAlgorithm(name, "Chaines completes", "chaines")
        self.m.setHelpContent({"ALG_DESC": help_text})
        self.file, self.title, self.row, self.step = name + ".model3", title, 0, 0

    def input(self, definition):
        p = QgsProcessingModelParameter(definition.name())
        p.setPosition(QPointF(150, 80 + 80 * self.row))
        self.row += 1
        self.m.addModelParameter(definition, p)

    def add(self, child_id, algorithm, title, params, outputs=()):
        c = QgsProcessingModelChildAlgorithm("streetcam2panoramax:" + algorithm)
        c.setChildId(child_id)
        c.setDescription(title)
        c.setPosition(QPointF(500, 80 + 120 * self.step))
        self.step += 1
        for key, value in params.items():
            if isinstance(value, str) and value.startswith("@"):  # entree du modele
                src = Source.fromModelParameter(value[1:])
            elif isinstance(value, tuple):  # sortie d'une etape precedente
                src = Source.fromChildOutput(value[0], value[1])
            else:
                src = Source.fromStaticValue(value)
            c.addParameterSources(key, [src])
        outs = {}
        for output, label in outputs:
            o = QgsProcessingModelOutput(label)
            o.setChildId(child_id)
            o.setChildOutputName(output)
            o.setPosition(QPointF(820, c.position().y()))
            outs[label] = o
        c.setModelOutputs(outs)
        self.m.addChildAlgorithm(c)

    def send(self, folder_from):
        """Fin commune : envoi, attente du serveur, chargement de la sequence."""
        self.add("envoi", "upload", "Envoyer sur Panoramax",
                 {"FOLDER": folder_from, "INSTANCE": "@instance", "TITLE": "@titre", "VISIBILITY": "@visibilite",
                  "TRANSPORT": "@deplacement"})
        self.add("attente", "wait_upload", "Attendre le serveur",
                 {"UPLOAD_SET": ("envoi", "UPLOAD_SET"), "INSTANCE": "@instance"})
        self.add("sequence", "load_sequence", "Charger la sequence publiee",
                 {"UPLOAD_SET": ("attente", "UPLOAD_SET"), "INSTANCE": "@instance"}, [("OUTPUT", "Sequence")])

    def send_inputs(self):
        self.input(QgsProcessingParameterString("titre", "Titre de la sequence", optional=True))
        self.input(QgsProcessingParameterEnum("visibilite", "Visibilite", VISIBILITY_LABELS, defaultValue=1))
        self.input(QgsProcessingParameterEnum("deplacement", "Mode de deplacement", TRANSPORT_LABELS, defaultValue=0))
        self.input(QgsProcessingParameterString("instance", "Instance Panoramax (ign, osm-fr ou URL)", "ign"))

    def save(self):
        os.makedirs(MODELS, exist_ok=True)
        self.m.setName(self.file[:-7])
        path = os.path.join(MODELS, self.file)
        assert self.m.toFile(path), path
        print("ecrit", path)


MODELS = os.path.join(ROOT, "qgis_streetcam2panoramax", "streetcam2panoramax", "models")
END = " L'envoi est en « moi seul » par defaut ; la publication reste une action separee."

v = Model("video_vers_panoramax", "Video vers Panoramax",
          "Extrait les images d'une video GoPro, ecarte les floues, envoie, attend le serveur et charge la sequence." + END)
v.input(QgsProcessingParameterFile("video", "Video", fileFilter=VIDEO_FILTER))
v.input(QgsProcessingParameterFile("gpx", "Trace (GPX, ou FIT Garmin) si la video n'a pas de GPS", optional=True,
                                   fileFilter=TRACK_FILTER))
v.input(QgsProcessingParameterNumber("pas", "Une image tous les (m)", NUMBER, 5.0, minValue=1.0))
v.send_inputs()
v.add("extraction", "extract_video", "Extraire les images", {"VIDEOS": "@video", "GPX": "@gpx", "EVERY": "@pas"},
      [("OUTPUT_FOLDER", "Dossier des images")])
v.send(("extraction", "OUTPUT_FOLDER"))
v.save()

p = Model("photos_gpx_vers_panoramax", "Photos et trace GPX vers Panoramax",
          "Positionne des photos avec une trace GPX (sur des copies), ecarte les floues, envoie et charge la sequence." + END)
p.input(QgsProcessingParameterFile("dossier", "Dossier des photos", FOLDER))
p.input(QgsProcessingParameterFile("gpx", "Trace (GPX ou FIT)", fileFilter=TRACK_FILTER))
p.input(QgsProcessingParameterNumber("fuseau", "Fuseau de l'heure des photos par rapport a UTC (h)", NUMBER, 1.0))
p.send_inputs()
p.add("position", "geotag", "Positionner les photos", {"FOLDER": "@dossier", "GPX": "@gpx", "TZ": "@fuseau"},
      [("OUTPUT_FOLDER", "Dossier des copies")])
p.add("flou", "filter_blur", "Ecarter les floues", {"FOLDER": ("position", "OUTPUT_FOLDER")})
p.send(("flou", "OUTPUT_FOLDER"))
p.save()

d = Model("dossier_vers_panoramax", "Dossier de photos geolocalisees vers Panoramax",
          "Pour des photos deja geolocalisees (camera a GPS, telephone, 360) : ecarte les floues (elles sont "
          "deplacees dans _flous), envoie et charge la sequence." + END)
d.input(QgsProcessingParameterFile("dossier", "Dossier des photos", FOLDER))
d.send_inputs()
d.add("flou", "filter_blur", "Ecarter les floues", {"FOLDER": "@dossier"})
d.send(("flou", "OUTPUT_FOLDER"))
d.save()
app.exitQgis()
