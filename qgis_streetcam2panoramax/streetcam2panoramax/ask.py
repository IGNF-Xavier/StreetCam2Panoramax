"""Demande de confirmation affichee dans le panneau ou la vue Photos : aucune fenetre ne bloque QGIS."""
from __future__ import annotations

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout


from . import ui
class AskBar(QFrame):
    """Une question a la fois, avec ses reponses en boutons. Une nouvelle question remplace la precedente."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("askBar")
        self.setStyleSheet("#askBar{background:#fff3cd;border:1px solid #e0c060;border-radius:4px}"
                           "#askBar QLabel{color:#5f4300}")
        lay = QVBoxLayout(self)
        self.label = QLabel("")
        self.label.setTextFormat(Qt.TextFormat.PlainText)  # titres de lots et tags : jamais interpretes
        self.label.setWordWrap(True)
        lay.addWidget(self.label)
        self._answers = QVBoxLayout()
        lay.addLayout(self._answers)
        self.buttons = []
        self.hide()
        ui.dress(self)

    def ask(self, text, choices, cancel="Annuler"):
        """`choices` : [(libelle, fonction), ...]. Le dernier bouton, `cancel`, ferme sans rien faire."""
        self.dismiss()
        self.label.setText(text)
        for label, action in list(choices) + [(cancel, None)]:
            button = QPushButton(label)
            ui.style(button)
            button.clicked.connect(lambda _=False, a=action: self._answer(a))
            self._answers.addWidget(button)
            self.buttons.append(button)
        self.show()

    def _answer(self, action):
        self.dismiss()
        if action is not None:
            action()

    def dismiss(self):
        self.hide()
        for button in self.buttons:
            button.hide()
            button.deleteLater()
        self.buttons = []
