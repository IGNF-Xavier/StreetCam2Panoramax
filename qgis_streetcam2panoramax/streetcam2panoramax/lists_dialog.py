"""Modifier les listes de saisie : un tableau, une ligne par champ d'objet, controle selon la syntaxe OSM."""
from __future__ import annotations

import json
import os

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QTableWidget,
                                 QTableWidgetItem, QVBoxLayout)

from . import ui
from .core import catalog

HEADERS = ["Famille", "Objet", "Tag OSM de l'objet", "Champ", "Clé OSM du champ", "Choix (libelle=valeur ; ...)"]
WIKI = "https://wiki.openstreetmap.org/wiki/"


def lists_path() -> str:
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "streetcam2panoramax", "listes.json")


def load_lists() -> str:
    """Charge les listes de l'utilisateur ; renvoie le message d'erreur si son fichier est invalide."""
    try:
        catalog.load(lists_path())
        return ""
    except (OSError, ValueError, KeyError, TypeError) as e:
        catalog.load("")  # listes d'origine
        return "Vos listes (%s) sont illisibles, les listes d'origine sont utilisées : %s" % (lists_path(), e)


class ListsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Listes de saisie")
        self.resize(1100, 640)
        lay = QVBoxLayout(self)
        help_label = QLabel(
            "Une ligne par champ ; répétez famille, objet et tag pour les champs d'un même objet (champ vide : objet "
            "sans champ). Un tag avec « * » (ex. traffic_sign=FR:B*) regroupe les valeurs détectées. Les tags suivent OpenStreetMap : « Aide OSM » ouvre la page de la clé choisie. Le champ "
            "« État » est ajouté automatiquement a chaque objet.")
        help_label.setWordWrap(True)
        lay.addWidget(help_label)
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.table, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #c62828")
        lay.addWidget(self.status)
        row = QHBoxLayout()
        for text, slot in (("Ajouter une ligne", self.add_row), ("Supprimer la ligne", self.remove_row),
                           ("Aide OSM", self.open_wiki), ("Importer...", self.import_file),
                           ("Exporter...", self.export_file), ("Listes d'origine", self.restore), (None, None),
                           ("Enregistrer", self.save), ("Annuler", self.reject)):
            if text is None:
                row.addStretch(1)
                continue
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            row.addWidget(b)
        lay.addLayout(row)
        self.fill(catalog.to_rows())
        self.table.resizeColumnsToContents()
        ui.dress(self)

    def fill(self, rows):
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                self.table.setItem(i, j, QTableWidgetItem(str(value)))

    def rows(self):
        def text(i, j):
            item = self.table.item(i, j)
            return item.text() if item else ""

        return [[text(i, j) for j in range(len(HEADERS))] for i in range(self.table.rowCount())]

    def add_row(self):
        """Nouvelle ligne sous la ligne choisie, avec la meme famille, le meme objet et le meme tag."""
        i = self.table.currentRow()
        base = self.rows()[i][:3] if i >= 0 else ["", "", ""]
        i = i + 1 if i >= 0 else self.table.rowCount()
        self.table.insertRow(i)
        for j, value in enumerate(base + ["", "", ""]):
            self.table.setItem(i, j, QTableWidgetItem(value))
        self.table.setCurrentCell(i, 0)

    def remove_row(self):
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())

    def open_wiki(self):
        i, j = self.table.currentRow(), self.table.currentColumn()
        page = "Map_features"
        if i >= 0:
            row = self.rows()[i]
            if j != 2 and row[4].strip():
                page = "Key:" + row[4].strip()
            elif "=" in row[2]:
                page = "Tag:" + row[2].strip()
        QDesktopServices.openUrl(QUrl(WIKI + page))

    def save(self):
        try:
            catalog.save(lists_path(), self.rows())
        except (ValueError, OSError) as e:
            self.status.setText(str(e))
            return
        self.accept()

    def restore(self):
        if QMessageBox.question(self, "Listes d'origine ?", "Remplacer vos listes par celles du plugin ?") \
                == QMessageBox.StandardButton.Yes:
            catalog.reset(lists_path())
            self.accept()

    def export_file(self):
        path, _ = QFileDialog.getSaveFileName(self, "Exporter les listes", "listes_panoramax.json", "JSON (*.json)")
        if path:
            try:
                catalog.from_rows(self.rows())
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"lignes": self.rows()}, f, ensure_ascii=False, indent=1)
            except (ValueError, OSError) as e:
                self.status.setText(str(e))

    def import_file(self):
        """Remplit le tableau ; rien n'est applique avant « Enregistrer »."""
        path, _ = QFileDialog.getOpenFileName(self, "Importer des listes", "", "JSON (*.json)")
        if path:
            try:
                with open(path, encoding="utf-8") as f:
                    rows = json.load(f)["lignes"]
                catalog.from_rows(rows)
            except (OSError, ValueError, KeyError, TypeError) as e:
                self.status.setText("Import impossible : %s" % e)
                return
            self.fill(rows)
            self.status.setText("")
