"""Chargement des couches dans QGIS (trace, images, sequence recuperee de l'API)."""
from __future__ import annotations

import json
import os
import tempfile
from typing import List, Optional

from qgis.core import (QgsCoordinateReferenceSystem, QgsMarkerSymbol, QgsProject, QgsProperty, QgsRasterLayer,
                       QgsSettings, QgsVectorLayer)

from .core.geotag import exif_geojson

FOLDER_PROPERTY = "streetcam2panoramax/folder"  # dossier local des images d'une couche de photos
UPLOAD_PROPERTY = "streetcam2panoramax/upload"  # lot d'une couche lue sur le serveur
VISIBILITY_PROPERTY = "streetcam2panoramax/visibility"
TITLE_PROPERTY = "streetcam2panoramax/title"
BASEMAP_PROPERTY = "streetcam2panoramax/basemap"
BASEMAP_SETTING = "streetcam2panoramax/basemap"
# Services ouverts de la Geoplateforme (IGN), sans cle.
BASEMAPS = {"plan": ("Plan IGN", "GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "image/png"),
            "ortho": ("Photographies aeriennes IGN", "ORTHOIMAGERY.ORTHOPHOTOS", "image/jpeg")}


def basemap_uri(key: str) -> str:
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
        layer = QgsRasterLayer(basemap_uri(key), BASEMAPS[key][0], "wms")
        if not layer.isValid():
            return None
        layer.setCustomProperty(BASEMAP_PROPERTY, key)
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
        layer = _add(images, "Images (%s)" % os.path.basename(folder))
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


def load_geojson_dict(data: dict, name: str) -> Optional[QgsVectorLayer]:
    """Charge un GeoJSON en memoire (ecrit dans un fichier temporaire que QGIS relit)."""
    fd, path = tempfile.mkstemp(prefix="panoramax_", suffix=".geojson")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    layer = _add(path, name)
    return layer
