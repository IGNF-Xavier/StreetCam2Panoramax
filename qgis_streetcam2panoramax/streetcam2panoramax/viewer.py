"""Visualiseur des photos dans QGIS : panneau ancre qui suit la carte (clic sur un point ou selection).

Une photo deja envoyee est lue sur le serveur (version « sd », floutee), sinon dans le dossier local.
"""
from __future__ import annotations

import json
import os

from qgis.core import QgsCoordinateTransform, QgsGeometry, QgsProject, QgsRectangle, QgsVectorLayer
from qgis.gui import QgsMapTool, QgsVertexMarker
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QColor, QImage, QImageReader
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QDockWidget, QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget

from . import layers
from .core import review
from .tag_dialog import PhotoView, _button
from .tasks import FuncTask, start

CLICK_PIXELS = 12


def is_photo_layer(layer) -> bool:
    """Couche de points de photos : extraction, images positionnees ou sequence envoyee."""
    return (isinstance(layer, QgsVectorLayer) and layer.fields().indexOf("file") >= 0
            and layer.fields().indexOf("heading") >= 0)


def photo_layers():
    return [l for l in QgsProject.instance().mapLayers().values() if is_photo_layer(l)]


def _value(feature, name, default=""):
    if feature.fields().indexOf(name) < 0:
        return default
    value = feature[name]
    return default if value is None or str(value) == "NULL" else value


def _read_scaled(path, width=2560):
    """Image locale reduite au decodage : une 360 de 10 000 pixels de large depasse la limite de Qt."""
    reader = QImageReader(path)
    if hasattr(reader, "setAllocationLimit"):
        reader.setAllocationLimit(1024)
    size = reader.size()
    if size.width() > width:
        reader.setScaledSize(QSize(width, round(size.height() * width / size.width())))
    return reader.read()


class PickTool(QgsMapTool):
    """Clic sur la carte : la photo la plus proche."""

    def __init__(self, canvas, viewer):
        super().__init__(canvas)
        self.viewer = viewer
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def canvasReleaseEvent(self, event):
        self.viewer.pick(self.toMapCoordinates(event.pos()), self.canvas().mapUnitsPerPixel() * CLICK_PIXELS)


