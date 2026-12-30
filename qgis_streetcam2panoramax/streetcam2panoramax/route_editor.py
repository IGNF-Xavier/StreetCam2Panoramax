"""Onglet « Itinéraire » du panneau : départ, arrivée et étapes par texte ou clic sur la carte, calcul, GPX."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry,
                       QgsMarkerSymbol, QgsPalLayerSettings, QgsPointXY, QgsProcessingAlgRunnerTask,
                       QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsSingleSymbolRenderer, QgsTextBufferSettings,
                       QgsTextFormat, QgsVectorLayer, QgsVectorLayerSimpleLabeling)
from qgis.gui import QgsMapToolEmitPoint
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                                 QListWidget, QProgressBar, QPushButton, QVBoxLayout, QWidget)

from . import ui
from .algorithms import ROUTE_PROPERTY, PlanRouteAlgorithm as algo
from .core import geocodage, itineraire
from .place_widget import PlaceEdit, map_centre
from .qgis_io import QgisTransport
from .tasks import keep_until_exit

STEPS_PROPERTY = "panoramax/steps"
WGS84 = "EPSG:4326"


def route_layer():
    """Le dernier itineraire calcule encore present dans le projet."""
    found = [layer for layer in QgsProject.instance().mapLayers().values() if layer.customProperty(ROUTE_PROPERTY)]
    return max(found, key=lambda layer: json.loads(layer.customProperty(ROUTE_PROPERTY))["computed"]) if found else None


class RouteTab(QWidget):
    def __init__(self, iface=None, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.layer_id, self.steps = None, []
        self.picking = None  # "start", "end" ou "steps" tant qu'on attend un clic
        self.running = None  # (tache, contexte, retour) tant que le calcul tourne
        self._sent = {}  # depart et arrivee repris du dernier calcul

        box = QVBoxLayout(self)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.pick_buttons, self.edits = {}, {}
        for key, label in (("start", "Départ"), ("end", "Arrivée")):
            self.edits[key] = PlaceEdit()
            self.edits[key].setPlaceholderText("Adresse, lieu ou commune")
            form.addRow(label, self._with_pick(key, self.edits[key]))
        box.addLayout(form)

        box.addWidget(QLabel("Étapes (là où les traces manquent)"))
        self.step_edit = PlaceEdit()
        self.step_edit.setPlaceholderText("Adresse ou lieu, puis Entrée")
        self.step_edit.returnPressed.connect(self.add_typed_step)
        self.step_edit.completer_.activated.connect(lambda _: self.add_typed_step())
        box.addWidget(self._with_pick("steps", self.step_edit))
        self.list = QListWidget()
        self.list.setMaximumHeight(110)
        box.addWidget(self.list)
        self.remove_button = QPushButton("Retirer l'étape")
        self.remove_button.clicked.connect(self.remove_step)
        box.addWidget(self.remove_button)

        options = QFormLayout()
        self.detour = QDoubleSpinBox()
        self.detour.setRange(0, 200)
        self.detour.setDecimals(0)
        self.detour.setSuffix(" %")
        self.detour.setValue(30)
        options.addRow("Détour maximal", self.detour)
        self.years = QDoubleSpinBox()
        self.years.setRange(0, 30)
        self.years.setDecimals(1)
        self.years.setSuffix(" an(s)")
        self.years.setValue(2)
        options.addRow("Refaire après", self.years)
        self.engine = QComboBox()
        self.engine.addItems([label for _, label in algo.ENGINES])
        options.addRow("Calcul", self.engine)
        self.basemap = QComboBox()
        self.basemap.addItems([label for _, label in algo.BASEMAP_CHOICES])
        self.basemap.setCurrentIndex(1)
        options.addRow("Carte vélo", self.basemap)
        self.traces = QCheckBox("Afficher les traces Panoramax existantes")
        self.traces.setChecked(True)
        options.addRow(self.traces)
        box.addLayout(options)

        self.run_button = QPushButton("Calculer l'itinéraire")
        self.run_button.clicked.connect(self.calculate)
        box.addWidget(self.run_button)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        box.addWidget(self.progress)
        self.info = QLabel()
        self.info.setWordWrap(True)
        box.addWidget(self.info)
        self.gpx_button = QPushButton("Enregistrer le GPX pour le téléphone...")
        self.gpx_button.clicked.connect(lambda: self.save_gpx())
        box.addWidget(self.gpx_button)
        box.addStretch(1)

        self.instances = "ign,osm-fr"
        self.tool = None
        if iface is not None:
            self.tool = QgsMapToolEmitPoint(iface.mapCanvas())
            self.tool.canvasClicked.connect(self.clicked)
            self.tool.deactivated.connect(lambda: self.pick(None))
        for button in self.pick_buttons.values():
            button.setEnabled(iface is not None)
        self.reload()
        ui.dress(self)

    def _with_pick(self, key, edit):
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(edit, 1)
        button = QPushButton("Carte")
        button.setCheckable(True)
        button.setToolTip("Cliquez ensuite sur la carte" + (" (plusieurs fois ; clic droit pour finir)"
                                                          if key == "steps" else ""))
        button.clicked.connect(lambda on, k=key: self.pick(k if on else None))
        row.addWidget(button)
        self.pick_buttons[key] = button
        return holder

    # ------------------------------------------------------------------ etat --

    def reload(self):
        """Reprend les reglages et les etapes de l'itineraire present sur la carte."""
        layer = route_layer()
        self.layer_id = layer.id() if layer else None
        self.gpx_button.setEnabled(layer is not None)
        self.run_button.setText("Recalculer" if layer else "Calculer l'itinéraire")
        if layer is not None:
            s = json.loads(layer.customProperty(ROUTE_PROPERTY))
            for key in ("start", "end"):
                current = self.edits[key].value()
                if not current or current != self._sent.get(key):
                    self.edits[key].set_value(geocodage.encode(self._name(key, s[key]), *s[key]))
                    self._sent[key] = self.edits[key].value()
            self.steps = [tuple(p) for p in s["steps"]]
            self.detour.setValue(s["detour"])
            self.years.setValue(s["years"])
            self.engine.setCurrentIndex(s["engine"])
            self.basemap.setCurrentIndex(s["basemap"])
            self.traces.setChecked(s["traces"])
            self.instances = s["instances"]
            self.info.setText("%.1f km, dont %.1f km jamais photographiés. Ajoutez une étape là où les traces "
                              "manquent, puis recalculez." % (s["length"] / 1000, s["new"] / 1000))
        self.show_steps()

    def _name(self, key, point):
        """Garde le nom deja affiche s'il designe ce point, sinon les coordonnees."""
        place = self.edits[key].places.get(self.edits[key].text().strip())
        if place and abs(place.lon - point[0]) < 1e-5 and abs(place.lat - point[1]) < 1e-5:
            return place.label
        return "Point %.5f, %.5f" % (point[1], point[0])

    def show_steps(self):
        row = self.list.currentRow()
        self.list.clear()
        self.list.addItems(["Étape %d : %.5f, %.5f" % (i + 1, lat, lon) for i, (lon, lat) in enumerate(self.steps)])
        self.list.setCurrentRow(min(row, self.list.count() - 1))
        self.remove_button.setEnabled(bool(self.steps))
        self.draw_steps()

    def draw_steps(self):
        project = QgsProject.instance()
        for layer in list(project.mapLayers().values()):
            if layer.customProperty(STEPS_PROPERTY):
                project.removeMapLayer(layer.id())
        if not self.steps:
            return
        layer = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", "Étapes de collecte", "memory")
        features = []
        for i, (lon, lat) in enumerate(self.steps):
            feature = QgsFeature(layer.fields())
            feature.setAttributes([i + 1])
            feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(lon, lat)))
            features.append(feature)
        layer.dataProvider().addFeatures(features)
        layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(
            {"color": "#00e5ff", "outline_color": "#000000", "outline_width": "0.6", "size": "5"})))
        text, halo, labels = QgsTextFormat(), QgsTextBufferSettings(), QgsPalLayerSettings()
        text.setSize(12)
        halo.setEnabled(True)
        halo.setColor(QColor("#ffffff"))
        text.setBuffer(halo)
        labels.setFormat(text)
        labels.fieldName = "n"
        layer.setLabeling(QgsVectorLayerSimpleLabeling(labels))
        layer.setLabelsEnabled(True)
        layer.setCustomProperty(STEPS_PROPERTY, True)
        project.addMapLayer(layer, False)
        project.layerTreeRoot().insertLayer(0, layer)

    # ------------------------------------------------------------------ actions --

    def pick(self, what):
        """Attend un clic sur la carte pour le depart, l'arrivee ou des etapes (None : on arrete)."""
        self.picking = what
        for key, button in self.pick_buttons.items():
            button.setChecked(key == what)
        if self.tool is None:
            return
        canvas = self.iface.mapCanvas()
        if what:
            canvas.setMapTool(self.tool)
        elif canvas.mapTool() == self.tool:
            canvas.unsetMapTool(self.tool)

    def clicked(self, point, button=Qt.MouseButton.LeftButton):
        if button != Qt.MouseButton.LeftButton or not self.picking:
            self.pick(None)
            return
        to_wgs = QgsCoordinateTransform(self.iface.mapCanvas().mapSettings().destinationCrs(),
                                        QgsCoordinateReferenceSystem(WGS84), QgsProject.instance())
        wgs = to_wgs.transform(point)
        if self.picking == "steps":
            self.add_step(wgs.x(), wgs.y())
        else:
            self.set_end(self.picking, wgs.x(), wgs.y())
            self.pick(None)

    def set_end(self, key, lon, lat):
        self.edits[key].set_value(geocodage.encode("Point %.5f, %.5f" % (lat, lon), lon, lat))

    def _resolve(self, edit, near=None):
        text = edit.value()
        if not text:
            return None
        place = geocodage.resolve(text, near, QgisTransport())
        edit.places[place.label] = place
        edit.setText(place.label)
        return (place.lon, place.lat)

    def add_step(self, lon, lat):
        ends = []
        for key in ("start", "end"):
            place = self.edits[key].places.get(self.edits[key].text().strip())
            ends.append((place.lon, place.lat) if place else None)
        if all(ends):
            self.steps = itineraire.insert_step(ends[0], self.steps, ends[1], (lon, lat))
        else:
            self.steps.append((lon, lat))
        self.show_steps()
        self.list.setCurrentRow(self.steps.index((lon, lat)))

    def add_typed_step(self):
        try:
            point = self._resolve(self.step_edit, map_centre())
        except (OSError, ValueError) as e:
            self.info.setText(str(e))
            return
        if point:
            self.add_step(*point)
            self.step_edit.clear()

    def remove_step(self):
        row = self.list.currentRow()
        if self.steps:
            del self.steps[row if row >= 0 else len(self.steps) - 1]
            self.show_steps()

    def calculate(self):
        if self.running or not self.run_button.isEnabled():
            return
        self.pick(None)
        self.run_button.setEnabled(False)  # la recherche d'adresse laisse l'interface reagir : pas de second calcul
        try:
            start = self._resolve(self.edits["start"], map_centre())
            end = self._resolve(self.edits["end"], start)
        except (OSError, ValueError) as e:
            self.run_button.setEnabled(True)
            self.info.setText(str(e))
            return
        if not start or not end:
            self.run_button.setEnabled(True)
            self.info.setText("Indiquez le départ et l'arrivée : texte ou bouton « Carte ».")
            return
        encoded = {"start": geocodage.encode(self.edits["start"].text(), *start),
                   "end": geocodage.encode(self.edits["end"].text(), *end)}
        self._sent = dict(encoded)
        params = {"START_TEXT": encoded["start"], "END_TEXT": encoded["end"],
                  "STEPS_TEXT": ";".join(geocodage.encode("Étape %d" % (i + 1), *p) for i, p in enumerate(self.steps)),
                  "DETOUR": self.detour.value(), "YEARS": self.years.value(), "INSTANCES": self.instances,
                  "ENGINE": self.engine.currentIndex(), "BASEMAP": self.basemap.currentIndex(),
                  "TRACES": self.traces.isChecked(), "OUTPUT": "TEMPORARY_OUTPUT"}
        algorithm = QgsApplication.processingRegistry().createAlgorithmById("streetcam2panoramax:plan_route")
        context, feedback = QgsProcessingContext(), QgsProcessingFeedback()
        context.setProject(QgsProject.instance())
        task = QgsProcessingAlgRunnerTask(algorithm, params, context, feedback)
        task.executed.connect(self.finished)
        feedback.progressChanged.connect(lambda value: self.progress.setValue(int(value)))
        self.running = (task, context, feedback)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.info.setText("Calcul en cours...")
        QgsApplication.taskManager().addTask(task)

    def finished(self, ok, results):
        task, context, feedback = self.running
        self.running = None
        self.progress.setVisible(False)
        self.run_button.setEnabled(True)
        layer = context.takeResultLayer(results["OUTPUT"]) if ok and "OUTPUT" in results else None
        if layer is None:
            lines = [line for line in feedback.textLog().splitlines() if line.strip()]
            self.info.setText("Le calcul a échoué : %s" % (lines[-1] if lines else "voir le journal de QGIS"))
            return
        project = QgsProject.instance()
        first = self.layer_id is None
        if self.layer_id and project.mapLayer(self.layer_id):
            project.removeMapLayer(self.layer_id)  # remplace par le nouveau trajet
        layer.setName("Itinéraire de collecte")
        project.addMapLayer(layer, False)
        project.layerTreeRoot().insertLayer(0, layer)
        if first and self.iface is not None:
            canvas = self.iface.mapCanvas()
            extent = QgsCoordinateTransform(layer.crs(), canvas.mapSettings().destinationCrs(),
                                            project).transformBoundingBox(layer.extent())
            extent.scale(1.15)
            canvas.setExtent(extent)
        self.reload()

    def shutdown(self):
        """Dechargement du plugin : le calcul en cours ne doit pas revenir sur un panneau detruit."""
        self.pick(None)
        if self.running:
            keep_until_exit(self.running)
            task, _, feedback = self.running
            task.executed.disconnect()
            feedback.progressChanged.disconnect()
            feedback.cancel()
            task.cancel()
            self.running = None

    def save_gpx(self, path=None):
        layer = route_layer()
        if layer is None:
            return
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Enregistrer la trace",
                                                  os.path.join(os.path.expanduser("~"), "trajet_collecte.gpx"),
                                                  "Trace GPX (*.gpx)")
        if not path:
            return
        parts = [{"points": [(p.x(), p.y()) for p in feature.geometry().asPolyline()]} for feature in layer.getFeatures()]
        with open(path, "w", encoding="utf-8") as f:
            f.write(itineraire.to_gpx(SimpleNamespace(parts=parts)))
        self.info.setText("Trace enregistrée : %s" % path)

    def hideEvent(self, event):
        self.pick(None)
        super().hideEvent(event)
