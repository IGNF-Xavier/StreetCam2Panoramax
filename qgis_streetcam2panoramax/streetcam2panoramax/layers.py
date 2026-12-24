"""Chargement des couches dans QGIS (trace, images, sequence recuperee de l'API)."""
from __future__ import annotations

import json
import os
import tempfile
from typing import List, Optional

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsMarkerSymbol, QgsProject, QgsProperty, QgsRasterLayer,
                       QgsSettings, QgsSymbol, QgsVectorLayer, QgsVectorTileBasicRenderer,
                       QgsVectorTileBasicRendererStyle, QgsVectorTileLayer, QgsWkbTypes)
from qgis.PyQt.QtGui import QColor

from .core import curation
from .core.geotag import exif_geojson

FOLDER_PROPERTY = "streetcam2panoramax/folder"  # dossier local des images d'une couche de photos
UPLOAD_PROPERTY = "streetcam2panoramax/upload"  # lot d'une couche lue sur le serveur
VISIBILITY_PROPERTY = "streetcam2panoramax/visibility"
TITLE_PROPERTY = "streetcam2panoramax/title"
BASEMAP_PROPERTY = "streetcam2panoramax/basemap"
BASEMAP_SETTING = "streetcam2panoramax/basemap"
# Services ouverts de la Geoplateforme (IGN), sans cle.
BASEMAPS = {"plan": ("Plan IGN", "GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "image/png"),
            "ortho": ("Photographies aériennes IGN", "ORTHOIMAGERY.ORTHOPHOTOS", "image/jpeg")}
# Cartes cyclables (OpenStreetMap) : CyclOSM sans cle, OpenCycleMap avec la cle Thunderforest de l'utilisateur.
CYCLE_MAPS = {"cyclosm": ("CyclOSM (carte vélo)", "https://a.tile-cyclosm.openstreetmap.fr/cyclosm/{z}/{x}/{y}.png",
                          "© OpenStreetMap contributors, CyclOSM, OSM France"),
              "opencyclemap": ("OpenCycleMap (clé Thunderforest)",
                               "https://api.thunderforest.com/cycle/{z}/{x}/{y}.png?apikey=%s",
                               "Maps © Thunderforest, Data © OpenStreetMap contributors")}
BASEMAPS.update({k: (v[0], None, None) for k, v in CYCLE_MAPS.items()})


def basemap_uri(key: str) -> str:
    """Adresse de la couche, ou "" s'il manque la cle."""
    if key in CYCLE_MAPS:
        url = CYCLE_MAPS[key][1]
        if "%s" in url:
            from .qgis_io import ServiceKeys

            secret = ServiceKeys().key("thunderforest")
            if not secret:
                return ""
            url = url % secret
        return "type=xyz&zmin=0&zmax=19&url=" + url.replace("=", "%3D").replace("&", "%26")
    _, layer, fmt = BASEMAPS[key]
    url = ("https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=%s&STYLE=normal"
           "&TILEMATRIXSET=PM&FORMAT=%s&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}" % (layer, fmt))
    return "type=xyz&zmin=0&zmax=19&url=" + url.replace("=", "%3D").replace("&", "%26")


def _basemap_layers():
    return {l.customProperty(BASEMAP_PROPERTY): l for l in QgsProject.instance().mapLayers().values()
            if l.customProperty(BASEMAP_PROPERTY)}


def show_basemap(key: str) -> Optional[QgsRasterLayer]:
    """Affiche ce fond de l'IGN (l'ajoute sous les autres couches au besoin) et masque l'autre."""
    project = QgsProject.instance()
    root = project.layerTreeRoot()
    present = _basemap_layers()
    layer = present.get(key)
    if layer is None:
        uri = basemap_uri(key)
        layer = QgsRasterLayer(uri, BASEMAPS[key][0], "wms") if uri else None
        if layer is None or not layer.isValid():
            return None
        layer.setCustomProperty(BASEMAP_PROPERTY, key)
        if key in CYCLE_MAPS:  # mention obligatoire des auteurs
            meta = layer.metadata()
            meta.setRights([CYCLE_MAPS[key][2]])
            layer.setMetadata(meta)
        project.addMapLayer(layer, False)
        root.insertLayer(len(root.children()), layer)
    for other, lyr in _basemap_layers().items():
        node = root.findLayer(lyr.id())
        if node:
            node.setItemVisibilityChecked(other == key)
    return layer


def _is_ours(layer) -> bool:
    """Couche produite par le plugin : photos (champs file et heading) ou trace."""
    if not isinstance(layer, QgsVectorLayer):
        return False
    fields = layer.fields()
    return (fields.indexOf("file") >= 0 and fields.indexOf("heading") >= 0) or layer.name().startswith("Trace")


def ensure_basemap() -> None:
    """Sans aucun fond raster dans le projet, ajoute celui choisi dans les reglages (« aucun » : rien)."""
    key = QgsSettings().value(BASEMAP_SETTING, "plan")
    project = QgsProject.instance()
    layers = list(project.mapLayers().values())
    if key not in BASEMAPS or any(isinstance(l, QgsRasterLayer) for l in layers):
        return
    empty = all(_is_ours(l) for l in layers)
    if show_basemap(key) and empty:  # projet neuf : projection des tuiles, pour une carte non deformee
        project.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))


