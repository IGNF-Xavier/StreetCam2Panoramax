"""Relecture, apres envoi, des objets du serveur : confirmer, corriger, supprimer, ou ajouter un oubli.

Tout passe par les algorithmes `list_objects` et `edit_object`, lances en arriere-plan par l'assistant.
"""
from __future__ import annotations

import json
import os

from qgis.core import QgsProcessingUtils
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QListWidget, QMessageBox

from .core import review, service
from .tag_dialog import ObjectForm, PhotoBrowser, _button

SEEN_FILE = "panoramax_relecture.json"  # cadres confirmes : memoire locale, rien n'est envoye
ADD, CORRECT, DELETE = 0, 1, 2  # ordre du parametre ACTION de edit_object


class Reviewer(PhotoBrowser):
    def __init__(self, folder, instance, upload_set, run_alg, parent=None):
        self.folder, self.instance, self.upload_set, self.run_alg = folder, instance, upload_set, run_alg
        self.objects = []
        self._rows = []  # objets de la photo affichee, dans l'ordre de la liste
        super().__init__(
            service.jpeg_files(folder), "Relecture des objets - %s" % os.path.basename(os.path.normpath(folder)),
            "Pour chaque objet : confirmez-le, ou choisissez la bonne description a droite puis « Corriger », ou "
            "supprimez-le. Un oubli : tracez son cadre ; s'il en recouvre un de meme nature, celui-ci est complete.",
            parent)
        self.summary = QLabel("Lecture du serveur...")
        self.side.addWidget(self.summary)
        self.items = QListWidget()
        self.items.setWordWrap(True)
        self.items.currentRowChanged.connect(self._highlight)
        self.side.addWidget(self.items, 1)
        row = QHBoxLayout()
        for text, slot in (("Confirmer", self.confirm), ("Corriger", self.correct), ("Supprimer...", self.remove)):
            row.addWidget(_button(text, slot))
        self.side.addLayout(row)
        jump = QHBoxLayout()
        jump.addWidget(_button("Photo suivante a relire", self.next_to_review))
        jump.addWidget(_button("Relire le serveur", self.reload))
        self.side.addLayout(jump)
        self.form = ObjectForm()
        self.side.addWidget(self.form)
        self.view.drawn.connect(self.add_box)
        self.show_photo(0)
        self.reload()

    # -- serveur ----------------------------------------------------------------
    def reload(self):
        self.run_alg("list_objects", {"INSTANCE": self.instance, "UPLOAD_SET": self.upload_set,
                                      "OUTPUT": "TEMPORARY_OUTPUT"}, "Lecture des objets", self._loaded, load=False)

    def _loaded(self, res, ctx):
        layer = QgsProcessingUtils.mapLayerFromString(res["OUTPUT"], ctx)
        self.objects = [{"collection": f["collection"], "picture": f["picture"], "annotation": f["annotation"],
                         "file": f["file"], "tags": f["tags"], "source": f["source"],
                         "box": [int(v) for v in str(f["box"]).split(",")], "confidence": int(f["confidence"])}
                        for f in (layer.getFeatures() if layer else [])]
        self._ids = json.loads(res["PICTURES"])
        auto = sum(o["source"] == "auto" for o in self.objects)
        self.summary.setText("%d objet(s) sur le serveur, dont %d detecte(s) automatiquement." % (len(self.objects), auto)
                             if self.objects else
                             "Aucun objet pour l'instant : la detection du serveur peut prendre plusieurs jours.")
        self.show_photo(self.slider.value())

    def _edit(self, action, obj=None, shape=None, found=(), confirm=False):
        name = self.current_name()
        collection, picture = (obj["collection"], obj["picture"]) if obj else self._ids.get(name, ("", ""))
        if not picture:
            self.status.setText("Cette photo n'est pas (encore) sur le serveur.")
            return
        params = {"INSTANCE": self.instance, "ACTION": action, "COLLECTION": collection, "PICTURE": picture,
                  "ANNOTATION": obj["annotation"] if obj else "", "CONFIRM": confirm,
                  "SHAPE": ",".join(str(v) for v in shape or []),
                  "TAGS": " ; ".join("%s=%s" % (t["key"], t["value"]) for t in found)}

        def done(res, ctx):
            self.status.setText(res["MESSAGE"])
            self.reload()

        self.run_alg("edit_object", params, "Mise a jour de l'objet", done, load=False)

    # -- affichage -----------------------------------------------------------------
    def _seen(self):
        path = os.path.join(self.folder, SEEN_FILE)
        if not os.path.exists(path):
            return set()
        with open(path, encoding="utf-8") as f:
            return set(json.load(f))

    def show_photo(self, index):
        if not self.files:
            return
        name = os.path.basename(self.files[index])
        self._rows = [o for o in self.objects if o["file"] == name]
        self.view.set_photo(self.files[index], [(o["box"], str(i + 1)) for i, o in enumerate(self._rows)])
        self.show_name()
        seen = self._seen()
        self.items.clear()
        for i, o in enumerate(self._rows):
            mark = "\u2714 " if o["annotation"] in seen else ""
            sure = " %d %%" % o["confidence"] if o["confidence"] >= 0 else ""
            self.items.addItem("%s%d. [%s%s] %s" % (mark, i + 1, o["source"], sure, o["tags"]))
        if self._rows:
            self.items.setCurrentRow(0)

    def _highlight(self, row):
        self.view.boxes = [(o["box"], (">> %d" if i == row else "%d") % (i + 1)) for i, o in enumerate(self._rows)]
        self.view.update()

    def _selected(self):
        row = self.items.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        self.status.setText("Selectionnez d'abord un objet dans la liste.")
        return None

    def next_to_review(self):
        seen = self._seen()
        todo = {o["file"] for o in self.objects if o["annotation"] not in seen}
        for step in range(1, len(self.files) + 1):
            i = (self.slider.value() + step) % len(self.files)
            if os.path.basename(self.files[i]) in todo:
                self.slider.setValue(i)
                return
        self.status.setText("Tous les objets sont relus.")

    # -- actions ---------------------------------------------------------------
    def confirm(self):
        obj = self._selected()
        if obj:
            seen = sorted(self._seen() | {obj["annotation"]})  # lu avant d'ouvrir en ecriture
            with open(os.path.join(self.folder, SEEN_FILE), "w", encoding="utf-8") as f:
                json.dump(seen, f)
            row = self.items.currentRow()
            self.show_photo(self.slider.value())
            self.items.setCurrentRow(row)
            self.status.setText("Objet confirme (note sur votre poste).")

    def correct(self):
        obj = self._selected()
        found = obj and self.form_tags()
        if found:
            self._edit(CORRECT, obj, found=found)

    def add_box(self, shape):
        found = self.form_tags()
        if found:
            self._edit(ADD, shape=shape, found=found)

    def remove(self):
        obj = self._selected()
        if obj and QMessageBox.question(
                self, "Supprimer ?", "Supprimer cet objet du serveur ?\n\n%s\n\nUne nouvelle detection pourrait le "
                "recreer." % obj["tags"]) == QMessageBox.StandardButton.Yes:
            self._edit(DELETE, obj, confirm=True)
