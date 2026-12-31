"""Volet « Calage » : la photo a gauche, quatre etapes a droite (camera, hauteur, recalage, publier).

La carte de QGIS sert de vue de dessus. Les calculs passent par les traitements Processing du plugin.
"""
from __future__ import annotations

import json
import math
import os

from qgis.core import (Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem,
                       QgsCoordinateTransform, QgsFeature, QgsFeatureRequest, QgsGeometry, QgsLineSymbol, QgsMarkerSymbol,
                       QgsPalLayerSettings, QgsPointXY, QgsProject, QgsRectangle, QgsRendererCategory,
                       QgsSingleSymbolRenderer, QgsVectorLayer, QgsVectorLayerSimpleLabeling)
from qgis.gui import QgsMapToolEmitPoint, QgsMapToolPan, QgsVertexMarker
from qgis.PyQt.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QImageReader, QPainter, QPen, QPixmap
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                                 QListWidgetItem, QPushButton, QScrollArea, QSpinBox, QSplitter, QTabWidget, QToolTip,
                                 QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QFrame, QHeaderView)

from . import layers
from . import ui
from .help import HelpBox
from .core import calibration, service
from .tag_dialog import PhotoView, _pos

WGS84 = "EPSG:4326"
TAB_CAMERA, TAB_HEIGHT, TAB_SHIFT, TAB_PUBLISH = range(4)
BAND, OBJECT, TAPE = range(3)
PROMPTS = {BAND: ("Cliquez deux points d'un même bord d'une bande du passage piéton, puis un point de l'autre bord",
                  ("1", "2", "3")),
           OBJECT: ("Cliquez le pied de l'objet, puis son sommet", ("pied", "sommet"))}
STATES = ((calibration.ENCADRE, "#1f9d55", "encadré par deux repères"),
          (calibration.PROLONGE, "#f08c00", "prolongé d'un seul côté"),
          (calibration.NON_RECALE, "#d63a2f", "non recalé"))
GOOD, PENDING, BAD = "#1c6b3c", "#1f5f99", "#a3261d"
# etat d'un jalon : fait en vert, a faire en orange, accepte sans repere en gris
STOP_COLOURS = {"cale": "#1f9d55", "a_faire": "#f08c00", "passe": "#8a8a8a"}
STOP_LABELS = {"cale": "calé", "a_faire": "à faire", "passe": "accepté sans repère"}


def metres(value):
    return ("%.1f" % value).replace(".", ",")


def stop_text(stop):
    if stop["reperes"]:
        many = "%d repères" % len(stop["reperes"]) if len(stop["reperes"]) > 1 else "repère posé"
        return "%s, décalage %s m%s" % (many, metres(stop["decalage"]), ", à vérifier" if stop.get("a_verifier") else "")
    if stop["etat"] == "cale":
        return "calé par les repères voisins"
    turn = stop["etat"] == "a_faire" and stop.get("virage")
    return "conseillé après un virage" if turn else STOP_LABELS[stop["etat"]]
TRACK_NAME, STOPS_NAME = "Calage : parcours", "Calage : jalons"
MARKS_NAME, GAPS_NAME = "Calage : repères", "Calage : écarts"
SEEN = "#d500f9"  # visees et selection : une couleur qui n'est celle d'aucun etat
AIMING = "#ffd400"  # la visee en cours
CLICK_PIXELS, SNAP_PIXELS, ZOOM_HALF_M = 14, 12, 12.0


def _label(text="", muted=False, colour=""):
    label = ui.Label(text)
    label.setWordWrap(True)
    if muted:
        label.setStyleSheet("color: #3f465a;")
    if colour:
        label.setStyleSheet("color: %s;" % colour)
    return label


def _title(text):
    label = ui.Label(text)
    ui.heading(label)
    return label


def _row(title, detail, state="", colour=GOOD):
    state = "&nbsp;&nbsp;<span style='color:%s'><b>%s</b></span>" % (colour, state) if state else ""
    label = _label("<b>%s</b>%s<br>%s" % (title, state, detail))
    label.setTextFormat(Qt.TextFormat.RichText)
    return label


def _button(text, action, tip=""):
    button = QPushButton(text)
    button.clicked.connect(lambda _: action())
    if tip:
        button.setToolTip(tip)
    return button


def _clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().hide()
            item.widget().deleteLater()


class CoverageBar(QWidget):
    """Le parcours en une barre : chaque portion prend la couleur de son etat de recalage."""

    THICK, MARGIN = 12, 2

    def __init__(self):
        super().__init__()
        self.track = []
        self.setMinimumHeight(self.THICK + 4)

    def set_track(self, track):
        self.track = track
        self.update()

    def _x(self, meters):
        total = self.track[-1]["m"] if self.track else 0
        return self.MARGIN + (self.width() - 2 * self.MARGIN) * (meters / total if total else 0)

    def paintEvent(self, event):
        p = QPainter(self)
        colours = {state: colour for state, colour, _ in STATES}
        top = (self.height() - self.THICK) / 2
        p.fillRect(QRectF(self.MARGIN, top, self.width() - 2 * self.MARGIN, self.THICK), QColor("#d0d0d0"))
        for a, b in zip(self.track, self.track[1:]):
            left = self._x(a["m"])
            p.fillRect(QRectF(left, top, self._x(b["m"]) - left + 0.5, self.THICK), QColor(colours[b["etat"]]))


