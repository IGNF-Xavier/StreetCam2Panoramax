from __future__ import annotations

import os

from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction, QDockWidget


class PanoramaxGoproPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None
        self.provider = None

    def initProcessing(self):
        if self.iface is not None:  # avant les algorithmes : ils choisissent leur champ en consequence
            try:
                from .place_widget import register_field

                register_field()
            except ImportError:
                pass
        from qgis.core import QgsApplication

        from .provider import PanoramaxProvider
        from .qgis_io import migrate_old_name

        migrate_old_name()
        self.provider = PanoramaxProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)
        # les modeles ne trouvent leurs traitements (donc leurs champs de sortie) qu'une fois le fournisseur inscrit
        self.provider.refreshAlgorithms()

    def initGui(self):
        self.initProcessing()
        icon = QIcon(os.path.join(os.path.dirname(__file__), "icon.svg"))
        self.action = QAction(icon, "StreetCam2Panoramax...", self.iface.mainWindow())
        self.action.triggered.connect(self.show)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("StreetCam2Panoramax", self.action)
        self.route_action = QAction("Itinéraire vélo de collecte...", self.iface.mainWindow())
        self.route_action.triggered.connect(self.open_route)
        self.iface.addPluginToMenu("StreetCam2Panoramax", self.route_action)
        self.keys_action = QAction("Clés des services vélo...", self.iface.mainWindow())
        self.keys_action.triggered.connect(self.open_keys)
        self.iface.addPluginToMenu("StreetCam2Panoramax", self.keys_action)
        self.help_action = QAction("Documentation", self.iface.mainWindow())
        self.help_action.triggered.connect(self.open_help)
        self.iface.addPluginToMenu("StreetCam2Panoramax", self.help_action)

    def open_route(self):
        self.show_route()

    def show_route(self):
        """Ouvre le panneau sur l'onglet Itineraire."""
        from .dialog import TAB_ROUTE

        self.show()
        self.dialog.goto(TAB_ROUTE)
        if self.dialog.route_tab.running is None:
            self.dialog.route_tab.reload()

    def open_keys(self):
        from .keys_dialog import KeysDialog

        KeysDialog(self.iface.mainWindow()).exec()

    def open_help(self):
        from qgis.PyQt.QtCore import QUrl
        from qgis.PyQt.QtGui import QDesktopServices

        from .external import doc_url

        QDesktopServices.openUrl(QUrl(doc_url()))

    def unload(self):
        try:
            from .place_widget import unregister_field

            unregister_field()
        except ImportError:
            pass
        if getattr(self, "keys_action", None) is not None:
            self.iface.removePluginMenu("StreetCam2Panoramax", self.keys_action)
            self.keys_action.deleteLater()
            self.keys_action = None
        if getattr(self, "route_action", None) is not None:
            self.iface.removePluginMenu("StreetCam2Panoramax", self.route_action)
            self.route_action.deleteLater()
            self.route_action = None
        if getattr(self, "help_action", None) is not None:
            self.iface.removePluginMenu("StreetCam2Panoramax", self.help_action)
            self.help_action.deleteLater()
            self.help_action = None
        if self.provider is not None:
            from qgis.core import QgsApplication

            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
        if self.action is not None:
            self.iface.removeToolBarIcon(self.action)
            self.iface.removePluginMenu("StreetCam2Panoramax", self.action)
            self.action.deleteLater()
            self.action = None
        if self.dialog is not None:
            self.dialog.shutdown()
            self.iface.removeDockWidget(self.dialog.dock)
            self.dialog.dock.deleteLater()
            self.dialog = None

    def _make_room(self, dock):
        """A l'ouverture : les six onglets visibles sans defiler, et assez de hauteur dans une colonne deja chargee."""
        window = self.iface.mainWindow()
        if window is None or dock.isFloating():
            return
        if dock.height() < 700:
            window.resizeDocks([dock], [int(window.height() * 0.75)], Qt.Orientation.Vertical)
        tabs = self.dialog.tabs
        missing = tabs.tabBar().sizeHint().width() - tabs.width()
        if missing > 0 or dock.height() < 700:
            width = max(dock.width() + missing + 4, 480 if dock.height() < 700 else 0)
            window.resizeDocks([dock], [min(width, window.width() // 2)], Qt.Orientation.Horizontal)

    def show(self):
        from .dialog import PanoramaxDialog  # import tardif : le plugin se charge meme si un module manque

        if self.dialog is None:
            dock = QDockWidget("StreetCam2Panoramax", self.iface.mainWindow())
            dock.setObjectName("StreetCam2PanoramaxDock")
            self.dialog = PanoramaxDialog(self.iface)
            self.dialog.dock = dock
            dock.setWidget(self.dialog)
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
            QTimer.singleShot(0, lambda: self._make_room(dock))
        self.dialog.dock.show()
        self.dialog.dock.raise_()
