"""Fournisseur Processing « StreetCam2Panoramax »."""
from __future__ import annotations

import os

from qgis.core import QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

from .algorithms import ALGORITHMS

PROVIDER_ID = "streetcam2panoramax"


class PanoramaxProvider(QgsProcessingProvider):
    def id(self):
        return PROVIDER_ID

    def name(self):
        return "StreetCam2Panoramax"

    def longName(self):
        return "StreetCam2Panoramax : video, images et envoi"

    def icon(self):
        return QIcon(os.path.join(os.path.dirname(__file__), "icon.svg"))

    def helpId(self):
        from .external import doc_url

        return doc_url("algorithmes/")

    def loadAlgorithms(self):
        for cls in ALGORITHMS:
            self.addAlgorithm(cls())