def _add(path_or_uri: str, name: str, provider: str = "ogr", group: Optional[str] = None) -> Optional[QgsVectorLayer]:
    layer = QgsVectorLayer(path_or_uri, name, provider)
    if not layer.isValid():
        return None
    QgsProject.instance().addMapLayer(layer)
    return layer


def style_images(layer: QgsVectorLayer, angle_field: str = "heading") -> None:
    """Fleche orientee selon le cap de prise de vue."""
    symbol = QgsMarkerSymbol.createSimple({"name": "arrow", "color": "#e8710a", "outline_color": "#ffffff", "size": "4"})
    if layer.fields().indexOf(angle_field) >= 0:
        symbol.setDataDefinedAngle(QgsProperty.fromField(angle_field))
    layer.renderer().setSymbol(symbol)
    layer.triggerRepaint()


def load_folder(folder: str) -> List[str]:
    """Charge track.geojson et images.geojson d'un dossier d'extraction. Retourne les noms charges."""
    loaded = []
    track = os.path.join(folder, "track.geojson")
    images = os.path.join(folder, "images.geojson")
    if os.path.exists(track):
        if _add(track, "Trace (%s)" % os.path.basename(folder)):
            loaded.append("trace")
    if os.path.exists(images):
        layer = _add_present(folder, images)
        if layer:
            style_images(layer)
            layer.setCustomProperty(FOLDER_PROPERTY, folder)
            loaded.append("images")
    elif os.path.isdir(folder):
        data = exif_geojson(folder)  # images d'un autre appareil, deja positionnees
        layer = load_geojson_dict(data, "Images (%s)" % os.path.basename(folder)) if data["features"] else None
        if layer:
            style_images(layer)
            layer.setCustomProperty(FOLDER_PROPERTY, folder)
            loaded.append("images")
    return loaded


def photo_layers_of(folder: str) -> list:
    """Couches de photos affichees pour ce dossier."""
    wanted = os.path.normcase(os.path.normpath(folder))
    found = []
    for layer in QgsProject.instance().mapLayers().values():
        mine = str(layer.customProperty(FOLDER_PROPERTY, "") or "")
        if mine and os.path.normcase(os.path.normpath(mine)) == wanted:
            found.append(layer)
    return found


def hide_removed(layer, folder: str) -> None:
    """Masque de la couche les photos retirees de l'envoi (et les remontre une fois remises)."""
    gone = curation.removed_photos(folder)
    layer.setSubsetString('"file" NOT IN (%s)' % ",".join("'%s'" % n.replace("'", "''") for n in gone) if gone else "")
    layer.triggerRepaint()


def _add_present(folder: str, images: str):
    """Couche des images d'un dossier, sans les photos retirees de l'envoi."""
    layer = _add(images, "Images (%s)" % os.path.basename(folder))
    if layer is not None:
        hide_removed(layer, folder)
    return layer


COVERAGE_PROPERTY = "panoramax/coverage"


