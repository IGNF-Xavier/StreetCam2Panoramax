"""Volet « Calage » : la photo a gauche, quatre etapes a droite (camera, hauteur, recalage, publier).

La carte de QGIS sert de vue de dessus. Les calculs passent par les traitements Processing du plugin.
"""
from __future__ import annotations

import json
import os

from qgis.core import (Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem,
                       QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsLineSymbol, QgsMarkerSymbol,
                       QgsPalLayerSettings, QgsPointXY, QgsProject, QgsRectangle, QgsRendererCategory,
                       QgsSingleSymbolRenderer, QgsVectorLayer, QgsVectorLayerSimpleLabeling)
from qgis.gui import QgsMapToolEmitPoint, QgsVertexMarker
from qgis.PyQt.QtCore import QPoint, QRect, Qt
from qgis.PyQt.QtGui import QColor, QImageReader, QPainter, QPen
from qgis.PyQt.QtWidgets import (QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                                 QListWidgetItem, QPushButton, QScrollArea, QSplitter, QTabWidget, QVBoxLayout,
                                 QWidget, QFrame)

from . import layers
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
TRACK_NAME, STOPS_NAME = "Calage : parcours", "Calage : jalons"


def _label(text="", muted=False, colour=""):
    label = QLabel(text)
    label.setWordWrap(True)
    if muted:
        label.setStyleSheet("color: palette(placeholder-text);")
    if colour:
        label.setStyleSheet("color: %s;" % colour)
    return label


def _title(text):
    label = QLabel(text)
    label.setStyleSheet("font-weight: bold;")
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


