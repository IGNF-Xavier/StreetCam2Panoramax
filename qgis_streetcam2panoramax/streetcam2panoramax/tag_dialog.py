"""Parcourir les photos d'un dossier et decrire les objets vus : formulaire par type d'objet, ou tag libre.

Enumerations ecrites en entier (Qt.AlignmentFlag.AlignCenter) : valables avec Qt5 (QGIS 3) comme Qt6 (QGIS 4).
"""
from __future__ import annotations

import os

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QPoint, QRect, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QImage, QImageReader, QKeySequence, QPainter, QPen
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                                 QListWidget, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget)

try:  # Qt6 : QShortcut est dans QtGui
    from qgis.PyQt.QtGui import QShortcut
except ImportError:
    from qgis.PyQt.QtWidgets import QShortcut

from .core import catalog, service, tags
from .lists_dialog import ListsDialog

def _pos(event) -> QPoint:
    return event.position().toPoint() if hasattr(event, "position") else event.pos()


class PhotoView(QWidget):
    """Photo ajustee a la fenetre ; les coordonnees des cadres sont en pixels de l'image d'origine."""

    drawn = pyqtSignal(list)  # [minx, miny, maxx, maxy]

    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.boxes = []  # [(shape, texte)]
        self._start = self._end = None
        self.setMinimumSize(640, 360)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_photo(self, path, boxes):
        reader = QImageReader(path)
        if hasattr(reader, "setAllocationLimit"):
            reader.setAllocationLimit(1024)  # Mo : une 360 de 10 560 pixels en demande plus de 400
        self.image = reader.read()
        self.boxes = boxes
        self._start = self._end = None
        self.update()

    def target(self) -> QRect:
        if self.image.isNull():
            return QRect()
        size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRect(QPoint((self.width() - size.width()) // 2, (self.height() - size.height()) // 2), QSize(size))

    def to_image(self, point):
        r = self.target()
        x = (point.x() - r.x()) * self.image.width() / max(1, r.width())
        y = (point.y() - r.y()) * self.image.height() / max(1, r.height())
        return (min(max(x, 0), self.image.width()), min(max(y, 0), self.image.height()))

    def to_widget(self, x, y):
        r = self.target()
        return QPoint(int(r.x() + x * r.width() / max(1, self.image.width())),
                      int(r.y() + y * r.height() / max(1, self.image.height())))

    def paintEvent(self, event):
        p = QPainter(self)
        if self.image.isNull():
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Aucune photo")
            return
        p.drawImage(self.target(), self.image)
        p.setPen(QPen(QColor("#ffd600"), 2))
        for shape, text in self.boxes:
            if len(shape) != 4:  # polygone venu d'ailleurs : non dessine
                continue
            a, b = self.to_widget(shape[0], shape[1]), self.to_widget(shape[2], shape[3])
            p.drawRect(QRect(a, b))
            p.drawText(a + QPoint(3, -4), text)
        if self._start is not None and self._end is not None:
            p.setPen(QPen(QColor("#00e5ff"), 2, Qt.PenStyle.DashLine))
            p.drawRect(QRect(self._start, self._end).normalized())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.target().contains(_pos(event)):
            self._start = self._end = _pos(event)

    def mouseMoveEvent(self, event):
        if self._start is not None:
            self._end = _pos(event)
            self.update()

    def mouseReleaseEvent(self, event):
        if self._start is None:
            return
        rect = QRect(self._start, _pos(event)).normalized()
        self._start = self._end = None
        self.update()
        if rect.width() >= 6 and rect.height() >= 6:  # un simple clic ne cree pas de cadre
            x0, y0 = self.to_image(rect.topLeft())
            x1, y1 = self.to_image(rect.bottomRight())
            self.drawn.emit([int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))])


def map_selection(folder):
    """Noms des photos du dossier dont le point est selectionne sur la carte."""
    present = {os.path.basename(p) for p in service.jpeg_files(folder)}
    names = set()
    for layer in QgsProject.instance().mapLayers().values():
        if isinstance(layer, QgsVectorLayer) and layer.fields().indexOf("file") >= 0:
            names.update(str(f["file"]) for f in layer.selectedFeatures())
    return sorted(names & present)


def _button(text, slot):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.clicked.connect(slot)
    return b