def add_coverage(api_url: str, project=None) -> bool:
    """Couche de tuiles vectorielles des sequences et photos publiques de l'instance (une seule par instance)."""
    project = project or QgsProject.instance()
    for layer in project.mapLayers().values():
        if layer.customProperty(COVERAGE_PROPERTY) == api_url:
            return True
    layer = QgsVectorTileLayer("type=xyz&url=%s/api/map/{z}/{x}/{y}.mvt&zmin=0&zmax=15" % api_url,
                               "Couverture Panoramax")
    if not layer.isValid():
        return False
    if hasattr(Qgis, "GeometryType"):  # QGIS 3.30 et suivants, seul disponible en QGIS 4
        line, point = Qgis.GeometryType.Line, Qgis.GeometryType.Point
    else:
        line, point = QgsWkbTypes.GeometryType.LineGeometry, QgsWkbTypes.GeometryType.PointGeometry
    styles = []
    for source, geometry, size in (("sequences", line, 0.6), ("pictures", point, 1.4)):
        symbol = QgsSymbol.defaultSymbol(geometry)
        symbol.setColor(QColor("#ff6f00"))
        if geometry == line:
            symbol.setWidth(size)
        else:
            symbol.setSize(size)
        style = QgsVectorTileBasicRendererStyle(source, source, geometry)
        style.setSymbol(symbol)
        styles.append(style)
    renderer = QgsVectorTileBasicRenderer()
    renderer.setStyles(styles)
    layer.setRenderer(renderer)
    layer.setCustomProperty(COVERAGE_PROPERTY, api_url)
    project.addMapLayer(layer)
    return True


TRACES_PROPERTY = "panoramax/traces"


def add_traces(api_url: str, name: str, limit: str, project=None) -> bool:
    """Traces deja presentes, pour information sous un itineraire : recentes en orange, anciennes en brun.

    `limit` : date (AAAA-MM-JJ) avant laquelle une prise de vue est ancienne.
    """
    project = project or QgsProject.instance()
    for layer in list(project.mapLayers().values()):
        if layer.customProperty(TRACES_PROPERTY) == api_url:
            project.removeMapLayer(layer.id())  # l'age choisi a pu changer
    layer = QgsVectorTileLayer("type=xyz&url=%s/api/map/{z}/{x}/{y}.mvt&zmin=0&zmax=15" % api_url,
                               "Traces Panoramax %s" % name)
    if not layer.isValid():
        return False
    line = Qgis.GeometryType.Line if hasattr(Qgis, "GeometryType") else QgsWkbTypes.GeometryType.LineGeometry
    styles = []
    for label, colour, test in (("Récentes", "#ff6f00", "\"date\" >= '%s'"), ("Anciennes", "#795548", "\"date\" < '%s'")):
        symbol = QgsSymbol.defaultSymbol(line)
        symbol.setColor(QColor(colour))
        symbol.setWidth(0.8)
        symbol.setOpacity(0.75)
        style = QgsVectorTileBasicRendererStyle(label, "sequences", line)
        style.setFilterExpression(test % limit)
        style.setSymbol(symbol)
        styles.append(style)
    renderer = QgsVectorTileBasicRenderer()
    renderer.setStyles(styles)
    layer.setRenderer(renderer)
    layer.setCustomProperty(TRACES_PROPERTY, api_url)
    root = project.layerTreeRoot()
    nodes = root.children()
    below = [i for i, node in enumerate(nodes)  # juste au-dessus du fond de plan
             if hasattr(node, "layer") and isinstance(node.layer(), QgsRasterLayer)]
    project.addMapLayer(layer, False)
    root.insertLayer(below[0] if below else len(nodes), layer)
    return True


def lower_traces(layer) -> None:
    """Place les traces sous la couche `layer` (l'itineraire doit rester lisible)."""
    root = QgsProject.instance().layerTreeRoot()
    node = root.findLayer(layer.id())
    if node is None:
        return
    parent = node.parent()
    for other in list(QgsProject.instance().mapLayers().values()):
        if not other.customProperty(TRACES_PROPERTY):
            continue
        old = root.findLayer(other.id())
        if old is None:
            continue
        clone = old.clone()
        parent.insertChildNode(parent.children().index(node) + 1, clone)
        old.parent().removeChildNode(old)


def load_geojson_dict(data: dict, name: str) -> Optional[QgsVectorLayer]:
    """Charge un GeoJSON en memoire (ecrit dans un fichier temporaire que QGIS relit)."""
    fd, path = tempfile.mkstemp(prefix="panoramax_", suffix=".geojson")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    layer = _add(path, name)
    return layer