class AimView(PhotoView):
    """La photo ou l'on vise des points : un clic pose un point, une loupe suit la souris."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(320, 180)
        self.setMouseTracking(True)
        self.points, self.names, self._hover = [], (), None
        self.on_point = None

    def show_file(self, path):
        reader = QImageReader(path)
        if hasattr(reader, "setAllocationLimit"):
            reader.setAllocationLimit(1024)
        self.image = reader.read()
        self.points = []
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
        self._build()

    # ------------------------------------------------------------ interface --
    def _page(self, buttons):
        """Onglet : contenu qui defile, boutons de navigation toujours visibles en bas."""
        page = QWidget()
        outer = QVBoxLayout(page)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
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
        row.addWidget(_button("\u25c0 Photo", lambda: self.show_photo(self.index - 1)))
        self.photo_name = _label(muted=True)
        self.photo_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.photo_name, 1)
        row.addWidget(_button("Photo \u25b6", lambda: self.show_photo(self.index + 1)))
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
                                _button("Hauteur", lambda: self.tabs.setCurrentIndex(TAB_HEIGHT))])
        lay.addWidget(_title("Lu automatiquement"))
        self.camera_rows = QVBoxLayout()
        lay.addLayout(self.camera_rows)
        lay.addStretch(1)
        self.tabs.addTab(page, "1 Caméra")

    def _height_tab(self):
        page, lay = self._page([_button("Caméra", lambda: self.tabs.setCurrentIndex(TAB_CAMERA)),
                                _button("Garder et recaler", lambda: self.tabs.setCurrentIndex(TAB_SHIFT))])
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
        page, lay = self._page([_button("Hauteur", lambda: self.tabs.setCurrentIndex(TAB_HEIGHT)),
                                _button("Vérifier et publier", lambda: self.tabs.setCurrentIndex(TAB_PUBLISH))])
        lay.addWidget(_label("Vue de dessus (référence)", muted=True))
        row = QHBoxLayout()
        self.reference = QComboBox()
        self.reference.setEditable(True)
        row.addWidget(self.reference, 1)
        row.addWidget(_button("Orthophoto IGN", self.add_ortho, "Ajoute l'orthophoto de l'IGN à la carte"))
        lay.addLayout(row)
        lay.addWidget(_title("Jalons, un tous les 150 à 200 m"))
        self.stop_list = QListWidget()
        self.stop_list.setMinimumHeight(90)
        self.stop_list.currentRowChanged.connect(self.go_to_stop)
        lay.addWidget(self.stop_list, 1)
        self.coverage = _label(muted=True)
        lay.addWidget(self.coverage)
        row = QHBoxLayout()
        self.btn_pick = _button("Pointer sur la carte", self.pick_true,
                                "Puis cliquez, sur la carte, le même élément que dans la photo")
        self.btn_pick.setEnabled(False)
        row.addWidget(self.btn_pick)
        row.addWidget(_button("Jalon suivant", lambda: self.stop_list.setCurrentRow(self.stop + 1)))
        lay.addLayout(row)
        lay.addWidget(_title("Repères"))
        self.mark_list = QListWidget()
        self.mark_list.setMaximumHeight(90)
        lay.addWidget(self.mark_list)
        lay.addWidget(_button("Retirer le repère choisi", self.remove_landmark))
        self.tabs.addTab(page, "3 Recalage")

    def _publish_tab(self):
        self.btn_publish = _button("Publier", lambda: self.host.publish_from_calibration())
        page, lay = self._page([_button("Recalage", lambda: self.tabs.setCurrentIndex(TAB_SHIFT)), self.btn_publish])
        lay.addWidget(_title("Ce qui partira avec les photos"))
        self.publish_rows = QVBoxLayout()
        lay.addLayout(self.publish_rows)
        legend = "<br>".join("<span style='color:%s'>\u2501\u2501</span> %s" % (colour, text)
                             for _, colour, text in STATES)
        lay.addWidget(_label(legend))
        self.publish_warning = _label(colour="#9a4d00")
        lay.addWidget(self.publish_warning)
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
            self.index, self.stop = 0, 0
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
        if not self.files:
            self.view.show_file("")
            self.photo_name.setText("Aucune photo")
            return
        self.index = max(0, min(index, len(self.files) - 1))
        self.view.show_file(self.files[self.index])
        self.photo_name.setText("%s (%d / %d)" % (os.path.basename(self.files[self.index]), self.index + 1,
                                                  len(self.files)))
        self.btn_pick.setEnabled(False)

    def name(self):
        return os.path.basename(self.files[self.index]) if self.files else ""

    def _tab_changed(self):
        self._stop_picking()
        self.view.points, self.aimed = [], None
        self.btn_pick.setEnabled(False)
        self._prompt()
        self.view.update()
        tab = self.tabs.currentIndex()
        if tab in (TAB_SHIFT, TAB_PUBLISH):
            self._draw_map(zoom=True)
        if tab == TAB_SHIFT and self.status.get("jalons"):
            self.stop_list.setCurrentRow(min(self.stop, self.stop_list.count() - 1))
            self.go_to_stop(self.stop_list.currentRow())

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

    def _fill_shift(self, s):
        names = [l.name() for l in QgsProject.instance().mapLayers().values() if l.type() == Qgis.LayerType.Raster]
        current = self.reference.currentText()
        self.reference.clear()
        self.reference.addItems(names)
        if current:
            self.reference.setCurrentText(current)
        self.stop_list.blockSignals(True)
        self.stop_list.clear()
        stops = s.get("jalons", [])
        for i, stop in enumerate(stops):
            if stop["reperes"]:
                text = "%d repère(s), décalage %.1f m : fait" % (len(stop["reperes"]), stop["decalage"])
                colour = GOOD
            else:
                text, colour = "manquant", BAD
            item = QListWidgetItem("Jalon %d, %d m : %s" % (i + 1, round(stop["m"]), text))
            item.setForeground(QColor(colour))
            self.stop_list.addItem(item)
        self.stop = max(0, min(self.stop, len(stops) - 1))
        if stops:
            self.stop_list.setCurrentRow(self.stop)
        self.stop_list.blockSignals(False)
        meters = s.get("metres")
        if meters:
            self.coverage.setText("Parcours de %d m : %d m encadrés, %d m prolongés, %d m non recalés." % (
                sum(meters.values()), meters[calibration.ENCADRE], meters[calibration.PROLONGE],
                meters[calibration.NON_RECALE]))
        else:
            self.coverage.setText("")
        if s and not s["hauteur"][0]:
            self.coverage.setText("Renseignez d'abord la hauteur de la caméra (onglet 2).")
        self.mark_list.clear()
        for mark in s.get("reperes", []):
            item = QListWidgetItem("%s, photo %s : %.2f m est, %.2f m nord" % (
                mark["id"], os.path.splitext(mark["photo"])[0], mark["e"], mark["n"]))
            item.setData(Qt.ItemDataRole.UserRole, int(mark["id"][1:]))
            self.mark_list.addItem(item)

    def _fill_publish(self, s):
        _clear(self.publish_rows)
        self.btn_publish.setEnabled(bool(s))
        self.publish_warning.setText("")
        if not s:
            return
        total, meters = s["photos"], s["hauteur"][0]
        self.btn_publish.setText("Publier %d photos" % total)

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

    def remove_landmark(self):
        item = self.mark_list.currentItem()
        if item is not None:
            self.run("remove_calibration", {"KIND": 1, "NUMBER": item.data(Qt.ItemDataRole.UserRole)},
                     "Retrait du repère")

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

    def go_to_stop(self, row):
        stops = self.status.get("jalons", [])
        if not 0 <= row < len(stops):
            return
        self.stop = row
        names = [os.path.basename(f) for f in self.files]
        if stops[row]["photo"] in names:
            self.show_photo(names.index(stops[row]["photo"]))
        point = next((p for p in self.status["trace"] if p["photo"] == stops[row]["photo"]), None)
        canvas = self._canvas()
        if canvas is not None and point:
            centre = self._to_map(point["lon"], point["lat"])
            units = canvas.mapUnitsPerPixel()
            canvas.setCenter(centre)
            if canvas.scale() > 1000 and units > 0:
                canvas.zoomScale(500)
            canvas.refresh()

    def aim_ground(self, u, v):
        """Un point du sol dans la photo : on montre ou la photo le place, puis on attend le clic sur la carte."""
        self._stop_picking()
        try:
            computed, _ = calibration.ground_position(self.files[self.index], u, v, self.host.lens_file() or None)
        except (OSError, ValueError) as e:
            self.view.points, self.aimed = [], None
            self.btn_pick.setEnabled(False)
            self._prompt(str(e))
            self.view.update()
            return
        self.view.names, self.view.points = ("A",), [(u, v)]
        self.view.update()
        self.aimed = (self.name(), u, v)
        self.btn_pick.setEnabled(True)
        canvas = self._canvas()
        if canvas is not None:
            self.marker = QgsVertexMarker(canvas)
            self.marker.setIconType(QgsVertexMarker.IconType.ICON_CROSS)
            self.marker.setColor(QColor("#ffd400"))
            self.marker.setIconSize(18)
            self.marker.setPenWidth(3)
            self.marker.setCenter(self._to_map(*computed))
        self.pick_true()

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
        name, u, v = self.aimed
        transform = QgsCoordinateTransform(QgsProject.instance().crs(),
                                           QgsCoordinateReferenceSystem(WGS84), QgsProject.instance())
        true = transform.transform(point)
        self._stop_picking()
        self.aimed = None
        self.btn_pick.setEnabled(False)
        self.view.points = []
        self.view.update()
        self._prompt()
        self.run("add_landmark", {"PHOTO": name, "U": u, "V": v, "TRUE": "%.8f,%.8f [EPSG:4326]" % (true.x(), true.y()),
                                  "REFERENCE": self.reference.currentText(), "LENS": self.host.lens_file()},
                 "Repère")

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

    def _memory_layer(self, name, geometry, field):
        found = QgsProject.instance().mapLayersByName(name)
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
            layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(
                {"name": "circle", "color": "#1f5f99", "outline_color": "#ffffff", "size": "5"})))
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
        stops = self._memory_layer(STOPS_NAME, "Point", "numero:integer")
        at = {p["photo"]: p for p in track}
        features = []
        for i, stop in enumerate(self.status.get("jalons", [])):
            feature = QgsFeature(stops.fields())
            feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(at[stop["photo"]]["lon"], at[stop["photo"]]["lat"])))
            feature["numero"] = i + 1
            features.append(feature)
        stops.dataProvider().addFeatures(features)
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