class ObjectForm(QGroupBox):
    """Famille, objet, champs de l'objet et tags libres. `hide_detected` : sans les objets que le serveur detecte."""

    def __init__(self, hide_detected=False):
        super().__init__("Objet a decrire")
        self.hide_detected = hide_detected
        self.inputs = {}  # cle du champ -> liste deroulante
        lay = QVBoxLayout(self)
        choice = QFormLayout()
        self.category = QComboBox()
        self.object = QComboBox()
        choice.addRow("Famille", self.category)
        choice.addRow("Objet", self.object)
        lay.addLayout(choice)
        box = QWidget()
        self.fields_form = QFormLayout(box)
        self.fields_form.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(box)
        lay.addWidget(QLabel("Autres tags :"))
        self.tag = QLineEdit()
        self.tag.setPlaceholderText("cle=valeur ; cle=valeur (facultatif)")
        lay.addWidget(self.tag)
        self.preview = QLabel("")
        self.preview.setWordWrap(True)
        self.preview.setStyleSheet("color: gray")
        lay.addWidget(self.preview)
        lay.addWidget(_button("Modifier les listes...", self.edit_lists))
        self.category.currentTextChanged.connect(self._fill_objects)
        self.object.currentTextChanged.connect(self._fill_fields)
        self.tag.textChanged.connect(self._preview)
        self.reload_lists()

    def reload_lists(self):
        current = self.category.currentText()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem("(tag libre seulement)")
        self.category.addItems(list(catalog.CATALOG))
        self.category.setCurrentIndex(max(0, self.category.findText(current)))
        self.category.blockSignals(False)
        self._fill_objects()

    def edit_lists(self):
        if ListsDialog(self).exec():
            self.reload_lists()

    def _fill_objects(self, *_):
        self.object.clear()
        category = self.category.currentText()
        names = catalog.CATALOG.get(category, {})
        self.object.addItems([n for n in names
                              if not (self.hide_detected and catalog.server_detected(category, n))])
        self.object.setEnabled(self.object.count() > 0)
        self._fill_fields()

    def _fill_fields(self, *_):
        while self.fields_form.rowCount():
            self.fields_form.removeRow(0)
        self.inputs = {}
        category, name = self.category.currentText(), self.object.currentText()
        if name in catalog.CATALOG.get(category, {}):
            for label, key, choices in catalog.fields(category, name):
                box = QComboBox()
                box.setEditable(True)  # valeur hors liste possible
                box.addItem("", "")
                for text, value in choices or []:
                    box.addItem(text, value)
                box.editTextChanged.connect(self._preview)  # choix ou saisie
                self.fields_form.addRow(label, box)
                self.inputs[key] = box
        self._preview()

    def current_tags(self):
        """Tags de l'objet choisi et saisie libre. Leve ValueError si la saisie libre est invalide."""
        found = []
        category, name = self.category.currentText(), self.object.currentText()
        if name in catalog.CATALOG.get(category, {}):
            values = {}
            for key, box in self.inputs.items():
                i = box.findText(box.currentText())  # libelle de la liste -> valeur OSM ; sinon texte saisi
                values[key] = box.itemData(i) if i >= 0 else box.currentText()
            found = catalog.object_tags(category, name, values)
        return found + [t for t in tags.parse_tags(self.tag.text()) if t not in found]

    def _preview(self, *_):
        try:
            self.preview.setText(tags.format_tags(self.current_tags(), "\n"))
        except ValueError as e:
            self.preview.setText(str(e))


class PhotoBrowser(QDialog):
    """Base commune : photo et navigation a gauche, panneau de saisie a droite, ligne d'etat en bas."""

    def __init__(self, files, title, help_text, parent=None):
        super().__init__(parent)
        self.files = files
        self.setWindowTitle(title)
        self.resize(1200, 760)
        lay = QVBoxLayout(self)
        help_label = QLabel(help_text)
        help_label.setWordWrap(True)
        lay.addWidget(help_label)
        middle = QHBoxLayout()
        lay.addLayout(middle, 1)
        left = QVBoxLayout()
        middle.addLayout(left, 1)
        self.view = PhotoView()
        left.addWidget(self.view, 1)
        nav = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, max(0, len(self.files) - 1))
        self.slider.valueChanged.connect(self.show_photo)
        self.btn_prev = _button("\u25C0 Precedente", lambda: self.slider.setValue(self.slider.value() - 1))
        self.btn_next = _button("Suivante \u25B6", lambda: self.slider.setValue(self.slider.value() + 1))
        QShortcut(QKeySequence(Qt.Key.Key_PageUp), self, self.btn_prev.click)
        QShortcut(QKeySequence(Qt.Key.Key_PageDown), self, self.btn_next.click)
        self.name = QLabel("")
        for w, stretch in ((self.btn_prev, 0), (self.slider, 1), (self.btn_next, 0), (self.name, 0)):
            nav.addWidget(w, stretch)
        left.addLayout(nav)
        panel = QWidget()
        panel.setFixedWidth(360)
        self.side = QVBoxLayout(panel)
        self.side.setContentsMargins(0, 0, 0, 0)
        middle.addWidget(panel)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

    def current_name(self):
        return os.path.basename(self.files[self.slider.value()]) if self.files else None

    def show_name(self):
        self.name.setText("%s  (%d / %d)" % (self.current_name(), self.slider.value() + 1, len(self.files)))

    def form_tags(self):
        try:
            found = self.form.current_tags()
        except ValueError as e:
            self.status.setText(str(e))
            return None
        if not found:
            self.status.setText("Choisissez d'abord un objet, ou saisissez un tag (cle=valeur).")
            return None
        return found


