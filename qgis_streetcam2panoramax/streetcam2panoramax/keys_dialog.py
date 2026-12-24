"""Saisie des cles des services velo (rangees dans le gestionnaire d'authentification de QGIS)."""
from __future__ import annotations

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QMessageBox,
                                 QVBoxLayout)

from .qgis_io import ServiceKeys

FIELDS = (("geovelo", "Geovelo (itinéraire)", "https://developers.geovelo.app/api-itineraire/"),
          ("graphhopper", "GraphHopper (itinéraire)", "https://graphhopper.com/dashboard/signup"),
          ("thunderforest", "Thunderforest (carte OpenCycleMap)", "https://www.thunderforest.com/pricing/"))


class KeysDialog(QDialog):
    def __init__(self, parent=None, store=None):
        super().__init__(parent)
        self.store = store or ServiceKeys()
        self.setWindowTitle("Clés des services vélo")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        intro = QLabel("Facultatif : le calcul interne et la carte CyclOSM fonctionnent sans clé. Les clés sont "
                       "chiffrées par QGIS. La clé Thunderforest est aussi écrite dans les projets qui affichent "
                       "OpenCycleMap.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        self.edits, self.known = {}, {}
        for key, label, url in FIELDS:
            edit = QLineEdit()
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.known[key] = bool(self.store.saved(key))
            edit.setPlaceholderText("enregistrée (laisser vide pour la garder)" if self.known[key] else "aucune")
            link = QLabel('<a href="%s">obtenir une clé</a>' % url)
            link.setOpenExternalLinks(True)
            form.addRow(label, edit)
            form.addRow("", link)
            self.edits[key] = edit
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
                                   | QDialogButtonBox.StandardButton.Reset)
        buttons.button(QDialogButtonBox.StandardButton.Reset).setText("Effacer les clés")
        buttons.button(QDialogButtonBox.StandardButton.Reset).clicked.connect(self.clear)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def save(self):
        try:
            for key, edit in self.edits.items():
                if edit.text().strip():
                    self.store.save_key(key, edit.text().strip())
        except RuntimeError as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        self.accept()

    def clear(self):
        for key, edit in self.edits.items():
            self.store.delete_key(key)
            edit.clear()
            edit.setPlaceholderText("aucune")
