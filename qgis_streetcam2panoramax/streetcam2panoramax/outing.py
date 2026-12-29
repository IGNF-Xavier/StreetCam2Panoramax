"""Bloc « Sortie » du panneau : affiche ce que calcule le traitement « Avancement d'une sortie »."""
from __future__ import annotations

import html
import os

from qgis.gui import QgsCollapsibleGroupBox
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QMenu, QPushButton, QVBoxLayout

DONE, NEXT, LATER = "✔", "●", "○"


class Outing(QgsCollapsibleGroupBox):
    def __init__(self, on_action, on_folder, recent):
        super().__init__("Sortie")
        self.on_action, self.on_folder, self.recent = on_action, on_folder, recent
        self.action = ""
        lay = QVBoxLayout(self)
        lay.setSpacing(2)
        self.lines = QLabel("")
        self.lines.setTextFormat(Qt.TextFormat.RichText)
        self.lines.setWordWrap(True)
        lay.addWidget(self.lines)
        row = QHBoxLayout()
        self.next = QPushButton("")
        self.next.clicked.connect(lambda _=False: self.on_action(self.action))
        row.addWidget(self.next, 1)
        other = QPushButton("Autre sortie")
        menu = QMenu(other)
        menu.aboutToShow.connect(lambda: self._fill(menu))
        other.setMenu(menu)
        row.addWidget(other)
        lay.addLayout(row)
        self.hide()

    def _fill(self, menu):
        menu.clear()
        for folder in self.recent():
            menu.addAction(os.path.basename(folder) or folder, lambda f=folder: self.on_folder(f)).setToolTip(folder)
        menu.addSeparator()
        menu.addAction("Choisir un dossier…", self._browse)

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Dossier d'images")
        if folder:
            self.on_folder(folder)

    def show_status(self, status):
        steps = status["steps"]
        first = next((i for i, step in enumerate(steps) if not step[2]), None)
        lines = []
        for i, (name, detail, done) in enumerate(steps):
            mark, color = (DONE, "#2e7d32") if done else (NEXT, "#1565c0") if i == first else (LATER, "#888888")
            lines.append('<span style="color:%s">%s</span> %s : %s' % (
                color, mark, "<b>%s</b>" % name if i == first else name, html.escape(detail)))
        folder = os.path.normpath(status["folder"])
        self.setTitle("Sortie : %s" % (os.path.basename(folder) or folder))
        self.lines.setText("<br>".join(lines))
        self.action = status["action"]
        self.next.setText(status["button"] + " →")
        self.show()