class TrackBar(CoverageBar):
    """La barre du parcours et ses jalons, colores selon ce qui reste a faire ; un clic y conduit."""

    RADIUS = 11

    def __init__(self):
        super().__init__()
        self.stops, self.current, self.on_stop = [], 0, None
        self.MARGIN = self.RADIUS + 2
        self.setMinimumHeight(2 * self.RADIUS + 10)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_stops(self, stops, current):
        self.stops, self.current = stops, current
        self.update()

    def _radius(self):
        """Les ronds rapetissent quand deux jalons sont proches, sans devenir illisibles."""
        places = [self._x(s["m"]) for s in self.stops]
        gap = min((b - a for a, b in zip(places, places[1:])), default=2 * self.RADIUS)
        return max(8.0, min(float(self.RADIUS), gap / 2))

    def stop_at(self, x):
        if not self.stops or not self.track:
            return -1
        return min(range(len(self.stops)), key=lambda i: abs(self._x(self.stops[i]["m"]) - x))

    def describe(self, i):
        return "Jalon %d, à %d m : %s" % (i + 1, round(self.stops[i]["m"]), stop_text(self.stops[i]))

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.track:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        radius, y = self._radius(), self.height() / 2
        font = p.font()
        font.setPixelSize(max(9, int(radius * 1.1)))
        font.setBold(True)
        p.setFont(font)
        for i, stop in enumerate(self.stops):
            c = QPointF(self._x(stop["m"]), y)
            if i == self.current:
                p.setPen(QPen(QColor("#1a1a1a"), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(c, radius + 3, radius + 3)
            colour = QColor(STOP_COLOURS[stop["etat"]])
            full = stop["etat"] != "cale" or bool(stop["reperes"])  # blanc cercle de vert : cale par les voisins
            p.setPen(QPen(QColor("#ffffff") if full else colour, 1.5 if full else 2.5))
            p.setBrush(colour if full else QColor("#ffffff"))
            p.drawEllipse(c, radius, radius)
            p.setPen(QColor("#ffffff") if full else colour)
            p.drawText(QRectF(c.x() - radius, c.y() - radius, 2 * radius, 2 * radius),
                       Qt.AlignmentFlag.AlignCenter, str(i + 1))

    def mouseMoveEvent(self, event):
        i = self.stop_at(_pos(event).x())
        if i >= 0:
            QToolTip.showText(self.mapToGlobal(_pos(event)), self.describe(i), self)

    def mouseReleaseEvent(self, event):
        i = self.stop_at(_pos(event).x())
        if i >= 0 and self.on_stop is not None and event.button() == Qt.MouseButton.LeftButton:
            self.on_stop(i)


def _reference_vector(layer):
    """Une couche vecteur sur laquelle accrocher (PCRS) : ni des photos, ni les couches du calage."""
    return isinstance(layer, QgsVectorLayer) and layer.providerType() != "memory" \
        and not layer.customProperty(layers.FOLDER_PROPERTY, "")


class BrowseTool(QgsMapToolPan):
    """Glisser deplace la carte comme d'habitude ; un simple clic va au repere ou au jalon clique."""

    def __init__(self, canvas, clicked):
        super().__init__(canvas)
        self.clicked, self._down = clicked, None

    def canvasPressEvent(self, event):
        self._down = event.pos()
        super().canvasPressEvent(event)

    def canvasReleaseEvent(self, event):
        still = self._down is not None and (event.pos() - self._down).manhattanLength() < 5
        self._down = None
        # le point se lit avant : un clic simple recentre la carte, et le meme pixel designe ensuite autre chose
        point = self.toMapCoordinates(event.pos()) if still and event.button() == Qt.MouseButton.LeftButton else None
        super().canvasReleaseEvent(event)
        if point is not None:
            self.clicked(point)


class AimView(PhotoView):
    """La photo ou l'on vise des points : un clic pose un point, une loupe suit la souris."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(320, 180)
        self.setMouseTracking(True)
        self.points, self.names, self._hover = [], (), None
        self.seen = []  # visees enregistrees sur cette photo : (u, v, nom)
        self.on_point = None

    def show_file(self, path):
        reader = QImageReader(path)
        if hasattr(reader, "setAllocationLimit"):
            reader.setAllocationLimit(1024)
        self.image = reader.read()
        self.points, self.seen = [], []
        self.update()

    def mousePressEvent(self, event):
        pass

    def mouseMoveEvent(self, event):
        self._hover = _pos(event)
        self.update()

    def leaveEvent(self, event):
        self._hover = None
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.target().contains(_pos(event)):
            return
        if self.on_point is not None:
            self.on_point(*self.to_image(_pos(event)))

    def paintEvent(self, event):
        p = QPainter(self)
        if self.image.isNull():
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Aucune photo")
            return
        p.drawImage(self.target(), self.image)
        for u, v, name in self.seen:
            c = self.to_widget(u, v)
            for colour, width in (("#ffffff", 5), (SEEN, 3)):
                p.setPen(QPen(QColor(colour), width))
                p.drawEllipse(c, 12, 12)
                p.drawLine(c - QPoint(20, 0), c - QPoint(5, 0))
                p.drawLine(c + QPoint(5, 0), c + QPoint(20, 0))
                p.drawLine(c - QPoint(0, 20), c - QPoint(0, 5))
                p.drawLine(c + QPoint(0, 5), c + QPoint(0, 20))
            box = QRect(c.x() + 16, c.y() - 34, 36, 20)
            p.fillRect(box, QColor(SEEN))
            p.setPen(QColor("#ffffff"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, name)
        p.setPen(QPen(QColor("#ffd400"), 2))
        for i, (u, v) in enumerate(self.points):
            c = self.to_widget(u, v)
            p.drawEllipse(c, 9, 9)
            p.drawLine(c - QPoint(15, 0), c + QPoint(15, 0))
            p.drawLine(c - QPoint(0, 15), c + QPoint(0, 15))
            p.drawText(c + QPoint(12, -12), self.names[i] if i < len(self.names) else "")
        if self._hover is not None and self.target().contains(self._hover) and self.on_point is not None:
            self._paint_loupe(p)

    def _paint_loupe(self, p):
        x, y = self.to_image(self._hover)
        side = max(40, self.image.width() // 24)
        size = max(120, self.height() // 3)
        place = QRect(6 if self._hover.x() > self.width() / 2 else self.width() - size - 6, 6, size, size)
        p.drawImage(place, self.image, QRect(int(x - side / 2), int(y - side / 2), side, side))
        p.setPen(QPen(QColor("#ffd400"), 1))
        p.drawRect(place)
        c = place.center()
        p.drawLine(c - QPoint(12, 0), c + QPoint(12, 0))
        p.drawLine(c - QPoint(0, 12), c + QPoint(0, 12))


class CalibratePanel(QWidget):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.folder, self.files, self.index, self.status = "", [], 0, {}
        self.method, self.stop = BAND, 0
        self.marker, self.tool, self.previous_tool, self.aimed = None, None, None, None
        self.first = self.before = None  # visee precedente a croiser, cadrage a rendre apres la visee
        self.seen = None  # date du fichier de calage lu
        self.ring = None  # anneau sur la carte : le jalon choisi
        self.mark, self.rows, self.browse = None, [], None  # repere choisi, lignes du tableau, outil de carte
        self._build()
        if self._canvas() is not None:
            self._canvas().selectionChanged.connect(self._map_selection)
        ui.dress(self)
        ui.fit_tabs(self.tabs)

    # ------------------------------------------------------------ interface --
    def _page(self, buttons, key):
        """Onglet : contenu qui defile, boutons de navigation toujours visibles en bas."""
        page = QWidget()
        outer = QVBoxLayout(page)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.addWidget(HelpBox(key))
        area.setWidget(body)
        outer.addWidget(area, 1)
        row = QHBoxLayout()
        for i, button in enumerate(buttons):
            if i == len(buttons) - 1:
                row.addStretch(1)
            row.addWidget(button)
        outer.addLayout(row)
        return page, lay

    def _build(self):
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        lay.addWidget(split)
        left = QWidget()
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        self.prompt = _label()
        column.addWidget(self.prompt)
        self.view = AimView()
        self.view.on_point = self.aim
        column.addWidget(self.view, 1)
        row = QHBoxLayout()
        row.addWidget(_button("\u25c0", lambda: self.show_photo(self.index - 1), "Photo précédente"))
        row.addWidget(ui.Label("Photo"))
        self.number = QSpinBox()
        self.number.setKeyboardTracking(False)
        self.number.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.number.setToolTip("Saisissez un numéro pour aller à cette photo")
        self.number.valueChanged.connect(lambda value: self.show_photo(value - 1))
        row.addWidget(self.number)
        self.photo_count = ui.Label("")
        row.addWidget(self.photo_count)
        row.addWidget(_button("\u25b6", lambda: self.show_photo(self.index + 1), "Photo suivante"))
        row.addStretch(1)
        self.follow_map = QCheckBox("Suivre la photo choisie sur la carte")
        self.follow_map.setChecked(True)
        row.addWidget(self.follow_map)
        column.addLayout(row)
        split.addWidget(left)
        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(360)
        split.addWidget(self.tabs)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        self._camera_tab()
        self._height_tab()
        self._shift_tab()
        self._publish_tab()
        self.tabs.currentChanged.connect(lambda _: self._tab_changed())

    def _camera_tab(self):
        page, lay = self._page([_button("Choisir un autre objectif", lambda: self.host.goto_send()),
                                _button("Hauteur", lambda: self.tabs.setCurrentIndex(TAB_HEIGHT))], "camera")
        lay.addWidget(_title("Lu automatiquement"))
        self.camera_rows = QVBoxLayout()
        lay.addLayout(self.camera_rows)
        lay.addStretch(1)
        self.tabs.addTab(page, "1 Caméra")

    def _height_tab(self):
        page, lay = self._page([_button("\u2190 Caméra", lambda: self.tabs.setCurrentIndex(TAB_CAMERA)),
                                _button("Garder et recaler", lambda: self.tabs.setCurrentIndex(TAB_SHIFT))], "hauteur")
        lay.addWidget(_title("Comment obtenir la hauteur"))
        row = QHBoxLayout()
        self.methods = []
        for i, text in enumerate(("Bande piétonne", "Objet connu", "Saisie au mètre")):
            button = _button(text, lambda i=i: self.set_method(i))
            button.setCheckable(True)
            self.methods.append(button)
            row.addWidget(button)
        lay.addLayout(row)
        self.size_label = _label(muted=True)
        lay.addWidget(self.size_label)
        self.size = QDoubleSpinBox()
        self.size.setRange(0.05, 20.0)
        self.size.setSingleStep(0.05)
        self.size.setSuffix(" m")
        lay.addWidget(self.size)
        self.tape = QDoubleSpinBox()
        self.tape.setRange(0.0, 5.0)
        self.tape.setSingleStep(0.05)
        self.tape.setSuffix(" m")
        self.tape.setSpecialValueText("non renseignée")
        self.tape.setKeyboardTracking(False)
        self.tape.valueChanged.connect(lambda _: self.save_tape())
        lay.addWidget(self.tape)
        # la liste vaut pour les deux mesures sur photo, pas pour la saisie au metre
        self.measure_box = QWidget()
        box = QVBoxLayout(self.measure_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(_title("Mesures sur photo (bandes et objets)"))
        box.addWidget(_label("Une mesure suffit. D'autres, facultatives, confortent le résultat : "
                             "la hauteur retenue est leur médiane.", muted=True))
        self.measure_list = QListWidget()
        self.measure_list.setMaximumHeight(110)
        box.addWidget(self.measure_list)
        box.addWidget(_button("Retirer la mesure choisie", self.remove_measure))
        lay.addWidget(self.measure_box)
        self.height_value = _label()
        self.height_value.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.height_value)
        self.tilt_warning = _label(colour="#9a4d00")
        lay.addWidget(self.tilt_warning)
        lay.addWidget(_label("Montage (la hauteur ne vaut que pour lui)", muted=True))
        self.mount = QLineEdit()
        self.mount.setPlaceholderText("ex. guidon, 9 h à 10 h 30")
        self.mount.editingFinished.connect(self.save_mount)
        lay.addWidget(self.mount)
        lay.addStretch(1)
        self.tabs.addTab(page, "2 Hauteur")

    def _shift_tab(self):
        page, lay = self._page([_button("\u2190 Hauteur", lambda: self.tabs.setCurrentIndex(TAB_HEIGHT)),
                                _button("Vérifier et publier", lambda: self.tabs.setCurrentIndex(TAB_PUBLISH))], "recalage")
        lay.addWidget(_label("Vue de dessus (référence)", muted=True))
        row = QHBoxLayout()
        self.reference = QComboBox()
        self.reference.setEditable(True)
        row.addWidget(self.reference, 1)
        row.addWidget(_button("Orthophoto IGN", self.add_ortho, "Ajoute l'orthophoto de l'IGN à la carte"))
        lay.addLayout(row)
        head = QHBoxLayout()
        head.addWidget(_title("Parcours recalé"))
        head.addStretch(1)
        self.covered = ui.Label("")
        head.addWidget(self.covered)
        lay.addLayout(head)
        self.bar = TrackBar()
        self.bar.on_stop = self.go_to_stop
        lay.addWidget(self.bar)
        self.coverage = _label("", muted=True)
        lay.addWidget(self.coverage)
        self.stop_table = QTreeWidget()
        self.stop_table.setHeaderLabels(["Jalon", "Photo", "État"])
        self.stop_table.setRootIsDecorated(False)
        self.stop_table.setUniformRowHeights(True)
        self.stop_table.setMinimumHeight(110)
        header = self.stop_table.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.stop_table.itemClicked.connect(
            lambda item, _: self.go_to_stop(*self.rows[self.stop_table.indexOfTopLevelItem(item)]))
        lay.addWidget(self.stop_table, 1)
        self.btn_pick = _button("Pointer sur la carte", self.pick_true,
                                "Puis cliquez, sur la carte, le même élément que dans la photo")
        self.btn_pick.hide()
        lay.addWidget(self.btn_pick)
        row = QHBoxLayout()
        self.btn_gap = _button("Prochain à faire", self.next_gap)
        self.btn_skip = _button("Passer ce jalon", self.toggle_skip,
                                "Rien de reconnaissable à pointer : accepter ce jalon sans repère")
        self.btn_remove = _button("Retirer le repère", self.remove_current)
        for button in (self.btn_gap, self.btn_skip, self.btn_remove):
            row.addWidget(button)
        lay.addLayout(row)
        self.tabs.addTab(page, "3 Recalage")

    def _publish_tab(self):
        self.btn_publish = _button("Publier", lambda: self.host.publish_from_calibration())
        page, lay = self._page([_button("\u2190 Recalage", lambda: self.tabs.setCurrentIndex(TAB_SHIFT)), self.btn_publish], "publier")
        lay.addWidget(_title("Ce qui partira avec les photos"))
        self.publish_rows = QVBoxLayout()
        lay.addLayout(self.publish_rows)
        legend = "<br>".join("<span style='color:%s'>\u2501\u2501</span> %s" % (colour, text)
                             for _, colour, text in STATES)
        lay.addWidget(_label(legend))
        self.publish_warning = _label(colour="#9a4d00")
        lay.addWidget(self.publish_warning)
        self.publish_refused = _label(muted=True)
        lay.addWidget(self.publish_refused)
        lay.addWidget(_label("Les tags sont écrits à l'envoi. Une erreur vue ensuite se corrige dans "
                             "Panoramax2Vector ou en republiant.", muted=True))
        lay.addStretch(1)
        self.tabs.addTab(page, "4 Publier")

    # --------------------------------------------------------------- donnees --
    def set_folder(self, folder):
        changed = folder != self.folder
        self.folder = folder
        self.files = service.jpeg_files(folder) if os.path.isdir(folder) else []
        if changed:
            self.index, self.stop, self.first = 0, 0, None
            self.status = {}
            self.tabs.setCurrentIndex(TAB_CAMERA)
            self.set_method(BAND)
            self.show_photo(0)
        self.refresh()

    def refresh(self):
        if not self.files:
            self.status = {}
            self._fill()
            return

        self.seen = self._stamp()

        def done(res, ctx):
            status = json.loads(res["RESULT"])
            if os.path.normpath(status["dossier"]) == os.path.normpath(self.folder):
                self.status = status
                self._fill()

        self.host.background("calibration", "calibration_status",
                             {"FOLDER": self.folder, "LENS": self.host.lens_file()}, "Calage", done)

    def run(self, name, params, title, on_done=None):
        params = dict(params, FOLDER=self.folder)

        def done(res, ctx):
            if on_done:
                on_done(res)
            self.refresh()
            self.host.refresh_send_summary()

        self.host.run_alg(name, params, title, done, load=False, on_error=lambda _: self.refresh(), key="calage")

    def show_photo(self, index):
        self._stop_picking()
        self.aimed = None
        if self.files:
            self.index = max(0, min(index, len(self.files) - 1))
        self.view.show_file(self.files[self.index] if self.files else "")
        self.number.blockSignals(True)
        self.number.setRange(1 if self.files else 0, len(self.files))
        self.number.setValue(self.index + 1 if self.files else 0)
        self.number.blockSignals(False)
        self.number.setToolTip("%s : saisissez un numéro pour aller à une autre photo" % self.name()
                               if self.files else "Aucune photo")
        self.photo_count.setText("sur %d" % len(self.files))
        self._allow_pick(False)
        self._show_seen()

    def _show_seen(self):
        """Les visees des reperes pris sur la photo affichee."""
        self.view.seen = [(r["u"], r["v"], r["id"]) for r in self.status.get("reperes", [])
                          if r["photo"] == self.name() and "u" in r] if self.tabs.currentIndex() == TAB_SHIFT else []
        self.view.update()

    def _allow_pick(self, on):
        """Le bouton n'apparait que lorsqu'un element vise attend sa vraie position."""
        self.btn_pick.setEnabled(on)
        self.btn_pick.setVisible(on)

    def follow(self, name):
        """Photo choisie sur la carte ou dans la fenetre des photos ; jamais pendant qu'on vise des points."""
        if not self.follow_map.isChecked() or self.aimed is not None or self.view.points or name == self.name():
            return
        names = [os.path.basename(f) for f in self.files]
        if name in names:
            self.show_photo(names.index(name))

    def _map_selection(self, layer):
        if not isinstance(layer, QgsVectorLayer):
            return
        folder = layer.customProperty(layers.FOLDER_PROPERTY, "")
        if folder and self.folder and os.path.normpath(folder) == os.path.normpath(self.folder) \
                and layer.selectedFeatureCount() == 1 and layer.fields().indexOf("file") >= 0:
            self.follow(str(layer.selectedFeatures()[0]["file"]))

    def _stamp(self):
        try:
            return os.path.getmtime(os.path.join(self.folder, calibration.FILE))
        except OSError:
            return 0

    def enterEvent(self, event):
        """Le dossier a pu changer ailleurs (autre outil, autre fenetre) : relire avant de montrer des chiffres."""
        if self.files and self._stamp() != self.seen:
            self.refresh()
        super().enterEvent(event)

    def name(self):
        return os.path.basename(self.files[self.index]) if self.files else ""

    def _tab_changed(self):
        self._stop_picking()
        self.view.points, self.aimed, self.first = [], None, None
        self._allow_pick(False)
        self._prompt()
        self.view.update()
        tab = self.tabs.currentIndex()
        if tab in (TAB_SHIFT, TAB_PUBLISH):
            layers.ensure_basemap()  # projet neuf : on ne recale pas sur une carte vide
            self._fill_reference()
            self._draw_map(zoom=True)
        if tab == TAB_SHIFT:
            self.go_to_stop(self.stop, self.mark)
            self._browse()
        else:
            self._unmark_stop()
            self._release_browse()
        self._show_seen()
        if self.files:
            self.refresh()

    def _prompt(self, text=""):
        tab = self.tabs.currentIndex()
        if not text:
            if tab == TAB_HEIGHT:
                text = PROMPTS[self.method][0] if self.method in PROMPTS else \
                    "Saisissez la hauteur mesurée au mètre, caméra en place"
            elif tab == TAB_SHIFT:
                text = "Cliquez un élément au sol dans la photo, puis le même élément sur la carte"
            elif tab == TAB_PUBLISH:
                text = "Le parcours est coloré sur la carte selon le recalage. Les photos ne changent pas"
        self.prompt.setText(text)

    def set_method(self, method):
        self.method = method
        for i, button in enumerate(self.methods):
            button.setChecked(i == method)
        self.size_label.setText("Largeur réelle d'une bande" if method == BAND else "Hauteur réelle de l'objet")
        self.size_label.setVisible(method != TAPE)
        self.size.setVisible(method != TAPE)
        self.size.setValue(0.5 if method == BAND else 1.0)
        self.tape.setVisible(method == TAPE)
        self.measure_box.setVisible(method != TAPE)
        self.tilt_warning.setVisible(method != TAPE)
        self.view.points = []
        self.view.update()
        self._prompt()

    # ----------------------------------------------------------- remplissage --
    def _fill(self):
        s = self.status
        self._fill_camera(s)
        self._fill_height(s)
        self._fill_shift(s)
        self._fill_publish(s)
        height = bool(s and s["hauteur"][0])
        self.tabs.setTabText(TAB_CAMERA, "1 Caméra \u2713" if s and s["objectif"]["photos"] else "1 Caméra")
        self.tabs.setTabText(TAB_HEIGHT, "2 Hauteur \u2713" if height else "2 Hauteur")
        ui.fit_tabs(self.tabs)
        if self.tabs.currentIndex() in (TAB_SHIFT, TAB_PUBLISH):
            self._draw_map()

    def _fill_camera(self, s):
        _clear(self.camera_rows)
        if not s:
            self.camera_rows.addWidget(_label("Choisissez un dossier d'images.", muted=True))
            return
        lens, tilt = s["objectif"], s["inclinaison"]
        self.camera_rows.addWidget(_row("Photos", "%d dans le dossier, %d géolocalisées"
                                        % (s["photos"], len(s["trace"]))))
        detail = lens["texte"] or "non reconnu : les photos partent sans tag d'objectif"
        if lens["refus"]:
            detail += "<br>Refusé : " + lens["refus"]
        self.camera_rows.addWidget(_row("Objectif", detail, "reconnu" if lens["photos"] else "absent",
                                        GOOD if lens["photos"] else BAD))
        sources = {"gopro": "capteurs de la vidéo", "image": "lu dans l'image", "saisie": "saisi",
                   "exif": "champs des photos"}
        detail = ", ".join(sources.get(x, x) for x in tilt["sources"]) or "inconnu"
        self.camera_rows.addWidget(_row("Tangage et roulis", "%s, %d photo(s)" % (detail, tilt["photos"]),
                                        "lus" if tilt["photos"] else "absents", GOOD if tilt["photos"] else BAD))

    def _fill_height(self, s):
        self.measure_list.clear()
        meters = s.get("hauteur", [None, 0])[0] if s else None
        self.tape.blockSignals(True)
        self.tape.setValue(meters or 0.0)
        self.tape.blockSignals(False)
        found = s.get("mesures", []) if s else []
        for m in found:
            self.measure_list.addItem("Photo %s, %s : %.2f m" % (
                os.path.splitext(m["photo"])[0], "objet" if m["methode"] == calibration.OBJET else "bande", m["m"]))
        if not meters:
            text = "Hauteur non renseignée"
        elif found and not s.get("au_metre"):
            values = [m["m"] for m in found]
            text = "<b style='font-size:x-large'>%.2f m</b><br>médiane de %d mesure(s), de %.2f à %.2f m" % (
                meters, len(values), min(values), max(values))
        else:
            text = "<b style='font-size:x-large'>%.2f m</b><br>saisie au mètre" % meters
            if found:
                text += ", qui remplace les mesures sur photo"
        self.height_value.setText(text)
        self.tilt_warning.setText("Tangage inconnu : la valeur vaut pour des mesures prises à la même distance. "
                                  "Erreur possible de plus de 10 cm."
                                  if s and not s["inclinaison"]["photos"] else "")
        if not self.mount.hasFocus():
            self.mount.setText(s.get("montage", "") if s else "")

    def _fill_reference(self):
        """Liste des fonds de la carte, dont l'un sert de reference au recalage."""
        found = QgsProject.instance().mapLayers().values()
        names = [l.name() for l in found if l.type() == Qgis.LayerType.Raster]
        names += [l.name() for l in found if _reference_vector(l)]
        current = self.reference.currentText()
        self.reference.clear()
        self.reference.addItems(names)
        if current:
            self.reference.setCurrentText(current)

    def _fill_shift(self, s):
        self._fill_reference()
        stops = s.get("jalons", [])
        self.stop = max(0, min(self.stop, len(stops) - 1))
        self.bar.set_track(s.get("trace", []))
        self.bar.set_stops(stops, self.stop)
        meters = s.get("metres")
        if meters:
            done = meters[calibration.ENCADRE] + meters[calibration.PROLONGE]
            self.covered.setText("<span style='color:%s'><b>%d m sur %d m</b></span>" % (
                GOOD if not meters[calibration.NON_RECALE] else "#9a4d00", done, sum(meters.values())))
        else:
            self.covered.setText("")
        self.coverage.setText("Vert : calé. Orange : à faire. Gris : accepté sans repère." if stops else "")
        if s and not s["hauteur"][0]:
            self.coverage.setText("Renseignez d'abord la hauteur de la caméra (onglet 2).")
        elif s.get("precision"):  # ce que les photos recalees annonceront : a savoir avant de publier
            self.coverage.setText(self.coverage.text() + "<br>" + s["precision"])
        self.stop_table.clear()
        self.rows = []
        names = [os.path.basename(f) for f in self.files]
        for i, stop in enumerate(stops):
            for mark in [self._landmark(x) for x in stop["reperes"]] or [None]:
                photo = mark["photo"] if mark else stop["photo"]
                state = "%s : repère posé, décalage %s m%s" % (
                    mark["id"], metres(math.hypot(mark["e"], mark["n"])),
                    ", à vérifier" if mark.get("a_verifier") else "") if mark else stop_text(stop)
                item = QTreeWidgetItem([str(i + 1), str(names.index(photo) + 1) if photo in names else photo, state])
                dot = QPixmap(12, 12)
                dot.fill(QColor(STOP_COLOURS[stop["etat"]]))
                item.setIcon(0, QIcon(dot))
                item.setForeground(2, QColor("#9a4d00" if stop["etat"] == "a_faire" else "#1a1a1a"))
                self.stop_table.addTopLevelItem(item)
                self.rows.append((i, mark["id"] if mark else None))
        current = self._current()
        if current and self.mark not in current["reperes"]:
            self.mark = current["reperes"][-1] if current["reperes"] else None
        self._show_seen()
        self._fill_actions()

    def _landmark(self, ident):
        return next((r for r in self.status.get("reperes", []) if r["id"] == ident), None)

    def _current(self):
        stops = self.status.get("jalons", [])
        return stops[self.stop] if 0 <= self.stop < len(stops) else None

    def _fill_actions(self):
        stop = self._current()
        if stop and (self.stop, self.mark) in self.rows:
            self.stop_table.setCurrentItem(self.stop_table.topLevelItem(self.rows.index((self.stop, self.mark))))
        skipped = bool(stop and stop["etat"] == "passe")
        self.btn_skip.setText("Reprendre ce jalon" if skipped else "Passer ce jalon")
        self.btn_skip.setEnabled(bool(stop) and stop["etat"] != "cale")
        self.btn_remove.setEnabled(bool(stop and self.mark))
        self._fill_gap()

    def _fill_publish(self, s):
        _clear(self.publish_rows)
        self.btn_publish.setEnabled(bool(s))
        self.publish_warning.setText("")
        self.publish_refused.setText("")
        if not s:
            return
        meters = s["hauteur"][0]
        self.show_send_count()

        def add(title, count, detail):
            ready = count > 0
            self.publish_rows.addWidget(_row(title, "%s, %d photo(s)" % (detail, count),
                                             "prêt" if ready else "absent", GOOD if ready else BAD))

        add("Objectif", s["objectif"]["photos"], "modèle de l'objectif")
        add("Hauteur", s["hauteur"][1], "%.2f m" % meters if meters else "non renseignée")
        add("Recalage", s["decalees"], "position:shift")
        add("Repères", s["decalees"] if s["reperes"] else 0, "%d repère(s)" % len(s["reperes"]))
        add("Tangage et roulis", s["inclinaison"]["photos"], "camera:attitude")
        missing = len(s["trace"]) - s["decalees"]
        if s["reperes"] and missing:
            self.publish_warning.setText("%d photo(s) non recalée(s). Vous pouvez publier ainsi ou ajouter un jalon."
                                         % missing)
        if s["decalees"] and s.get("precision"):
            self.publish_warning.setText("<br>".join(t for t in (self.publish_warning.text(), s["precision"]) if t))

    def show_send_count(self):
        """Le bouton annonce les photos qui partiront, doublons deduits."""
        if not self.status:
            return
        found = self.host.send_count(self.folder)
        count, refused = found if found else (self.status["photos"], "")
        self.btn_publish.setText("Publier %d photos" % count if count else "Rien à publier")
        self.btn_publish.setEnabled(bool(count))
        self.publish_refused.setText("Écartées à l'envoi : %s." % refused if refused else "")

    # --------------------------------------------------------------- actions --
    def aim(self, u, v):
        tab = self.tabs.currentIndex()
        if not self.files:
            return
        if tab == TAB_HEIGHT and self.method in PROMPTS:
            names = PROMPTS[self.method][1]
            if len(self.view.points) >= len(names):
                self.view.points = []
            self.view.names = names
            self.view.points.append((u, v))
            self.view.update()
            if len(self.view.points) == len(names):
                self.measure()
        elif tab == TAB_SHIFT:
            self.aim_ground(u, v)

    def measure(self):
        points = ";".join("%.2f,%.2f" % p for p in self.view.points)
        self.run("measure_height", {"PHOTO": self.name(), "METHOD": self.method, "POINTS": points,
                                    "SIZE": self.size.value(), "LENS": self.host.lens_file()}, "Mesure de la hauteur")

    def save_tape(self):
        if self.files:
            self.run("camera_height", {"HEIGHT": self.tape.value()}, "Hauteur")

    def save_mount(self):
        if self.files and self.mount.text().strip() != self.status.get("montage", ""):
            try:
                calibration.set_mount(self.folder, self.mount.text())
            except (OSError, ValueError) as e:
                self.host.warn(str(e))
            self.status["montage"] = self.mount.text().strip()

    def remove_measure(self):
        row = self.measure_list.currentRow()
        if row >= 0:
            self.run("remove_calibration", {"KIND": 0, "NUMBER": row + 1}, "Retrait de la mesure")

    def remove_landmark(self, number):
        self.run("remove_calibration", {"KIND": 1, "NUMBER": number}, "Retrait du repère")

    def remove_current(self):
        """Retire le repere choisi."""
        if self.mark:
            self.remove_landmark(int(self.mark[1:]))

    def toggle_skip(self):
        stop = self._current()
        if not stop or stop["etat"] == "cale":
            return
        skipped = stop["etat"] == "passe"
        try:
            calibration.set_skipped(self.folder, stop["accepte"] if skipped else stop["photo"], not skipped)
        except (OSError, ValueError) as e:
            self.host.warn(str(e))
            return
        stop["etat"], stop["accepte"] = ("a_faire", None) if skipped else ("passe", stop["photo"])
        self._fill_shift(self.status)
        self._draw_map()
        self.host.refresh_send_summary()
        if not skipped:
            self.next_gap()

    # ------------------------------------------------------------------ carte --
    def _canvas(self):
        return self.host.iface.mapCanvas() if self.host.iface else None

    def _to_map(self, lon, lat):
        transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem(WGS84),
                                           QgsProject.instance().crs(), QgsProject.instance())
        return transform.transform(QgsPointXY(lon, lat))

    def add_ortho(self):
        if layers.show_basemap("ortho") is None:
            self.host.warn("Orthophoto indisponible.")
            return
        self.reference.clear()
        self._fill_shift(self.status)
        self.reference.setCurrentText(layers.BASEMAPS["ortho"][0])

    def go_to_stop(self, row, mark=None):
        """Jalon `row` : s'il a un repere, sa photo avec la visee, et sur la carte l'endroit pointe."""
        stops = self.status.get("jalons", [])
        if not 0 <= row < len(stops):
            return
        self.stop = row
        marks = stops[row]["reperes"]
        self.mark = mark if mark in marks else (marks[-1] if marks else None)
        self.bar.set_stops(stops, row)
        chosen = self._landmark(self.mark)
        photo = chosen["photo"] if chosen else stops[row]["photo"]
        names = [os.path.basename(f) for f in self.files]
        if photo in names:
            self.show_photo(names.index(photo))
        if chosen:
            self._centre_on_mark(chosen)
        else:
            self._centre_on(photo)
        self._mark_stop()
        self._fill_actions()

    def _centre_on_mark(self, mark):
        """Cadre le point pointe et celui ou la photo le placait, d'assez pres pour les distinguer."""
        canvas = self._canvas()
        if canvas is None:
            return
        a, b = (self._to_map(*mark[key]) for key in ("vrai", "calcule"))
        canvas.setCenter(QgsPointXY((a.x() + b.x()) / 2, (a.y() + b.y()) / 2))
        if canvas.scale() > 600 and canvas.mapUnitsPerPixel() > 0:
            canvas.zoomScale(300)
        canvas.refresh()

    # -- clic sur la carte ---------------------------------------------------
    def _browse(self):
        canvas = self._canvas()
        if canvas is None or not self.isVisible() and self.window().isVisible():
            return
        if self.browse is None:
            self.browse = BrowseTool(canvas, self._map_clicked)
        if canvas.mapTool() not in (self.browse, self.tool):
            canvas.setMapTool(self.browse)

    def _release_browse(self):
        canvas = self._canvas()
        if canvas is not None and self.browse is not None and canvas.mapTool() is self.browse:
            canvas.unsetMapTool(self.browse)

    def _map_clicked(self, point):
        """Va au repere (point pointe ou point calcule) ou au jalon le plus proche du clic."""
        canvas = self._canvas()
        reach = canvas.mapUnitsPerPixel() * CLICK_PIXELS
        stops = self.status.get("jalons", [])
        found = []
        for i, stop in enumerate(stops):
            for ident in stop["reperes"]:
                mark = self._landmark(ident)
                for key in ("vrai", "calcule"):
                    found.append((point.distance(self._to_map(*mark[key])), 0, i, ident))
            shot = next((p for p in self.status["trace"] if p["photo"] == stop["photo"]), None)
            if shot:
                found.append((point.distance(self._to_map(shot["lon"], shot["lat"])), 1, i, None))
        near = [x for x in found if x[0] <= reach]
        if near:
            _, _, row, ident = min(near, key=lambda x: (x[1], x[0]))  # un repere passe devant un jalon
            self.go_to_stop(row, ident)

    def _gap(self):
        """Prochain jalon a faire, a partir du jalon courant s'il n'est pas deja affiche."""
        stops = self.status.get("jalons", [])
        for k in range(len(stops)):
            i = (self.stop + k) % len(stops)
            if stops[i]["etat"] == "a_faire" and not (k == 0 and stops[i]["photo"] == self.name()):
                return i
        return -1

    def next_gap(self):
        i = self._gap()
        if i >= 0:
            self.go_to_stop(i)

    def _fill_gap(self):
        stops, i = self.status.get("jalons", []), self._gap()
        self.btn_gap.setEnabled(i >= 0)
        if i >= 0:
            self.btn_gap.setText("Prochain à faire : %d" % (i + 1))
        else:
            self.btn_gap.setText("Rien à faire" if stops else "Prochain à faire")

    def _mark_stop(self):
        """Entoure sur la carte le jalon choisi, dans l'onglet Recalage seulement."""
        canvas = self._canvas()
        if canvas is None:
            return
        stop, chosen = self._current(), self._landmark(self.mark)
        if chosen:
            point = {"lon": chosen["vrai"][0], "lat": chosen["vrai"][1]}
        else:
            point = stop and next((p for p in self.status.get("trace", []) if p["photo"] == stop["photo"]), None)
        if not point or self.tabs.currentIndex() != TAB_SHIFT:
            self._unmark_stop()
            return
        if self.ring is None:
            self.ring = QgsVertexMarker(canvas)
            self.ring.setIconType(QgsVertexMarker.IconType.ICON_CIRCLE)
            self.ring.setColor(QColor(SEEN))
            self.ring.setIconSize(34)
            self.ring.setPenWidth(4)
        self.ring.setCenter(self._to_map(point["lon"], point["lat"]))

    def _unmark_stop(self):
        if self.ring is not None and self._canvas() is not None:
            self._canvas().scene().removeItem(self.ring)
        self.ring = None

    def hideEvent(self, event):
        self._unmark_stop()
        self._release_browse()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.tabs.currentIndex() == TAB_SHIFT:
            self._mark_stop()
            self._browse()

    def _centre_on(self, photo):
        point = next((p for p in self.status.get("trace", []) if p["photo"] == photo), None)
        canvas = self._canvas()
        if canvas is not None and point:
            centre = self._to_map(point["lon"], point["lat"])
            units = canvas.mapUnitsPerPixel()
            canvas.setCenter(centre)
            if canvas.scale() > 1000 and units > 0:
                canvas.zoomScale(500)
            canvas.refresh()

    def aim_ground(self, u, v):
        """Un point du sol dans la photo : on montre ou il tombe, puis on attend le clic sur la carte.

        Une visee precedente de la meme marque, faite depuis une autre photo, est croisee avec celle-ci.
        """
        self._stop_picking()
        self.aimed = None
        self._allow_pick(False)
        previous, current = self.first, (self.name(), round(u, 2), round(v, 2))
        self.first = current
        params = {"FOLDER": self.folder, "PHOTO": current[0], "U": u, "V": v, "LENS": self.host.lens_file(),
                  "FIRST": "%s,%s,%s" % previous if previous and previous[0] != current[0] else ""}
        self.view.names, self.view.points = ("A",), [(u, v)]
        self.view.update()
        self._prompt("Recherche du sol visé\u2026")

        def done(res, ctx):
            if self.first != current or self.name() != current[0]:
                return  # on a vise ailleurs entre-temps
            found = json.loads(res["RESULT"])
            self.aimed = params
            self._allow_pick(True)
            self._show_computed(*found["vise"])
            self.pick_true()

        def failed(message):
            self.view.points = []
            self.view.update()
            text = message.strip().splitlines()
            self._prompt(text[-1] if text else "")

        self.host.run_alg("locate_point", params, "Visée", done, load=False, on_error=failed, key="visee")

    def _show_computed(self, lon, lat):
        """Croix jaune la ou la photo place le point, carte cadree a 12 m autour (cadrage rendu ensuite)."""
        canvas = self._canvas()
        if canvas is None:
            return
        self.marker = QgsVertexMarker(canvas)
        self.marker.setIconType(QgsVertexMarker.IconType.ICON_CROSS)
        self.marker.setColor(QColor(AIMING))
        self.marker.setIconSize(18)
        self.marker.setPenWidth(3)
        self.marker.setCenter(self._to_map(lon, lat))
        north = ZOOM_HALF_M / 111320.0
        east = north / math.cos(math.radians(lat))
        self.before = canvas.extent()
        canvas.setExtent(QgsRectangle(self._to_map(lon - east, lat - north), self._to_map(lon + east, lat + north)))
        canvas.refresh()

    def _snap(self, point):
        """Le sommet le plus proche de la reference vecteur choisie, a 12 pixels pres."""
        chosen = QgsProject.instance().mapLayersByName(self.reference.currentText())
        canvas = self._canvas()
        if canvas is None or not chosen or not _reference_vector(chosen[0]):
            return point
        source = chosen[0].source().split("|")[0]  # un PCRS vecteur arrive en plusieurs couches d'un fichier
        reach = canvas.mapUnitsPerPixel() * SNAP_PIXELS
        around = QgsRectangle(point.x() - reach, point.y() - reach, point.x() + reach, point.y() + reach)
        best, nearest = point, reach
        for layer in QgsProject.instance().mapLayers().values():
            if not _reference_vector(layer) or layer.source().split("|")[0] != source:
                continue
            to_map = QgsCoordinateTransform(layer.crs(), QgsProject.instance().crs(), QgsProject.instance())
            rect = to_map.transformBoundingBox(around, Qgis.TransformDirection.Reverse)
            for feature in layer.getFeatures(QgsFeatureRequest().setFilterRect(rect)):
                for vertex in feature.geometry().vertices():
                    where = to_map.transform(QgsPointXY(vertex.x(), vertex.y()))
                    if where.distance(point) <= nearest:
                        best, nearest = where, where.distance(point)
        return best

    def pick_true(self):
        canvas = self._canvas()
        if canvas is None or self.aimed is None:
            return
        if self.tool is None:
            self.tool = QgsMapToolEmitPoint(canvas)
            self.tool.canvasClicked.connect(self._picked)
        if canvas.mapTool() is not self.tool:
            self.previous_tool = canvas.mapTool()
        canvas.setMapTool(self.tool)
        self._prompt("La croix jaune montre où la photo place le point A : cliquez sur la carte sa vraie position")

    def _picked(self, point, button):
        if button != Qt.MouseButton.LeftButton or self.aimed is None:
            return
        params = self.aimed
        point = self._snap(point)
        transform = QgsCoordinateTransform(QgsProject.instance().crs(),
                                           QgsCoordinateReferenceSystem(WGS84), QgsProject.instance())
        true = transform.transform(point)
        self._stop_picking()
        self.aimed = self.first = None
        self._allow_pick(False)
        self.view.points = []
        self.view.update()
        self._prompt()
        self.run("add_landmark", dict(params, TRUE="%.8f,%.8f [EPSG:4326]" % (true.x(), true.y()),
                                      REFERENCE=self.reference.currentText()), "Repère")

    def _stop_picking(self):
        canvas = self._canvas()
        if canvas is None:
            return
        if self.tool is not None and canvas.mapTool() is self.tool:
            canvas.unsetMapTool(self.tool)
            if self.previous_tool is not None:
                canvas.setMapTool(self.previous_tool)
        if self.marker is not None:
            canvas.scene().removeItem(self.marker)
            self.marker = None
        if self.before is not None:
            canvas.setExtent(self.before)
            canvas.refresh()
            self.before = None

    def _memory_layer(self, name, geometry, field):
        found = QgsProject.instance().mapLayersByName(name)
        if found and geometry == "Point" and found[0].fields().indexOf("etat") < 0:
            QgsProject.instance().removeMapLayer(found[0].id())
            found = []
        if found:
            layer = found[0]
            layer.dataProvider().truncate()
            return layer
        layer = QgsVectorLayer("%s?crs=%s&field=%s" % (geometry, WGS84, field), name, "memory")
        if geometry == "LineString":
            categories = []
            for state, colour, text in STATES:
                symbol = QgsLineSymbol.createSimple({"color": colour, "width": "1.6"})
                categories.append(QgsRendererCategory(state, symbol, text))
            layer.setRenderer(QgsCategorizedSymbolRenderer("etat", categories))
        else:
            layer.setRenderer(QgsCategorizedSymbolRenderer("etat", [QgsRendererCategory(
                state, QgsMarkerSymbol.createSimple(
                    {"name": "circle", "color": colour, "outline_color": "#ffffff", "size": "5"}), STOP_LABELS[state])
                for state, colour in STOP_COLOURS.items()]))
            settings = QgsPalLayerSettings()
            settings.fieldName = "numero"
            settings.placement = Qgis.LabelPlacement.OverPoint
            text = settings.format()
            text.setColor(QColor("#ffffff"))
            text.setSize(9)
            settings.setFormat(text)
            layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
            layer.setLabelsEnabled(True)
        QgsProject.instance().addMapLayer(layer)
        return layer

    def _draw_marks(self):
        """Pour chaque repere : le point pointe, celui ou la photo le placait, et l'ecart entre les deux."""
        project = QgsProject.instance()
        found = [r for r in self.status.get("reperes", []) if "vrai" in r and "calcule" in r]
        gaps = next(iter(project.mapLayersByName(GAPS_NAME)), None)
        marks = next(iter(project.mapLayersByName(MARKS_NAME)), None)
        if gaps is None:
            gaps = QgsVectorLayer("LineString?crs=%s" % WGS84, GAPS_NAME, "memory")
            gaps.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple(
                {"color": SEEN, "width": "0.8", "line_style": "dash"})))
            project.addMapLayer(gaps)
        if marks is None:
            marks = QgsVectorLayer("Point?crs=%s&field=id:string&field=sorte:string" % WGS84, MARKS_NAME, "memory")
            marks.setRenderer(QgsCategorizedSymbolRenderer("sorte", [
                QgsRendererCategory("vrai", QgsMarkerSymbol.createSimple(
                    {"name": "cross_fill", "color": SEEN, "outline_color": "#ffffff", "size": "4.5"}), "pointé"),
                QgsRendererCategory("calcule", QgsMarkerSymbol.createSimple(
                    {"name": "circle", "color": "#ffffff", "outline_color": SEEN, "size": "2.6"}), "d'après la photo")]))
            project.addMapLayer(marks)
        gaps.dataProvider().truncate()
        marks.dataProvider().truncate()
        lines, points = [], []
        for r in found:
            line = QgsFeature(gaps.fields())
            line.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(*r["calcule"]), QgsPointXY(*r["vrai"])]))
            lines.append(line)
            for sorte in ("calcule", "vrai"):
                feature = QgsFeature(marks.fields())
                feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*r[sorte])))
                feature["id"], feature["sorte"] = r["id"], sorte
                points.append(feature)
        gaps.dataProvider().addFeatures(lines)
        marks.dataProvider().addFeatures(points)
        for layer in (gaps, marks):
            layer.updateExtents()
            layer.triggerRepaint()

    def _draw_map(self, zoom=False):
        track = self.status.get("trace", [])
        if self._canvas() is None or len(track) < 2:
            return
        lines = self._memory_layer(TRACK_NAME, "LineString", "etat:string")
        features = []
        for a, b in zip(track, track[1:]):
            feature = QgsFeature(lines.fields())
            feature.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(a["lon"], a["lat"]),
                                                            QgsPointXY(b["lon"], b["lat"])]))
            feature["etat"] = b["etat"]
            features.append(feature)
        lines.dataProvider().addFeatures(features)
        stops = self._memory_layer(STOPS_NAME, "Point", "numero:integer&field=etat:string")
        at = {p["photo"]: p for p in track}
        features = []
        for i, stop in enumerate(self.status.get("jalons", [])):
            feature = QgsFeature(stops.fields())
            feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(at[stop["photo"]]["lon"], at[stop["photo"]]["lat"])))
            feature["numero"] = i + 1
            feature["etat"] = stop["etat"]
            features.append(feature)
        stops.dataProvider().addFeatures(features)
        self._draw_marks()
        for layer in (lines, stops):
            layer.updateExtents()
            layer.triggerRepaint()
        if zoom and self.tabs.currentIndex() == TAB_PUBLISH:
            extent = QgsRectangle(lines.extent())
            extent.grow(max(extent.width(), extent.height()) * 0.1 + 0.0002)
            low, high = self._to_map(extent.xMinimum(), extent.yMinimum()), self._to_map(extent.xMaximum(),
                                                                                         extent.yMaximum())
            self._canvas().setExtent(QgsRectangle(low, high))
            self._canvas().refresh()

    def shutdown(self):
        self._stop_picking()
        self._unmark_stop()
        self._release_browse()
        if self._canvas() is not None:
            try:
                self._canvas().selectionChanged.disconnect(self._map_selection)
            except (TypeError, RuntimeError):
                pass
