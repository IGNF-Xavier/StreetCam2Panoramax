"""Fournisseur Processing « StreetCam2Panoramax »."""
from __future__ import annotations

import os

from qgis.core import QgsProcessingModelAlgorithm, QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

from .algorithms import ALGORITHMS

PROVIDER_ID = "streetcam2panoramax"
MODELS = os.path.join(os.path.dirname(__file__), "models")  # chaines pretes a l'emploi (.model3)


class PanoramaxProvider(QgsProcessingProvider):
    def id(self):
        return PROVIDER_ID

    def name(self):
        return "StreetCam2Panoramax"

    def longName(self):
        return "StreetCam2Panoramax : vidéo, images et envoi"

    def icon(self):
        return QIcon(os.path.join(os.path.dirname(__file__), "icon.svg"))

    def helpId(self):
        from .external import doc_url

        return doc_url("algorithmes/")

    def loadAlgorithms(self):
        for cls in ALGORITHMS:
            self.addAlgorithm(cls())
        for name in sorted(os.listdir(MODELS)) if os.path.isdir(MODELS) else []:
            model = QgsProcessingModelAlgorithm()
            if name.endswith(".model3") and model.fromFile(os.path.join(MODELS, name)):
                self.addAlgorithm(model)
