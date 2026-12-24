"""Champ « adresse, lieu ou commune » avec suggestions de la Geoplateforme."""
from __future__ import annotations

import json

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsNetworkAccessManager,
                       QgsProcessingParameterString, QgsProject)
from qgis.PyQt.QtCore import QStringListModel, Qt, QTimer, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest
from qgis.PyQt.QtWidgets import QCompleter, QLineEdit
from qgis.utils import iface

from .core import geocodage
from .core.panoramax_api import USER_AGENT


def map_centre():
    """Centre de la carte (WGS 84), pour proposer d'abord les lieux proches."""
    try:
        canvas = iface.mapCanvas()
        to_wgs = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(),
                                        QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
        point = to_wgs.transform(canvas.center())
    except Exception:  # pas de carte, ou centre hors projection
        return None
    return (point.x(), point.y()) if -180 <= point.x() <= 180 and -90 <= point.y() <= 90 else None


class PlaceEdit(QLineEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.places = {}  # texte affiche -> Place
        self.setPlaceholderText("Adresse, lieu ou commune (ou désignez le point sur la carte)")
        self.setClearButtonEnabled(True)
        self.model = QStringListModel(self)
        self.completer_ = QCompleter(self.model, self)
        self.completer_.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.completer_.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setCompleter(self.completer_)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(350)
        self.timer.timeout.connect(self.ask)
        self.textEdited.connect(lambda _: self.timer.start())

    def ask(self):
        text = self.text().strip()
        if len(text) < 3:
            return
        request = QNetworkRequest(QUrl(geocodage.completion_url(text, map_centre())))
        request.setRawHeader(b"User-Agent", USER_AGENT.encode("utf-8"))
        reply = QgsNetworkAccessManager.instance().get(request)
        reply.finished.connect(lambda r=reply, asked=text: self.show_places(r, asked))

    def show_places(self, reply, asked):
        try:
            if asked != self.text().strip():
                return  # la saisie a continue entre-temps
            places = geocodage.suggestions(json.loads(bytes(reply.readAll()).decode("utf-8")))
        except (RuntimeError, ValueError):
            return
        finally:
            try:
                reply.deleteLater()
            except RuntimeError:
                pass
        self.places.update({p.label: p for p in places})
        self.model.setStringList([p.label for p in places])
        if places and self.hasFocus():
            self.completer_.complete()

    def value(self) -> str:
        text = self.text().strip()
        place = self.places.get(text)
        return geocodage.encode(place.label, place.lon, place.lat) if place else text

    def set_value(self, value):
        text = str(value or "")
        if "@" in text:
            place = geocodage.resolve(text)
            self.places[place.label] = place
            text = place.label
        self.setText(text)


try:  # habillage du champ dans la fenetre du traitement ; absent de QGIS 4
    from processing.gui.wrappers import WidgetWrapper
except ImportError:
    PlaceWrapper = None
else:
    class PlaceWrapper(WidgetWrapper):
        def createWidget(self):
            return PlaceEdit()

        def setValue(self, value):
            self.widget.set_value(value)

        def value(self):
            return self.widget.value()


# QGIS 4 : plus d'habillage en Python, mais un type de parametre a nous avec son champ (mecanisme officiel).
PLACE_TYPE = "streetcam2panoramax_place"
_factory = None


class PlaceParameter(QgsProcessingParameterString):
    def type(self):
        return PLACE_TYPE

    def clone(self):
        copy = PlaceParameter(self.name(), self.description(), self.defaultValue(), False, True)
        copy.setMetadata(self.metadata())
        return copy


def register_field() -> None:
    """Declare le champ a suggestions aupres de QGIS (utile la ou PlaceWrapper n'existe pas)."""
    global _factory
    if PlaceWrapper is not None or _factory is not None:
        return
    from qgis.gui import (QgsAbstractProcessingParameterWidgetWrapper, QgsGui,
                          QgsProcessingParameterWidgetFactoryInterface)

    class Wrapper(QgsAbstractProcessingParameterWidgetWrapper):
        def createWidget(self):
            self.edit = PlaceEdit()
            self.edit.textChanged.connect(lambda _: self.widgetValueHasChanged.emit(self))
            return self.edit

        def setWidgetValue(self, value, context):
            self.edit.set_value(value)

        def widgetValue(self):
            return self.edit.value()

    class Factory(QgsProcessingParameterWidgetFactoryInterface):
        def parameterType(self):
            return PLACE_TYPE

        def createWidgetWrapper(self, parameter, type):
            return Wrapper(parameter, type)

        def compatibleParameterTypes(self, *args):
            return ["string"]

        def compatibleOutputTypes(self, *args):
            return ["outputString"]

    factory = Factory()
    if QgsGui.processingGuiRegistry().addParameterWidgetFactory(factory):
        _factory = factory


def unregister_field() -> None:
    global _factory
    if _factory is not None:
        from qgis.gui import QgsGui

        QgsGui.processingGuiRegistry().removeParameterWidgetFactory(_factory)
        _factory = None


def field_registered() -> bool:
    return _factory is not None
