"""Partie « photos » de la fenetre : couche de la carte, image du serveur, tri avant envoi et publication.

Une photo envoyee est montree par defaut telle que le serveur la sert (floutee, celle que verra le public),
sinon depuis le dossier local.
"""
from __future__ import annotations

import os

from qgis.core import QgsApplication, QgsCoordinateTransform, QgsGeometry, QgsProject, QgsRectangle, QgsVectorLayer
from qgis.gui import QgsMapTool, QgsVertexMarker
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QImage, QImageReader, QPixmap
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QLabel, QListView,
                                 QListWidget, QListWidgetItem, QVBoxLayout, QWidget)

from . import ui
from . import layers
from .core import service
from .tag_dialog import _button
from .tasks import FuncTask, start

CLICK_PIXELS = 12
THUMB = QSize(150, 110)
ROLE = Qt.ItemDataRole.UserRole


def is_photo_layer(layer) -> bool:
    """Couche de points de photos : extraction, images positionnees ou sequence envoyee."""
    return (isinstance(layer, QgsVectorLayer) and layer.fields().indexOf("file") >= 0
            and layer.fields().indexOf("heading") >= 0)


def photo_layers():
    return [l for l in QgsProject.instance().mapLayers().values() if is_photo_layer(l)]


def layer_property(layer, key) -> str:
    return str(layer.customProperty(key, "") or "") if layer is not None else ""


def _value(feature, name, default=""):
    if feature is None or feature.fields().indexOf(name) < 0:
        return default
    value = feature[name]
    if hasattr(value, "toString"):  # QDateTime : un GeoJSON relu type les heures
        value = value.toString(Qt.DateFormat.ISODateWithMs)
    return default if value is None or str(value) == "NULL" else value


def scaled_image(path, box=QSize(2560, 2560)):
    """Image reduite au decodage : une 360 de 10 000 pixels de large depasse la limite de Qt."""
    reader = QImageReader(path)
    if hasattr(reader, "setAllocationLimit"):
        reader.setAllocationLimit(1024)
    size = reader.size()
    if size.width() > box.width() or size.height() > box.height():
        reader.setScaledSize(size.scaled(box, Qt.AspectRatioMode.KeepAspectRatio))
    return reader.read()


class PickTool(QgsMapTool):
    """Clic sur la carte : la photo la plus proche."""

    def __init__(self, canvas, window):
        super().__init__(canvas)
        self.window = window
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def canvasReleaseEvent(self, event):
        self.window.pick_on_map(self.toMapCoordinates(event.pos()),
                                self.canvas().mapUnitsPerPixel() * CLICK_PIXELS)