class PhotoViewer(QDockWidget):
    def __init__(self, iface, client_factory, parent=None, publish=None):
        super().__init__("Photos Panoramax", parent)
        self.setObjectName("PanoramaxPhotoViewer")
        self.iface, self.client_factory = iface, client_factory
        self.publish = publish  # rend public le lot d'une couche venant du serveur
        self.layer = None
        self.ids = []  # identifiants des entites de la couche, dans l'ordre de prise de vue
        self.index = 0
        self.marker = None
        self._cache = {}
        self._wanted = None
        body = QWidget()
        lay = QVBoxLayout(body)
        self.view = PhotoView()
        self.view.setMinimumSize(360, 220)
        self.view.setCursor(Qt.CursorShape.ArrowCursor)
        lay.addWidget(self.view, 1)
        self.source = QComboBox()
        self.source.addItem("Image du serveur (floutee, celle que verra le public)", "server")
        self.source.addItem("Mon fichier (original, non floute)", "local")
        self.source.currentIndexChanged.connect(lambda _: self.show_index(self.index))
        lay.addWidget(self.source)
        nav = QHBoxLayout()
        nav.addWidget(_button("\u25C0", lambda: self.show_index(self.index - 1)))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.valueChanged.connect(self.show_index)
        nav.addWidget(self.slider, 1)
        nav.addWidget(_button("\u25B6", lambda: self.show_index(self.index + 1)))
        lay.addLayout(nav)
        self.info = QLabel("Cliquez sur un point de la carte pour voir la photo.")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.boxes_on = QCheckBox("Cadres des objets")
        self.boxes_on.setChecked(True)
        self.boxes_on.toggled.connect(lambda _: self.show_index(self.index))
        lay.addWidget(self.boxes_on)
        row = QHBoxLayout()
        row.addWidget(_button("Choisir sur la carte", self.activate_tool))
        for key, label in (("plan", "Plan IGN"), ("ortho", "Ortho IGN")):
            row.addWidget(_button(label, lambda _=False, k=key: layers.show_basemap(k)))
        lay.addLayout(row)
        self.publication = QWidget()  # seulement pour une sequence lue sur le serveur
        pub = QVBoxLayout(self.publication)
        pub.setContentsMargins(0, 0, 0, 0)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        pub.addWidget(self.state)
        self.selected = QCheckBox("Selectionner cette photo")
        self.selected.toggled.connect(self._toggle_selection)
        pub.addWidget(self.selected)
        line = QHBoxLayout()
        self.scope = QComboBox()
        for key in ("one", "selection", "all"):
            self.scope.addItem("", key)
        self.scope.currentIndexChanged.connect(lambda _: self.refresh_actions())
        line.addWidget(self.scope, 1)
        self.public_button = _button("Rendre public...", lambda: self._publish(True))
        self.withdraw_button = _button("Retirer du public...", lambda: self._publish(False))
        line.addWidget(self.public_button)
        line.addWidget(self.withdraw_button)
        pub.addLayout(line)
        lay.addWidget(self.publication)
        self.refresh_actions()
        self.setWidget(body)
        self.tool = PickTool(iface.mapCanvas(), self)
        QgsProject.instance().layersWillBeRemoved.connect(self._layers_removed)

    # -- choix de la photo ------------------------------------------------------
    def activate_tool(self):
        self.iface.mapCanvas().setMapTool(self.tool)

    def set_layer(self, layer, feature_id=None):
        if not is_photo_layer(layer):
            return
        if layer is not self.layer:
            self._disconnect()
            self.layer = layer
            layer.selectionChanged.connect(self._selection_changed)
        order = sorted(layer.getFeatures(),
                       key=lambda f: (str(_value(f, "utc") or _value(f, "datetime")), str(_value(f, "file"))))
        self.ids = [f.id() for f in order]
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, len(self.ids) - 1))
        self.slider.blockSignals(False)
        self.refresh_actions()
        self.show_index(self.ids.index(feature_id) if feature_id in self.ids else 0)

    def _feature(self):
        return self.layer.getFeature(self.ids[self.index]) if self.layer is not None and self.ids else None

    def refresh_actions(self):
        """Etat de publication de la photo affichee et actions possibles."""
        layer = self.layer
        upload = str(layer.customProperty(layers.UPLOAD_PROPERTY, "") or "") if layer else ""
        f = self._feature() if upload else None
        self.publication.setVisible(f is not None and self.publish is not None)
        if f is None:
            return
        lot_public = layer.customProperty(layers.VISIBILITY_PROPERTY, "") == "anyone"
        hidden = _value(f, "visibility") == "owner-only"
        if hidden:
            state = "Cette photo : masquee, visible de vous seul."
        elif lot_public:
            state = "Cette photo : PUBLIQUE."
        else:
            state = "Cette photo : privee (le lot n'est pas public)."
        self.state.setText(state)
        chosen = layer.selectedFeatureCount()
        self.selected.blockSignals(True)
        self.selected.setChecked(f.id() in layer.selectedFeatureIds())
        self.selected.blockSignals(False)
        for i, label in enumerate(("Cette photo", "Les photos selectionnees (%d)" % chosen, "Tout le lot")):
            self.scope.setItemText(i, label)
        usable = self.scope.currentData() != "selection" or chosen > 0
        self.public_button.setEnabled(usable)
        self.withdraw_button.setEnabled(usable)

    def _toggle_selection(self, on):
        f = self._feature()
        if f is None:
            return
        (self.layer.select if on else self.layer.deselect)(f.id())
        self.refresh_actions()

    def _publish(self, public):
        scope, f = self.scope.currentData(), self._feature()
        if scope == "one":
            pictures = [str(_value(f, "picture"))]
        elif scope == "selection":
            pictures = [str(_value(x, "picture")) for x in self.layer.selectedFeatures()]
        else:
            pictures = []
        self.publish(self.layer, pictures, public)

    def _selection_changed(self, selected, *_):
        # Un seul point selectionne sur la carte : on montre sa photo.
        chosen = self.layer.selectedFeatureIds()
        if len(chosen) == 1 and chosen[0] in self.ids:
            self.show_index(self.ids.index(chosen[0]))
        self.refresh_actions()

    def pick(self, point, tolerance):
        """Photo la plus proche du point clique (coordonnees de la carte), dans la limite de la tolerance."""
        best = None
        canvas_crs = self.iface.mapCanvas().mapSettings().destinationCrs()
        area = QgsRectangle(point.x() - tolerance, point.y() - tolerance, point.x() + tolerance, point.y() + tolerance)
        for layer in photo_layers():
            to_layer = QgsCoordinateTransform(canvas_crs, layer.crs(), QgsProject.instance())
            here = QgsGeometry.fromPointXY(to_layer.transform(point))
            for f in layer.getFeatures(to_layer.transformBoundingBox(area)):
                d = f.geometry().distance(here)
                if best is None or d < best[0]:
                    best = (d, layer, f.id())
        if best:
            self.set_layer(best[1], best[2])
        else:
            self.info.setText("Aucune photo a cet endroit.")

    # -- affichage -----------------------------------------------------------------
    def show_index(self, index):
        if self.layer is None or not self.ids:
            return
        self.index = max(0, min(index, len(self.ids) - 1))
        self.slider.blockSignals(True)
        self.slider.setValue(self.index)
        self.slider.blockSignals(False)
        f = self.layer.getFeature(self.ids[self.index])
        name = str(_value(f, "file"))
        heading = _value(f, "heading", None)
        when = str(_value(f, "utc") or _value(f, "datetime"))[:19].replace("T", " ")
        self.info.setText("%s  (%d / %d)%s%s" % (
            name, self.index + 1, len(self.ids), " - %s UTC" % when if when else "",
            " - cap %d\u00b0" % round(float(heading)) if heading is not None and float(heading) >= 0 else ""))
        self._mark(f)
        self._load(f, name)
        self.refresh_actions()

    def _boxes(self, f, shown_width):
        """Cadres du serveur ramenes a la taille de l'image affichee."""
        if not self.boxes_on.isChecked():
            return []
        try:
            annotations = json.loads(str(_value(f, "annotations", "[]")) or "[]")
        except ValueError:
            return []
        width = float(_value(f, "width", 0) or 0)
        scale = shown_width / width if width else 1.0
        out = []
        for a in annotations:
            box = [v * scale for v in review.bbox(a.get("shape"))]
            # « traffic_sign » plutot que « yes » quand la valeur ne dit rien a elle seule
            text = " ; ".join(t["key"][4:] if t["value"] == "yes" else t["value"] for t in a.get("semantics") or []
                              if t["key"].startswith("osm|") and not review.is_qualifier(t["key"]))
            out.append((box, text))
        return out

    def _set_image(self, image, f):
        self.view.image = image
        self.view.boxes = self._boxes(f, image.width())
        self.view.update()

    def _load(self, f, name):
        folder = str(self.layer.customProperty(layers.FOLDER_PROPERTY, "") or "")
        local = os.path.join(folder, name) if folder and name else ""
        local = local if local and os.path.exists(local) else ""
        url = str(_value(f, "sd"))
        # Le choix n'a de sens que pour une photo disponible des deux cotes.
        both = bool(url and local)
        self.source.setVisible(bool(url))
        self.source.setEnabled(both)
        self.source.setToolTip("" if both else "Fichier original introuvable sur cet ordinateur.")
        if local and (not url or self.source.currentData() == "local"):
            self._wanted = local
            self._set_image(_read_scaled(local), f)
            return
        self._wanted = url
        if url in self._cache:
            self._set_image(self._cache[url], f)
            return
        self._set_image(QImage(), f)
        if not url:
            self.info.setText(self.info.text() + " - image introuvable (dossier local absent).")
            return
        try:
            client = self.client_factory()
        except RuntimeError as e:
            self.info.setText(str(e))
            return

        def work(task):
            return client.download(url)

        def done(data, error):
            if error is not None:
                if self._wanted == url:
                    self.info.setText("Image indisponible : %s" % error)
                return
            if len(self._cache) > 40:
                self._cache.clear()
            self._cache[url] = QImage.fromData(data)
            if self._wanted == url:  # l'utilisateur est peut-etre deja passe a une autre photo
                self._set_image(self._cache[url], f)

        start(FuncTask("Panoramax : image", work, done, silent=True))

    def _mark(self, f):
        if f.geometry().isEmpty():
            return
        canvas = self.iface.mapCanvas()
        crs = canvas.mapSettings().destinationCrs()
        point = QgsCoordinateTransform(self.layer.crs(), crs, QgsProject.instance()).transform(f.geometry().asPoint())
        if self.marker is None:
            self.marker = QgsVertexMarker(canvas)
            self.marker.setIconType(QgsVertexMarker.IconType.ICON_CIRCLE)
            self.marker.setColor(QColor("#d50000"))
            self.marker.setPenWidth(3)
            self.marker.setIconSize(22)
        self.marker.setCenter(point)
        self.marker.show()
        if not canvas.extent().contains(point):
            canvas.setCenter(point)
            canvas.refresh()

    # -- nettoyage -------------------------------------------------------------
    def _disconnect(self):
        if self.layer is not None:
            try:
                self.layer.selectionChanged.disconnect(self._selection_changed)
            except (TypeError, RuntimeError):
                pass
        self.layer = None

    def _layers_removed(self, layer_ids):
        if self.layer is not None and self.layer.id() in layer_ids:
            self._disconnect()
            self.ids = []
            self.view.image, self.view.boxes = QImage(), []
            self.view.update()
            if self.marker is not None:
                self.marker.hide()

    def _release_tool(self):
        if self.iface.mapCanvas().mapTool() is self.tool:
            self.iface.mapCanvas().unsetMapTool(self.tool)

    def closeEvent(self, event):
        if self.marker is not None:
            self.marker.hide()
        self._release_tool()
        super().closeEvent(event)

    def shutdown(self):
        try:
            QgsProject.instance().layersWillBeRemoved.disconnect(self._layers_removed)
        except (TypeError, RuntimeError):
            pass
        self._disconnect()
        self._release_tool()
        if self.marker is not None:
            self.iface.mapCanvas().scene().removeItem(self.marker)
            self.marker = None
