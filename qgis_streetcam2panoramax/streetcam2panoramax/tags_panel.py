"""Tags d'une campagne deja envoyee : la completer ou la corriger depuis « 4. Suivi »."""
from __future__ import annotations

import json
import os

from qgis.PyQt.QtWidgets import (QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                                 QLineEdit, QPushButton, QVBoxLayout)

from . import ui
from .core import lens, tags

TRANSPORTS = (("(non renseigné)", ""), ("À pied", "walk"), ("À vélo", "bike"), ("En voiture", "car"))
WEATHER = (("(non renseignée)", ""), ("Soleil", "sun"), ("Nuageux", "clouds"), ("Brouillard", "fog"),
           ("Pluie", "rain"), ("Neige", "snow"))


class TagsPanel(QGroupBox):
    """`run(params, on_done)` lance le traitement ; `ask(question, choix)` confirme dans le panneau."""

    def __init__(self, run, ask):
        super().__init__("Tags de la campagne")
        self.run, self.ask = run, ask
        self.ident, self.folder, self.before = "", "", []
        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.transport, self.weather = QComboBox(), QComboBox()
        self.others = QLineEdit()
        self.others.setPlaceholderText("clé=valeur ; clé=valeur")
        form.addRow("Déplacement :", self.transport)
        form.addRow("Météo :", self.weather)
        form.addRow("Autres tags :", self.others)
        lay.addLayout(form)
        self.photos_title = ui.Label("Toutes les photos (photogrammétrie)")
        self.photos_title.setWordWrap(True)
        lay.addWidget(self.photos_title)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.device = ui.Label("")
        self.device.setWordWrap(True)
        form.addRow(self.device)
        self.lens = QComboBox()
        self.lens.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.lens.setMinimumContentsLength(18)
        form.addRow("Objectif :", self.lens)
        self.height = QDoubleSpinBox()
        self.height.setRange(0, 10)
        self.height.setDecimals(2)
        self.height.setSingleStep(0.05)
        self.height.setSuffix(" m")
        self.height.setSpecialValueText("ne pas changer")
        form.addRow("Hauteur caméra :", self.height)
        self.added = QLineEdit()
        self.added.setPlaceholderText("clé=valeur ; clé=valeur")
        form.addRow("Tags à ajouter :", self.added)
        self.calage = ui.Label("")
        self.calage.setWordWrap(True)
        form.addRow(self.calage)
        lay.addLayout(form)
        self.btn_folder = QPushButton("Reprendre le calage d'un dossier…")
        self.btn_folder.clicked.connect(lambda _=False: self._browse())
        lay.addWidget(self.btn_folder)
        row = QHBoxLayout()
        close = QPushButton("Annuler")
        close.clicked.connect(lambda _=False: self.hide())
        self.btn_check = QPushButton("Vérifier les changements")
        self.btn_check.clicked.connect(lambda _=False: self.check())
        row.addWidget(close)
        row.addStretch(1)
        row.addWidget(self.btn_check)
        lay.addLayout(row)
        self.hide()

    def open(self, ident, title, folder):
        """Affiche le panneau puis lit l'etat du serveur (simulation sans aucun changement demande)."""
        self.ident = ident
        ui.heading(self.photos_title)  # apres l'habillage du panneau, qui remet la police des blocs
        self.setTitle("Tags de « %s »" % title)
        self.others.clear()
        self.added.clear()
        self.height.setValue(0)
        self._set_folder(folder)
        self.device.setText("Lecture de la campagne sur le serveur…")
        self.btn_check.setEnabled(False)
        self.show()
        self.run({"UPLOAD_SET": ident, "DRY_RUN": True}, self._loaded)

    def _set_folder(self, folder):
        self.folder = folder if folder and os.path.isdir(folder) else ""
        self.calage.setText("Le calage des fichiers de « %s » sera repris." % os.path.basename(os.path.normpath(folder))
                            if self.folder else "Aucun dossier : seuls vos choix ci-dessus sont envoyés.")

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Dossier des images de cette campagne", self.folder)
        if folder:
            self._set_folder(folder)

    def _loaded(self, res):
        info = json.loads(res["INFO"])
        self.before = info["campaign"]
        for box, choices, key in ((self.transport, TRANSPORTS, "transport"), (self.weather, WEATHER, "weather")):
            box.clear()
            for label, value in choices:
                box.addItem(label, value)
            value = next((t["value"] for t in self.before if t["key"] == key), "")
            if box.findData(value) < 0:
                box.addItem(value, value)
            box.setCurrentIndex(box.findData(value))
        self.others.setText(tags.format_tags([t for t in self.before if t["key"] not in ("transport", "weather")]))
        device = info["device"]
        self.device.setText("%d photo(s)%s" % (info["total"], " · %s %s, %d × %d" % (
            device["make"], device["model"], device["width"], device["height"]) if device else ""))
        self._fill_lenses(device)
        self.btn_check.setEnabled(True)

    def _fill_lenses(self, device):
        """Les objectifs compatibles avec les photos du serveur, ceux de cet appareil en premier."""
        self.lens.clear()
        self.lens.addItem("ne pas changer", None)
        if not device:
            return
        name = device["model"].lower()
        fitting = [e for e in lens.stock() if lens.fits(e["camera"], device["width"], device["height"])
                   and not lens.refusal(e["camera"])]
        same = lambda e: bool(name) and name in str(e["camera"].get("camera_model", "")).lower()  # noqa: E731
        for entry in sorted(fitting, key=lambda e: not same(e)):
            self.lens.addItem(lens.label(entry["camera"]), entry)
            self.lens.setItemData(self.lens.count() - 1, lens.label(entry["camera"]), 3)  # info-bulle

    def params(self):
        """Ce qui est demande ; leve ValueError si une saisie est invalide."""
        wanted = tags.parse_tags(self.others.text())
        for box, key in ((self.transport, "transport"), (self.weather, "weather")):
            if box.currentData():
                wanted.append({"key": key, "value": box.currentData()})
        kept = {t["key"] for t in wanted}
        entry = self.lens.currentData()
        return {"UPLOAD_SET": self.ident, "CAMPAIGN": tags.format_tags(wanted),
                "CAMPAIGN_REMOVE": " ; ".join(sorted({t["key"] for t in self.before} - kept)),
                "TAGS": tags.format_tags(tags.parse_tags(self.added.text())), "HEIGHT": self.height.value(),
                "LENS": lens.as_file(entry) if entry else "", "FOLDER": self.folder}

    def check(self):
        try:
            params = self.params()
        except ValueError as e:
            self.device.setText(str(e))
            return

        def simulated(res):
            if not res["PHOTOS"] and not res["CHANGES"]:
                self.ask("Rien à changer : le serveur a déjà ces tags.", [])
                return
            self.ask("%s\n\nEnvoyer à Panoramax ? Les valeurs différentes des mêmes clés sont remplacées."
                     % res["MESSAGE"], [("Envoyer les changements", lambda: self.run(params, self._sent))])

        self.run(dict(params, DRY_RUN=True), simulated)

    def _sent(self, res):
        self.hide()
        self.ask(res["MESSAGE"], [])