class PhotoActions:
    """Melange a la fenetre : elle fournit `names`, `files`, `index`, `view`, `host`, `layer` et `show_photo`."""

    # -- construction ---------------------------------------------------------
    def _build_album(self) -> QListWidget:
        album = QListWidget()
        album.setViewMode(QListView.ViewMode.IconMode)
        album.setResizeMode(QListView.ResizeMode.Adjust)
        album.setMovement(QListView.Movement.Static)
        album.setUniformItemSizes(True)
        album.setIconSize(THUMB)
        album.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        album.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        album.itemSelectionChanged.connect(self._album_selected)
        album.itemDoubleClicked.connect(lambda item: (self.show_view(0), self.show_photo(album.row(item))))
        album.verticalScrollBar().valueChanged.connect(lambda _: self._thumbs.start())
        return album

    def _build_photo_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)

        def title(text):  # la colonne est rangee par objet : la photo, la carte, le fond
            label = ui.Label(text)
            ui.heading(label)
            lay.addWidget(label)

        title("Cette photo")
        self.photo_info = ui.Label()
        self.photo_info.setWordWrap(True)
        lay.addWidget(self.photo_info)
        self.source = QComboBox()
        self.source.addItem("Image du serveur (floutée, celle que verra le public)", "server")
        self.source.addItem("Mon fichier (original, non flouté)", "local")
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.setMinimumContentsLength(24)
        self.source.currentIndexChanged.connect(lambda _: self.show_photo(self.index))
        lay.addWidget(self.source)

        self.publication = QWidget()  # seulement pour une sequence lue sur le serveur
        pub = QVBoxLayout(self.publication)
        pub.setContentsMargins(0, 0, 0, 0)
        self.publish_state = ui.Label("")
        self.publish_state.setWordWrap(True)
        pub.addWidget(self.publish_state)
        self.selected = QCheckBox("Sélectionner cette photo")
        self.selected.toggled.connect(self._toggle_selection)
        pub.addWidget(self.selected)
        self.scope = QComboBox()
        for key in ("one", "selection", "all"):
            self.scope.addItem("", key)
        self.scope.currentIndexChanged.connect(lambda _: self.refresh_actions())
        pub.addWidget(self.scope)
        self.public_button = _button("Rendre public...", lambda: self._publish(True))
        self.withdraw_button = _button("Retirer du public...", lambda: self._publish(False))
        pub.addWidget(self.public_button)
        pub.addWidget(self.withdraw_button)
        lay.addWidget(self.publication)
        self.publish_hint = ui.Label("Pour publier, affichez le lot sur la carte : « Suivi → Voir sur la carte ».")
        self.publish_hint.setWordWrap(True)
        lay.addWidget(self.publish_hint)

        self.local_actions = QWidget()  # photos d'un dossier, pas encore envoyees
        loc = QVBoxLayout(self.local_actions)
        loc.setContentsMargins(0, 0, 0, 0)
        self.remove_button = _button("Retirer de l'envoi", self.remove_photos)
        loc.addWidget(self.remove_button)
        self.restore_button = _button("Remettre les photos retirées", self.restore_photos)
        loc.addWidget(self.restore_button)
        self.sync_button = _button("Recaler la trace sur cette photo", self._sync)
        loc.addWidget(self.sync_button)
        lay.addWidget(self.local_actions)

        lay.addSpacing(10)
        title("Sur la carte")
        lay.addWidget(_button("Choisir une photo sur la carte", self.activate_tool))
        lay.addSpacing(10)
        title("Fond de carte")
        row = QHBoxLayout()
        for key, label in (("plan", "Plan IGN"), ("ortho", "Ortho IGN")):
            row.addWidget(_button(label, lambda _=False, k=key: layers.show_basemap(k)))
        lay.addLayout(row)
        lay.addStretch(1)
        return tab

    # -- liste des photos -----------------------------------------------------
    def read_photos(self):
        """Photos de la couche (dans l'ordre de prise de vue) ou, sans couche, les JPEG du dossier."""
        if self.layer is None:
            self.files = service.jpeg_files(self.folder) if self.has_folder else []
            self.names = [os.path.basename(f) for f in self.files]
            self.ids = []
        else:
            order = sorted(self.layer.getFeatures(),
                           key=lambda f: (str(_value(f, "utc") or _value(f, "datetime")), str(_value(f, "file"))))
            self.ids = [f.id() for f in order]
            self.names = [str(_value(f, "file") or _value(f, "picture")) for f in order]
            folder = self.folder if self.has_folder else ""
            paths = [os.path.join(folder, n) if folder else "" for n in self.names]
            self.files = [p if p and os.path.exists(p) else "" for p in paths]
        self._fill_album()

    def reload_photos(self):
        """Apres un retrait ou une remise : relit la liste en restant au meme endroit."""
        index = self.index
        self.read_photos()
        self.index = max(0, min(index, len(self.names) - 1))
        self.refresh()

    def feature(self, index=None):
        if self.layer is None or not self.ids:
            return None
        return self.layer.getFeature(self.ids[self.index if index is None else index])

    # -- vignettes des photos ------------------------------------------------
    def _fill_album(self):
        self.album.blockSignals(True)
        self.album.clear()
        blank = QPixmap(THUMB)
        blank.fill(QColor("#dddddd"))
        chosen = set(self.layer.selectedFeatureIds()) if self.layer is not None else set()
        for i, name in enumerate(self.names):
            item = QListWidgetItem(QIcon(blank), name)
            item.setSizeHint(QSize(THUMB.width() + 12, THUMB.height() + 44))
            f = self.feature(i)
            if layer_property(self.layer, layers.UPLOAD_PROPERTY):
                if _value(f, "visibility") == "owner-only":
                    item.setText("%s\nmasquée" % name)
                elif self.layer.customProperty(layers.VISIBILITY_PROPERTY, "") == "anyone":
                    item.setText("%s\nPUBLIQUE" % name)
            self.album.addItem(item)
            item.setSelected(bool(self.ids) and self.ids[i] in chosen)
        self.album.blockSignals(False)
        self._thumbs.start()

    def load_album_thumbnails(self, limit=8):
        area = self.album.viewport().rect()
        done = 0
        for row in range(self.album.count()):
            item = self.album.item(row)
            if item.data(ROLE + 1) or not self.files[row] or not self.album.visualItemRect(item).intersects(area):
                continue
            if done >= limit:
                self._thumbs.start()
                return
            item.setIcon(QIcon(QPixmap.fromImage(scaled_image(self.files[row], THUMB))))
            item.setData(ROLE + 1, True)
            done += 1

    def _album_selected(self):
        if self.layer is not None:
            self.layer.selectByIds([self.ids[i.row()] for i in self.album.selectedIndexes()])
        self.refresh_actions()

    def chosen_photos(self):
        """Lignes des photos cochees (vignettes ou points de la carte)."""
        if self.layer is None:
            return sorted(i.row() for i in self.album.selectedIndexes())
        chosen = set(self.layer.selectedFeatureIds())
        return [i for i, fid in enumerate(self.ids) if fid in chosen]

    # -- image ----------------------------------------------------------------
    def load_image(self):
        """Affiche la photo courante : serveur ou fichier local, selon le choix et ce qui existe."""
        f = self.feature()
        local = self.files[self.index]
        url = str(_value(f, "sd"))
        self.source.setVisible(bool(url))
        self.source.setEnabled(bool(url and local))
        self.source.setToolTip("" if url and local else "Fichier original introuvable sur cet ordinateur.")
        width = float(_value(f, "width", 0) or 0)
        if local and (not url or self.source.currentData() == "local"):
            self._wanted = local
            image = QImageReader(local)
            if hasattr(image, "setAllocationLimit"):
                image.setAllocationLimit(1024)
            self._set_image(image.read(), 0)
            return
        self._wanted = url
        if url in self._cache:
            self._set_image(self._cache[url], width)
            return
        self._set_image(QImage(), width)
        if not url:
            self.photo_info.setText(self.photo_info.text() + " - image introuvable (dossier local absent).")
            return
        try:
            client = self.host.client()
        except (AttributeError, RuntimeError) as e:
            self.photo_info.setText(str(e))
            return

        def work(task):
            return client.download(url)

        def done(data, error):
            if error is not None:
                if self._wanted == url:
                    self.photo_info.setText("Image indisponible : %s" % error)
                return
            if len(self._cache) > 40:
                self._cache.clear()
            self._cache[url] = QImage.fromData(data)
            if self._wanted == url:  # l'utilisateur est peut-etre deja passe a une autre photo
                self._set_image(self._cache[url], width)

        start(FuncTask("Panoramax : image", work, done, silent=True))

    def _set_image(self, image, original_width):
        """`original_width` : largeur de la photo envoyee, quand l'image affichee est plus petite."""
        self.view.image = image
        self.view.scale = image.width() / original_width if original_width and not image.isNull() else 1.0
        self.view.update()

    # -- tri et publication ---------------------------------------------------
    def refresh_actions(self):
        """Etat de publication de la photo affichee et actions possibles."""
        layer = self.layer
        upload = layer_property(layer, layers.UPLOAD_PROPERTY)
        local = not upload and self.has_folder and self.host is not None
        self.local_actions.setVisible(local)
        if local:
            chosen = self.chosen_photos()
            self.remove_button.setText("Retirer de l'envoi les %d photos cochées" % len(chosen)
                                       if len(chosen) > 1 else "Retirer de l'envoi")
            self.remove_button.setEnabled(bool(self.names))
            self.restore_button.setVisible(os.path.isdir(os.path.join(self.folder, "_retirees")))
            self.sync_button.setVisible(bool(layer is not None and self.host.sync_source(layer)))
        f = self.feature() if upload else None
        self.publication.setVisible(f is not None and self.host is not None)
        self.publish_hint.setVisible(bool(self.upload_set) and not upload)
        if f is None:
            return
        lot_public = layer.customProperty(layers.VISIBILITY_PROPERTY, "") == "anyone"
        if _value(f, "visibility") == "owner-only":
            state = "Cette photo : masquée, visible de vous seul."
        elif lot_public:
            state = "Cette photo : PUBLIQUE."
        else:
            state = "Cette photo : privée (le lot n'est pas public)."
        self.publish_state.setText(state)
        chosen = layer.selectedFeatureCount()
        self.selected.blockSignals(True)
        self.selected.setChecked(f.id() in layer.selectedFeatureIds())
        self.selected.blockSignals(False)
        for i, label in enumerate(("Cette photo", "Les photos sélectionnées (%d)" % chosen, "Tout le lot")):
            self.scope.setItemText(i, label)
        usable = self.scope.currentData() != "selection" or chosen > 0
        scope = self.scope.currentData()
        targets = [f] if scope == "one" else list(layer.selectedFeatures() if scope == "selection" else layer.getFeatures())
        masked = [str(_value(t, "visibility")) == "owner-only" for t in targets]
        # rien a publier si tout est deja public ; rien a masquer si tout l'est deja
        self.public_button.setEnabled(usable and (not lot_public or any(masked)))
        self.withdraw_button.setEnabled(usable and not all(masked))

    def remove_photos(self):
        rows = self.chosen_photos()
        names = [self.names[i] for i in rows] if len(rows) > 1 else self.names[self.index:self.index + 1]
        if names and self.host is not None:
            self.host.do_remove(names, self.folder)

    def restore_photos(self):
        self.host.do_remove([], self.folder, restore=True)

    def _sync(self):
        f = self.feature()
        if f is not None:
            self.host.start_sync(self.layer, str(_value(f, "utc")))

    def _toggle_selection(self, on):
        f = self.feature()
        if f is not None:
            (self.layer.select if on else self.layer.deselect)(f.id())
            self.refresh_actions()

    def _publish(self, public):
        scope = self.scope.currentData()
        if scope == "one":
            pictures = [str(_value(self.feature(), "picture"))]
        elif scope == "selection":
            pictures = [str(_value(x, "picture")) for x in self.layer.selectedFeatures()]
        else:
            pictures = []
        self.host.publish_layer(self.layer, pictures, public)

    # -- carte ----------------------------------------------------------------
    def _map_selection_changed(self, *_):
        chosen = self.layer.selectedFeatureIds()
        self.album.blockSignals(True)
        for i, fid in enumerate(self.ids):
            self.album.item(i).setSelected(fid in chosen)
        self.album.blockSignals(False)
        # Un seul point selectionne sur la carte : on montre sa photo.
        if len(chosen) == 1 and chosen[0] in self.ids and self.stack.currentIndex() != 2:
            self.show_photo(self.ids.index(chosen[0]))
        self.refresh_actions()

    def activate_tool(self):
        iface = self._iface()
        if iface:
            if self.tool is None:
                self.tool = PickTool(iface.mapCanvas(), self)
            iface.mapCanvas().setMapTool(self.tool)

    def pick_on_map(self, point, tolerance):
        """Photo la plus proche du point clique (coordonnees de la carte), dans la limite de la tolerance."""
        best = None
        canvas_crs = self._iface().mapCanvas().mapSettings().destinationCrs()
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
            self.status.setText("Aucune photo à cet endroit.")

    def _iface(self):
        return getattr(self.host, "iface", None)

    def mark_on_map(self):
        follow = getattr(self.host, "follow_photo", None)
        if follow is not None and self.names and self.has_folder:
            follow(self.names[self.index], self.folder)
        iface, f = self._iface(), self.feature()
        if not iface or f is None or f.geometry().isEmpty():
            self.hide_marker()
            return
        canvas = iface.mapCanvas()
        point = QgsCoordinateTransform(self.layer.crs(), canvas.mapSettings().destinationCrs(),
                                       QgsProject.instance()).transform(f.geometry().asPoint())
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

    def hide_marker(self):
        if self.marker is not None:
            self.marker.hide()

    # -- nettoyage ------------------------------------------------------------
    def watch_layer(self, layer):
        if self.layer is not None:
            try:
                self.layer.selectionChanged.disconnect(self._map_selection_changed)
            except (TypeError, RuntimeError):
                pass
        self.layer = layer
        if layer is not None:
            layer.selectionChanged.connect(self._map_selection_changed)

    def _layers_removed(self, layer_ids):
        if self.layer is not None and self.layer.id() in layer_ids:
            self.watch_layer(None)
            self._context = None
            self.ids, self.names, self.files, self.items = [], [], [], []
            self.album.clear()
            self.view.image, self.view.boxes, self.view.current, self.view.dots = QImage(), [], [], []
            self.view.update()
            self.hide_marker()

    def release_tool(self):
        iface = self._iface()
        if iface and self.tool is not None and iface.mapCanvas().mapTool() is self.tool:
            iface.mapCanvas().unsetMapTool(self.tool)

    def shutdown(self):
        try:
            QgsProject.instance().layersWillBeRemoved.disconnect(self._layers_removed)
        except (TypeError, RuntimeError):
            pass
        self.watch_layer(None)
        self.release_tool()
        if self.marker is not None:
            self._iface().mapCanvas().scene().removeItem(self.marker)
            self.marker = None
        self.close()


def notes_folder(upload_set: str) -> str:
    """Ou garder les notes d'un lot dont les images ne sont pas sur ce poste."""
    path = os.path.join(QgsApplication.qgisSettingsDirPath(), "streetcam2panoramax", "lots", upload_set or "sans_lot")
    os.makedirs(path, exist_ok=True)
    return path