class PhotoTagger(PhotoBrowser):
    """Saisie avant envoi : les cadres sont gardes a cote des images et partent avec elles."""

    def __init__(self, folder, parent=None):
        self.folder = folder
        super().__init__(
            service.jpeg_files(folder), "Objets des photos - %s" % os.path.basename(os.path.normpath(folder)),
            "1. Choisissez l'objet et renseignez ce que vous voyez. 2. Tracez un cadre autour de lui sur la photo (ou "
            "ajoutez-le a toute la photo). Tout part avec les photos a l'envoi. Les panneaux ne sont pas proposes : le "
            "serveur les detecte, relisez-les apres l'envoi (« Mes envois »).", parent)
        self.form = ObjectForm(hide_detected=True)
        self.side.addWidget(self.form)
        self.side.addWidget(_button("Ajouter a toute la photo", self.add_to_photo))
        self.side.addWidget(_button("Ajouter aux points selectionnes sur la carte", self.add_to_selection))
        self.side.addWidget(QLabel("Deja saisi sur cette photo :"))
        self.items = QListWidget()
        self.items.setWordWrap(True)
        self.side.addWidget(self.items, 1)
        remove = QHBoxLayout()
        remove.addWidget(_button("Retirer la ligne", self.remove_selected))
        remove.addWidget(_button("Tout retirer", self.clear_photo))
        self.side.addLayout(remove)
        self._keys = []  # pour chaque ligne de la liste : None (photo) ou rang du cadre
        self.view.drawn.connect(self.add_box)
        self.show_photo(0)

    def show_photo(self, index):
        if not self.files:
            return
        name = os.path.basename(self.files[index])
        entry = tags.load(self.folder).get(name, {})
        annotations = entry.get("annotations") or []
        self.view.set_photo(self.files[index], [(a["shape"], str(i + 1)) for i, a in enumerate(annotations)])
        self.show_name()
        self.items.clear()
        self._keys = []
        if entry.get("semantics"):
            self.items.addItem("Photo : " + tags.format_tags(entry["semantics"]))
            self._keys.append(None)
        for i, a in enumerate(annotations):
            self.items.addItem("Cadre %d : %s" % (i + 1, tags.format_tags(a["semantics"])))
            self._keys.append(i)

    def _done(self, message):
        self.status.setText(message)
        self.show_photo(self.slider.value())

    def add_to_photo(self):
        found = self.form_tags()
        if found and self.files:
            tags.add_tags(self.folder, [self.current_name()], found)
            self._done("Ajoute a la photo.")

    def add_box(self, shape):
        found = self.form_tags()
        if found and self.files:
            tags.add_annotation(self.folder, self.current_name(), shape, found)
            self._done("Cadre ajoute.")

    def add_to_selection(self):
        found = self.form_tags()
        if not found:
            return
        names = map_selection(self.folder)
        if not names:
            self.status.setText("Aucune photo de ce dossier n'est selectionnee : affichez les points (« Voir sur la "
                                "carte »), puis selectionnez-les avec l'outil de selection de QGIS.")
            return
        tags.add_tags(self.folder, names, found)
        self._done("Ajoute a %d photo(s) selectionnee(s)." % len(names))

    def remove_selected(self):
        row = self.items.currentRow()
        if row < 0 or not self.files:
            self.status.setText("Selectionnez d'abord une ligne.")
            return
        tags.remove_item(self.folder, self.current_name(), self._keys[row])
        self._done("Ligne retiree.")

    def clear_photo(self):
        if self.files:
            tags.clear(self.folder, [self.current_name()])
            self._done("Tags et cadres de la photo retires.")
