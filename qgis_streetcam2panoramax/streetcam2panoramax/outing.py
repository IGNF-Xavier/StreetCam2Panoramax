"""Bloc « Sortie » du panneau : affiche ce que calcule le traitement « Avancement d'une sortie »."""
from __future__ import annotations

import html
import os

from qgis.gui import QgsCollapsibleGroupBox
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QVBoxLayout

from . import ui

DONE = "✔"


class Outing(QgsCollapsibleGroupBox):
    def __init__(self, on_action, on_folder, recent):
        super().__init__("Sortie")
        self.on_action, self.on_folder, self.recent = on_action, on_folder, recent
        self.action = ""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 4, 0, 0)
        board = QFrame()  # le cadre distingue le suivi des etapes de travail situees dessous
        board.setObjectName("board")
        board.setStyleSheet("#board { background: %s; border: 2px solid %s; border-radius: 8px; }" % (ui.PALE, ui.NIGHT))
        outer.addWidget(board)
        lay = QVBoxLayout(board)
        lay.setSpacing(4)
        self.head = ui.Label("")
        ui.heading(self.head)
        lay.addWidget(self.head)
        self.lines = ui.Label("")
        self.lines.setTextFormat(Qt.TextFormat.RichText)
        self.lines.setWordWrap(True)
        lay.addWidget(self.lines)
        row = QHBoxLayout()
        self.next = QPushButton("")
        ui.main(self.next)  # la suite de la sortie : bouton plein des sa creation
        self.next.clicked.connect(lambda _=False: self.on_action(self.action))
        row.addWidget(self.next, 1)
        other = QPushButton("Autre sortie")
        menu = QMenu(other)
        menu.aboutToShow.connect(lambda: self._fill(menu))
        other.setMenu(menu)
        row.addWidget(other)
        lay.addLayout(row)
        self.hide()
        ui.dress(self)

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
        cells = []
        for i, (name, detail, done) in enumerate(steps):
            # faite : vert ; en cours : bleu plein ; a venir : blanc
            back, ink, mark = ("#e3f4e4", "#1b5e20", DONE) if done else (ui.BLUE, ui.WHITE, str(i + 1)) \
                if i == first else (ui.WHITE, "#6b6b6b", str(i + 1))
            cells.append('<td width="%d%%" align="center" bgcolor="%s" style="color:%s">'
                         '<span style="font-size:large;font-weight:bold;color:%s">%s</span><br>'
                         '<span style="font-weight:bold;color:%s">%s</span><br>'
                         '<span style="font-size:small;color:%s">%s</span></td>'
                         % (100 // len(steps), back, ink, ink, mark, ink, name, ink, html.escape(detail)))
        done_count = sum(1 for step in steps if step[2])
        self.head.setText("Avancement : %d étape(s) sur %d" % (done_count, len(steps)))
        folder = os.path.normpath(status["folder"])
        self.setTitle("Suivi de la sortie : %s" % (os.path.basename(folder) or folder))
        self.lines.setText('<table width="100%%" cellspacing="3" cellpadding="2"><tr>%s</tr></table>' % "".join(cells))
        self.action = status["action"]
        self.next.setText(status["button"] + " →")
        self.show()
