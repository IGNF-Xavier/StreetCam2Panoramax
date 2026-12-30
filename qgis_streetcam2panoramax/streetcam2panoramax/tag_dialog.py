"""Parcourir les photos d'un dossier et decrire les objets vus : formulaire par type d'objet, ou tag libre.

Enumerations ecrites en entier (Qt.AlignmentFlag.AlignCenter) : valables avec Qt5 (QGIS 3) comme Qt6 (QGIS 4).
"""
from __future__ import annotations

import os

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QPoint, QRect, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QImage, QImageReader, QKeySequence, QPainter, QPen
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                                 QListWidget, QPushButton, QScrollArea, QSizePolicy, QSlider, QVBoxLayout, QWidget)

try:  # Qt6 : QShortcut est dans QtGui
    from qgis.PyQt.QtGui import QShortcut
except ImportError:
    from qgis.PyQt.QtWidgets import QShortcut

from . import ui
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
        self.scale = 1.0  # image affichee / photo d'origine (une image du serveur est plus petite)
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
        """Point du widget -> pixels de la photo d'origine."""
        r = self.target()
        x = (point.x() - r.x()) * self.image.width() / max(1, r.width())
        y = (point.y() - r.y()) * self.image.height() / max(1, r.height())
        return (min(max(x, 0), self.image.width()) / self.scale, min(max(y, 0), self.image.height()) / self.scale)

    def to_widget(self, x, y):
        r = self.target()
        return QPoint(int(r.x() + x * self.scale * r.width() / max(1, self.image.width())),
                      int(r.y() + y * self.scale * r.height() / max(1, self.image.height())))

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
        super().__init__("Objet à décrire")
        self.hide_detected = hide_detected
        self.on_lists = None  # appele apres une modification des listes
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
        # zone de hauteur fixe : les boutons places dessous ne bougent pas d'un type d'objet a l'autre
        zone = QScrollArea()
        zone.setWidgetResizable(True)
        zone.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        stack = QVBoxLayout(inner)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.addWidget(box)
        self.preview = QLabel("")
        self.preview.setWordWrap(True)
        self.preview.setStyleSheet("color: #3f465a")
        stack.addWidget(self.preview)
        stack.addStretch(1)
        zone.setWidget(inner)
        zone.setFixedHeight(self.fontMetrics().height() * 10)
        lay.addWidget(zone)
        lay.addWidget(QLabel("Autres tags :"))
        self.tag = QLineEdit()
        self.tag.setPlaceholderText("clé=valeur ; clé=valeur (facultatif)")
        lay.addWidget(self.tag)
        self.keep_tag = QCheckBox("Garder pour l'objet suivant")
        lay.addWidget(self.keep_tag)
        self.lists_button = _button("Modifier les listes...", self.edit_lists)
        lay.addWidget(self.lists_button)
        self.category.currentTextChanged.connect(self._fill_objects)
        self.object.currentTextChanged.connect(self._fill_fields)
        self.tag.textChanged.connect(self._preview)
        self.reload_lists()
        ui.dress(self)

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
            if self.on_lists:
                self.on_lists()

    def _fill_objects(self, *_):
        self.object.clear()
        category = self.category.currentText()
        names = catalog.CATALOG.get(category, {})
        self.object.addItems([n for n in names
                              if "*" not in names[n][0]  # un motif sert au classement, pas a la saisie
                              and not (self.hide_detected and catalog.server_detected(category, n))])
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

    def added(self):
        """Apres un ajout : la saisie libre ne passe pas d'elle-meme a l'objet suivant."""
        if not self.keep_tag.isChecked():
            self.tag.clear()

    def _preview(self, *_):
        try:
            self.preview.setText(tags.format_tags(self.current_tags(), "\n"))
        except ValueError as e:
            self.preview.setText(str(e))
