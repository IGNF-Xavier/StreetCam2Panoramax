"""Fenetre du plugin.

Onglets : Configuration (compte + outil d'extraction video) puis le parcours en 4 etapes
Video -> Images -> Envoi -> Mes envois. Messages dans la barre QGIS (QgsMessageBar), journal replie.
"""
from __future__ import annotations

import html
import json
import os
import re
from datetime import datetime

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsApplication, QgsProcessingAlgRunnerTask, QgsProcessingContext,
                       QgsProcessingFeedback, QgsProcessingOutputLayerDefinition, QgsProcessingUtils,
                       QgsProject, QgsSettings)
from qgis.gui import QgsCollapsibleGroupBox, QgsFileWidget, QgsMapToolEmitPoint, QgsMessageBar
from qgis.PyQt.QtCore import Qt, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices, QGuiApplication, QImageReader
from qgis.PyQt.QtWidgets import (QMainWindow, QApplication, QFileDialog, QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
                                 QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
                                 QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QTableWidget,
                                 QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget, QFrame, QScrollArea, QSplitter, QDockWidget)

from . import external, layers, qt_sharpness
from . import ui
from .help import HelpBox
from .outing import Outing
from .tags_panel import TagsPanel
from .ask import AskBar
from .calibrate import CalibratePanel, CoverageBar
from .core import __version__, calibration, lens, outing, precheck, service, tags
from .core.auth import login, login_with_token, revoke
from .core.export import frames_geojson, quality_summary, track_geojson
from .core.history import UploadHistory
from .core.panoramax_api import KNOWN_INSTANCES, PanoramaxClient, licence_for, normalize_url
from .qgis_io import QgisTokenStore, QgisTransport, history_path
from .workshop import Workshop
from .lists_dialog import load_lists
from .tasks import FuncTask, start, keep_until_exit
from .photos import layer_property, photo_layers

VISIBILITIES = [("Par défaut (compte / instance)", None), ("Moi seul", "owner-only"),
                ("Utilisateurs connectés", "logged-only"), ("Tout le monde", "anyone")]
VISIBILITY_TEXT = {value: label for label, value in VISIBILITIES if value}
SETTINGS = "streetcam2panoramax/"
TAB_CONFIG, TAB_ROUTE, TAB_VIDEO, TAB_IMAGES, TAB_SEND, TAB_UPLOADS = range(6)
OK, KO, TODO = "\u2714", "\u2718", "\u25CB"
# Traitements longs : un seul a la fois (ils ecrivent dans les dossiers d'images). Le reste tourne en parallele.
HEAVY = ("extract_video", "filter_blur", "geotag", "upload", "edit_tags")
POLL_MS = 4000
COL_STATE, COL_PROGRESS = 3, 4
CAMERA = (("Vers l'avant", 0.0), ("Vers la droite", 90.0), ("Vers l'arrière", 180.0), ("Vers la gauche", -90.0))
TRANSPORTS = ("Non renseigné", "À pied", "À vélo", "En voiture")  # meme ordre que tags.TRANSPORTS


_OPTIONS = ((r"--gpx <fichier(\.gpx)?>", "le champ « Trace GPX de secours »"), (r"--start", "l'heure de début"),
            (r"--offset-ms", "le décalage (Options avancées)"), (r"--max-dop", "« Précision GPS exigée » (Options avancées)"))


def _plain(text: str) -> str:
    """Les messages du coeur nomment les options de la ligne de commande : ici, ce sont des champs."""
    for option, field in _OPTIONS:
        text = re.sub(option, field, text)
    return text


def _brief(error: str) -> str:
    """Une erreur imprevue arrive avec toute sa pile Python : le panneau n'en montre que la derniere ligne utile."""
    if "Traceback (most recent call last)" not in error:
        return error
    lines = error.rstrip().splitlines()
    last = max((i for i, line in enumerate(lines) if line.lstrip().startswith('File "')), default=0)
    message = "\n".join(line for line in lines[last + 1:] if not line.startswith("    "))
    return (re.sub(r"^[\w.]*(Error|Exception): ", "", message.strip()) or lines[-1]) + " (détail dans le journal)"


def _state_text(state) -> str:
    """Etat d'un lot en clair (la valeur interne reste celle du coeur)."""
    state = str(state)
    if state == "sequence":
        return "Envoyée"
    if state == "pret":
        return "Prêt"
    if state.startswith("ERREURS"):
        return state.replace("ERREURS (", "").rstrip(")") + " refusée(s)"
    return state[:1].upper() + state[1:]


def _history() -> UploadHistory:
    return UploadHistory(os.path.join(QgsApplication.qgisSettingsDirPath(), "streetcam2panoramax", "uploads.json"))


def _file_widget(mode, title, flt="", settings_key=""):
    w = QgsFileWidget()
    w.setStorageMode(mode)
    w.setDialogTitle(title)
    if flt:
        w.setFilter(flt)
    w.setDefaultRoot(QgsSettings().value(SETTINGS + "dir", ""))
    if settings_key:
        w.fileChanged.connect(lambda p, k=settings_key: QgsSettings().setValue(SETTINGS + "dir", os.path.dirname(
            QgsFileWidget.splitFilePaths(p)[0] if QgsFileWidget.splitFilePaths(p) else p) if k == "file" else p))
    return w


def _load_results(context):
    """Ajoute au projet les couches produites (sans le module Processing de QGIS, qui differe entre 3 et 4)."""
    for dest, details in context.layersToLoadOnCompletion().items():
        layer = QgsProcessingUtils.mapLayerFromString(dest, context)
        if layer is None:
            continue
        if details.name:
            layer.setName(details.name)
        owned = context.temporaryLayerStore().takeMapLayer(layer)
        if owned is not None:
            (details.project or QgsProject.instance()).addMapLayer(owned)
    context.setLayersToLoadOnCompletion({})


def _next_button(text, slot):
    b = QPushButton(text)
    b.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    b.clicked.connect(slot)
    row = QHBoxLayout()
    row.addStretch(1)
    row.addWidget(b)
    return row


def _scroll(widget):
    """Un onglet reste utilisable dans un panneau etroit ou bas."""
    for form in widget.findChildren(QFormLayout):
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(widget)
    return area


def _spin(maximum, suffix, tip):
    box = QDoubleSpinBox()
    box.setRange(0, maximum)
    box.setDecimals(0)
    box.setSingleStep(50)
    box.setSuffix(suffix)
    box.setToolTip(tip)
    return box


def _grid(buttons, columns=2):
    grid = QGridLayout()
    for i, button in enumerate(buttons):
        grid.addWidget(button, i // columns, i % columns)
    return grid


_HELP = ("reglages", "itineraire", "video", "photos", "envoi", "suivi")  # dans l'ordre des onglets


def _primary(text):
    """Le bouton principal d'un bloc : un seul par bloc."""
    b = QPushButton(text)
    ui.main(b)
    return b


def _hint(text):
    lab = ui.Label(text)
    lab.setWordWrap(True)
    lab.setFont(ui.font(extra=0.0))  # explication : un cran sous les informations
    lab.setStyleSheet("color: #3f465a;")
    return lab


class _Feedback(QgsProcessingFeedback):
    """Retour d'un algorithme vers le journal de l'assistant (signaux : sans danger entre threads)."""

    info = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.last_error = ""
        self.canceled_by_user = False

    def pushInfo(self, text):
        super().pushInfo(text)
        self.info.emit(text)

    def pushWarning(self, text):
        super().pushWarning(text)
        self.info.emit("ATTENTION : " + text)

    def reportError(self, error, fatalError=False):
        super().reportError(error, fatalError)
        self.last_error = error
        self.info.emit("ERREUR : " + error)


class PanoramaxDialog(QWidget):
    """Contenu du panneau ancre a cote de la carte (le panneau lui-meme est cree par le plugin)."""

    def __init__(self, iface=None, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.dock = None
        self._sync_tool = None
        self.setWindowTitle("StreetCam2Panoramax")
        self.resize(460, 780)
        self.store = QgisTokenStore()
        self.transport = QgisTransport()
        self.history = _history()
        self._jobs = {}  # operations en cours : cle -> (tache, retour, contexte, titre)
        self._polling = False
        self._looking, self._following, self._show_pending = None, False, ""
        self.viewer = None
        self.calibrator = None
        self._card_state = None
        lists_problem = load_lists()
        self._poll_errors = 0
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(POLL_MS)
        self._poll_timer.timeout.connect(self._poll_uploads)
        self.tool = {"ready": False, "cmd": None}
        self.rows = []
        lay = QVBoxLayout(self)
        self.bar = QgsMessageBar()
        self.bar.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.bar.setMinimumHeight(52)  # deux lignes : dans un panneau etroit, une seule coupait le message
        lay.addWidget(self.bar)
        self.notice = ui.Label("")  # les messages longs, en entier (la barre les coupe)
        self.notice.setWordWrap(True)
        self.notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.notice.setStyleSheet("background:#fff3cd;color:#5f4300;border:1px solid #e0c060;border-radius:4px;padding:6px")
        self.notice.linkActivated.connect(lambda _: self.notice.hide())
        self.notice.hide()
        lay.addWidget(self.notice)
        self.ask_bar = AskBar()  # confirmations : dans le panneau, jamais dans une fenetre
        lay.addWidget(self.ask_bar)
        top = QHBoxLayout()
        top.addWidget(ui.Label("Instance :"))
        self.instance = QComboBox()
        self.instance.setEditable(True)
        for key in KNOWN_INSTANCES:
            self.instance.addItem(key)
        self.instance.setCurrentText(QgsSettings().value(SETTINGS + "instance", "ign"))
        self.instance.currentTextChanged.connect(self._instance_changed)
        top.addWidget(self.instance, 1)
        self.who = ui.Label("")
        self.who.setWordWrap(True)
        bcover = QPushButton("Couverture")
        bcover.setToolTip("Ajoute à la carte les photos publiques déjà présentes sur cette instance.")
        bcover.clicked.connect(self.do_coverage)
        top.addWidget(bcover)
        bhelp = QPushButton("Aide")
        bhelp.setToolTip("Ouvre la page du guide qui correspond à l'onglet affiché")
        bhelp.clicked.connect(self.open_help)
        top.addWidget(bhelp)
        lay.addWidget(ui.brand("StreetCam2Panoramax"))
        lay.addLayout(top)
        lay.addWidget(self.who)
        self._again, self._checked = {}, None
        self.outing = Outing(self._outing_action, self._outing_folder, self._recent_folders)
        lay.addWidget(self.outing)
        self.tabs = QTabWidget()
        self.splitter = QSplitter(Qt.Orientation.Vertical)  # etapes en haut, photo en bas
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.tabs)
        lay.addWidget(self.splitter, 1)
        for build, label, tip in ((self._tab_config, "Réglages", "Configuration : compte et outil d'extraction"),
                                  (self._tab_route, "Itinéraire", "Préparer la sortie : où passer"),
                                  (self._tab_video, "1. Vidéo", "Extraire des images d'une vidéo"),
                                  (self._tab_images, "2. Photos", "Contrôler et trier les photos"),
                                  (self._tab_send, "3. Envoi", "Envoyer sur Panoramax"),
                                  (self._tab_uploads, "4. Suivi", "Mes envois, publication")):
            page = build()
            page.layout().insertWidget(0, HelpBox(_HELP[self.tabs.count()]))
            self.tabs.setTabToolTip(self.tabs.addTab(_scroll(page), label), tip)
        ui.fit_tabs(self.tabs)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.job_row = QWidget()  # avancement du traitement long, visible depuis tous les onglets
        jl = QHBoxLayout(self.job_row)
        jl.setContentsMargins(0, 0, 0, 0)
        self.progress = QProgressBar()
        jl.addWidget(self.progress, 1)
        self.btn_cancel = QPushButton("Annuler")
        self.btn_cancel.clicked.connect(self.cancel_current)
        jl.addWidget(self.btn_cancel)
        self.job_row.setVisible(False)
        lay.addWidget(self.job_row)
        box = QgsCollapsibleGroupBox("Journal")
        box.setCollapsed(True)
        bl = QVBoxLayout(box)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(140)
        bl.addWidget(self.log_box)
        lay.addWidget(box)
        self._refresh_who()
        self.refresh_tool_status()
        # une question posee ne vaut que pour les reglages affiches : on la retire si l'un d'eux change
        for signal in (self.folder.fileChanged, self.instance.currentTextChanged, self.title.textChanged,
                       self.visibility.currentIndexChanged, self.transport_mode.currentIndexChanged,
                       self.seq_tags.textChanged, self.weather.toggled, self.skip_refused.toggled,
                       self.lens_choice.currentIndexChanged, self.tabs.currentChanged):
            signal.connect(lambda *_: self.ask_bar.dismiss())
        if lists_problem:
            self.warn(lists_problem)
        if not self.store.load(normalize_url(self.instance.currentText())):
            self.tabs.setCurrentIndex(TAB_CONFIG)  # premiere utilisation : on commence par configurer
        else:
            self.tabs.setCurrentIndex(TAB_VIDEO)
        ui.dress(self)

    # ------------------------------------------------------------ utilitaires --
    def log(self, text: str) -> None:
        self.log_box.appendPlainText(text)

    def info(self, text, level=Qgis.MessageLevel.Info, seconds=8):
        self.log(text)
        self.bar.pushMessage("", text, level, seconds)
        if self.iface and not self.isVisible():  # fenetre fermee : le message passe par la carte
            self.iface.messageBar().pushMessage("Panoramax", text, level, seconds)

    def warn(self, text):
        text = str(text)
        if len(text) <= 70 and "\n" not in text:
            self.info(text, Qgis.MessageLevel.Warning, 0)
            return
        self.log(text)
        text = _plain(text)
        self.bar.clearWidgets()
        self.notice.setText("%s<br><a href='close'>Fermer</a>" % html.escape(text).replace("\n", "<br>"))
        self.notice.show()
        if self.iface and not self.isVisible():
            self.iface.messageBar().pushMessage("Panoramax", text, Qgis.MessageLevel.Warning, 0)

    def client(self, need_token: bool = True) -> PanoramaxClient:
        url = normalize_url(self.instance.currentText())
        c = PanoramaxClient(url, transport=self.transport)
        c.token = self.store.load(url)
        if need_token and not c.token:
            raise RuntimeError("Non connecté à %s : ouvrez l'onglet « Configuration »." % url)
        return c

    def _instance_changed(self, text):
        QgsSettings().setValue(SETTINGS + "instance", text)
        self._refresh_who()
        self._poll_timer.stop()
        self.rows = []
        self.table.setRowCount(0)

    def _refresh_who(self):
        try:
            tok = self.store.load(normalize_url(self.instance.currentText()))
        except Exception:
            tok = None
        if tok:
            self.who.setText("<span style='color:#2e7d32'>%s Connecté</span>" % OK)
        else:
            self.who.setText("<span style='color:#c62828'>%s Non connecté</span> "
                             "(onglet Configuration)" % KO)
        if hasattr(self, "conn_label"):
            self.conn_label.setText("<span style='color:%s'>%s %s</span>" % (
                ("#2e7d32", OK, "Connecté à %s" % normalize_url(self.instance.currentText())) if tok
                else ("#c62828", KO, "Non connecté")))

    def _tab_changed(self, i):
        self.refresh_outing()
        if i == TAB_IMAGES:
            self.refresh_send_summary()  # dont les cartes de l'onglet
        if i == TAB_SEND:
            self.refresh_send_summary()
            self.auto_sharpness()
        elif i == TAB_UPLOADS and self.store.load(normalize_url(self.instance.currentText())):
            self.refresh_uploads()

    def goto(self, tab):
        self.tabs.setCurrentIndex(tab)

    def open_help(self):
        """Ouvre la page du guide qui correspond a l'onglet affiche."""
        page, anchor = {TAB_CONFIG: ("installation/", ""), TAB_VIDEO: ("guide/assistant/", "vidéo"),
                        TAB_ROUTE: ("guide/itineraire/", ""),
                        TAB_IMAGES: ("guide/assistant/", "photos"), TAB_SEND: ("guide/assistant/", "envoi"),
                        TAB_UPLOADS: ("guide/envois/", "")}.get(self.tabs.currentIndex(), ("", ""))
        QDesktopServices.openUrl(QUrl(external.doc_url(page, anchor)))

    def run_task(self, title, func, on_done, on_claim=None):
        if "task" in self._jobs:
            self.bar.pushMessage("", "Une opération est déjà en cours.", Qgis.MessageLevel.Info, 4)
            return None

        def done(result, error):
            self._jobs.pop("task", None)
            if error is not None:
                self.warn("%s : %s" % (title.replace("Panoramax : ", ""), error))
                return
            on_done(result)

        task = FuncTask(title, func, done, on_message=self.log)
        if on_claim:
            task.claim.connect(on_claim)
        self._jobs["task"] = (task, None, None, title)
        return start(task)

    def reject(self):
        """Fermer le panneau n'interrompt rien : les traitements continuent dans QGIS."""
        if "job" in self._jobs and self.iface:
            self.iface.messageBar().pushMessage(
                "Panoramax", "%s : continue en arrière-plan. Rouvrez la fenêtre pour suivre ou annuler."
                % self._jobs["job"][3], Qgis.MessageLevel.Info, 8)
        (self.dock or self).close()

    def shutdown(self):
        """Dechargement du plugin : tout arreter."""
        self._poll_timer.stop()
        self.route_tab.shutdown()
        if self.calibrator is not None:
            self.calibrator.shutdown()
            dock = self.calibrator.dock
            self.calibrator.deleteLater()
            self.calibrator = None
            if dock is not None:
                self.iface.removeDockWidget(dock)
                dock.deleteLater()
        if self.viewer is not None:
            dock = self.viewer.dock
            self.viewer.shutdown()
            self.viewer.deleteLater()
            self.viewer = None
            if dock is not None:
                self.iface.removeDockWidget(dock)
                dock.deleteLater()
        for task, feedback, context, _ in list(self._jobs.values()):
            keep_until_exit(task, feedback, context)
            if feedback is not None:
                feedback.canceled_by_user = True
                feedback.cancel()
            task.cancel()

    def sink(self, name, group=None):
        """Sortie couche chargee dans le projet a la fin (comme la boite a outils de Processing)."""
        d = QgsProcessingOutputLayerDefinition("TEMPORARY_OUTPUT")
        d.destinationProject = QgsProject.instance()
        d.destinationName = name
        return d

    def ask_track(self, error, retry):
        """La video n'a pas de GPS exploitable : demande, sous les champs, une trace ou l'heure de debut."""
        if "--start" in error:  # la video ne dit pas quand elle a commence
            self.ask_text.setText("La vidéo ne dit pas quand elle a commencé. Heure de début en UTC :")
            self.ask_start.show()
            self.ask_button.setText("Relancer avec cette heure")
        elif "--gpx" in error and not self.gpx.filePath().strip():
            self.ask_text.setText("Il manque une position GPS. Une trace du même trajet suffit (GPX du téléphone "
                                  "ou d'une montre, FIT d'une caméra Garmin).")
            self.ask_start.hide()
            self.ask_button.setText("Choisir une trace et relancer…")
        else:
            return
        self._ask_retry = retry
        self.notice.hide()  # la demande dit quoi faire ; le detail reste dans le compte rendu et le journal
        self.ask_box.show()

    def _answer_ask(self):
        if not self.ask_start.isHidden():
            if not self.ask_start.text().strip():
                return
            self.start_utc = self.ask_start.text().strip()
        else:
            path = QFileDialog.getOpenFileName(self, "Trace du trajet", "", "Traces (*.gpx *.GPX *.fit *.FIT)")[0]
            if not path:
                return
            self.gpx.setFilePath(path)
        self.ask_box.hide()
        self._ask_retry()

    def _background(self, key, name, params, title, on_done):
        """Calcul silencieux ; s'il tourne deja, seule la derniere demande est relancee ensuite."""
        if key in self._jobs:
            self._again[key] = (name, params, title, on_done)
        else:
            self.run_alg(name, params, title, on_done, load=False, key=key)

    # -- sortie en cours -------------------------------------------------------
    def _outing_source(self):
        """Sortie a suivre : le dossier choisi, sinon celui du lot selectionne, sinon le dernier utilise."""
        current = self.folder.filePath().strip() if hasattr(self, "folder") else ""
        if current:
            return current if os.path.isdir(current) else ""
        row = self.table.currentRow() if hasattr(self, "table") else -1
        chosen = self.rows[row].get("dossier") if 0 <= row < len(getattr(self, "rows", [])) else ""
        last = QgsSettings().value(SETTINGS + "dernier_dossier", "", type=str)
        return next((d for d in [chosen, last] + self._recent_folders() if d and os.path.isdir(d)), "")

    # -- la campagne regardee : la derniere choisie, dossier ou ligne du suivi, et tout la suit --
    def look_at_lot(self, row_number, _column=0):
        """Clic sur une ligne du suivi (meme deja selectionnee) : tableau de bord et photos suivent."""
        if not 0 <= row_number < len(self.rows):
            return
        row = self.rows[row_number]
        self._looking = row
        folder = row["dossier"] if row["dossier"] and os.path.isdir(row["dossier"]) else ""
        if folder and folder != self.folder.filePath().strip():
            self._following = True
            self._outing_folder(folder)
            self._following = False
        self.refresh_outing()
        if self._viewer_open() and row["sequences"]:
            self.do_show_sequence()

    def _viewer_open(self):
        shown = None if self.viewer is None else (self.viewer.dock or self.viewer)
        return shown is not None and not shown.isHidden()

    def _lot_status(self, row):
        """Campagne sans dossier sur ce poste : ce que le serveur en sait."""
        public = row["visibilite"] == "anyone"
        sent = not str(row["etat"]).startswith(("envoi", "absent", "supprime"))
        return {"folder": row["titre"] or row["id"][:8], "action": "uploads",
                "button": "Voir les photos publi\u00e9es" if public else "Relire et publier",
                "steps": [["Envoy\u00e9e", "%s photo(s)" % row["images"], sent],
                          ["Publi\u00e9e", VISIBILITY_TEXT.get(row["visibilite"], "visibilit\u00e9 inconnue"), public]]}

    def _show_lot(self, upload):
        """Selectionne le lot dans le suivi et montre ses photos (des que la liste est lue)."""
        number = next((i for i, r in enumerate(self.rows) if r["id"] == upload), None)
        if number is None:
            self._show_pending = upload
            return
        self._show_pending = ""
        self.table.selectRow(number)
        self.do_show_sequence()

    def refresh_outing(self):
        if not hasattr(self, "outing"):
            return
        row = self._looking
        if row and not (row["dossier"] and os.path.isdir(row["dossier"])):
            self.outing.show_status(self._lot_status(row))
            return
        folder = self._outing_source()
        if not folder:
            self.outing.hide()
            return

        def done(res, ctx):
            status = json.loads(res["RESULT"])
            looking = self._looking
            if status["folder"] == self._outing_source() and not (looking and not looking["dossier"]):
                self.outing.show_status(status)

        self._background("outing", "outing_status",
                         {"FOLDER": folder, "INSTANCE": self.instance.currentText().strip()}, "Sortie", done)

    def _outing_action(self, action):
        if action == "uploads":  # « Voir les photos » : la campagne affichee, sur la carte et dans la vue Photos
            upload = self._looking["id"] if self._looking else ""
            if not upload:
                lot = outing.lot_of(self._outing_source(), UploadHistory(history_path()).all(
                    normalize_url(self.instance.currentText())))
                upload = (lot or {}).get("upload_set_id", "")
            self.goto(TAB_UPLOADS)
            if upload:
                self._show_lot(upload)
            return
        if not self.folder.filePath().strip() and self._outing_source():
            self._outing_folder(self._outing_source())  # la sortie affichee devient celle des onglets
        self.goto({"video": TAB_VIDEO, "photos": TAB_IMAGES, "send": TAB_SEND, "uploads": TAB_UPLOADS}[action])

    def _outing_folder(self, folder):
        self.title.clear()
        self.folder.setFilePath(folder)

    def _recent_folders(self):
        folders = []
        for entry in reversed(UploadHistory(history_path()).all()):
            d = entry.get("folder") or ""
            if d not in folders and os.path.isdir(d):
                folders.append(d)
        return folders[:8]

    def run_alg(self, name, params, title, on_done=None, load=True, on_error=None, key=None):
        """Lance `streetcam2panoramax:<name>` en arriere-plan (QgsProcessingAlgRunnerTask), sans bloquer la fenetre."""
        key = key or ("job" if name in HEAVY else name)
        if key in self._jobs:
            self.bar.pushMessage("", "%s : déjà en cours, patientez." % self._jobs[key][3], Qgis.MessageLevel.Info, 4)
            return None
        alg = QgsApplication.processingRegistry().algorithmById("streetcam2panoramax:" + name)
        if alg is None:
            self.warn("Algorithme introuvable : streetcam2panoramax:%s (fournisseur Processing non chargé)." % name)
            return None
        context = QgsProcessingContext()
        context.setProject(QgsProject.instance())
        feedback = _Feedback()
        feedback.info.connect(self.log)
        task = QgsProcessingAlgRunnerTask(alg, params, context, feedback)

        def finished(ok, results):
            self._jobs.pop(key, None)
            again = self._again.pop(key, None)
            if again:
                self._background(key, *again)
            if name not in ("outing_status", "check_upload", "calibration_status"):
                self.refresh_outing()
            if key == "job":
                self.job_row.setVisible(False)
                self._busy_hook(False)
            if feedback.canceled_by_user and not ok:
                self.info("%s : annulé." % title, Qgis.MessageLevel.Info, 5)
                return
            if not ok:
                self.warn("%s : %s" % (title, _brief(feedback.last_error) or "échec (voir le journal)."))
                if on_error:
                    on_error(feedback.last_error or "")
                return
            if load:
                try:
                    _load_results(context)
                except Exception as e:  # le chargement des couches ne doit pas masquer le resultat
                    self.log("Chargement des couches : %s" % e)
            if on_done:
                on_done(results, context)

        task.executed.connect(finished)
        self._jobs[key] = (task, feedback, context, title)  # references : sans elles Python detruit la tache
        if key == "job":
            self.notice.hide()  # l'erreur d'un essai precedent ne doit pas rester au-dessus du suivant
            self.progress.setValue(0)
            self.progress.setFormat("%s : %%p %%" % title)
            feedback.progressChanged.connect(lambda v: self.progress.setValue(int(v)))
            self.job_row.setVisible(True)
            self._busy_hook(True)
        QgsApplication.taskManager().addTask(task)
        return task

    def _busy_hook(self, running):
        """Pendant un traitement long, seuls les boutons qui en lanceraient un autre sont grises."""
        self.btn_extract.setEnabled((not running) and bool(self.tool.get("ready")))
        self.btn_blur.setEnabled((not running) and qt_sharpness.available())
        self.btn_tag.setEnabled(not running)
        self.btn_upload.setEnabled(not running)

    def cancel_current(self):
        if "job" in self._jobs:
            task, feedback, _, _ = self._jobs["job"]
            feedback.canceled_by_user = True
            feedback.cancel()
            task.cancel()

    # ------------------------------------------------------------ configuration --
    def _tab_config(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        # -- compte
        acc = QgsCollapsibleGroupBox("Compte Panoramax")
        al = QVBoxLayout(acc)
        al.addWidget(_hint("Le navigateur s'ouvre pour valider la connexion à l'instance choisie en haut de la fenêtre. "
                           "Le jeton est rangé dans le gestionnaire d'authentification de QGIS (chiffré par le mot de passe maître)."))
        self.conn_label = ui.Label(self.who.text() if hasattr(self, "who") else "")
        al.addWidget(self.conn_label)
        b = QPushButton("Se connecter (ouvre le navigateur)")
        b.clicked.connect(self.do_login)
        al.addWidget(b)
        b2 = QPushButton("Coller un jeton...")
        b2.clicked.connect(self.do_paste_token)
        b3 = QPushButton("Se déconnecter")
        b3.clicked.connect(self.do_logout)
        al.addLayout(_grid((b2, b3)))
        lay.addWidget(acc)
        # -- outil video
        tool = QgsCollapsibleGroupBox("Extraction des images d'une vidéo : outil externe")
        tl = QVBoxLayout(tool)
        tl.addWidget(_hint(
            "L'extraction demande un décodeur vidéo, interdit dans un plugin QGIS : elle est confiée à l'outil "
            "<i>streetcam2panoramax</i>, à installer une fois dans un Python du système (pas celui de QGIS). "
            "Le plugin le lance ensuite tout seul, en arrière-plan. Pas de vidéo ? Cette partie est facultative."))
        grid = QGridLayout()
        self.steps = []
        for i in range(3):
            icon, text, btn = ui.Label(TODO), ui.Label(""), QPushButton("")
            icon.setFixedWidth(18)
            text.setWordWrap(True)
            text.setTextFormat(Qt.TextFormat.RichText)
            btn.setVisible(False)
            grid.addWidget(icon, i, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(text, i, 1)
            grid.addWidget(btn, i, 2)
            self.steps.append((icon, text, btn))
        grid.setColumnStretch(1, 1)
        tl.addLayout(grid)
        form = QFormLayout()
        self.python = QLineEdit(QgsSettings().value(SETTINGS + "python", ""))
        self.python.setPlaceholderText("automatique (python, py -3, python3)")
        self.python.setToolTip("Chemin ou commande de votre Python, ex. C:\\Python312\\python.exe")
        form.addRow("Python à utiliser :", self.python)
        self.source = _file_widget(QgsFileWidget.StorageMode.GetDirectory, "Dossier de l'outil streetcam2panoramax")
        self.source.setFilePath(QgsSettings().value(SETTINGS + "tool_source", ""))
        self.source.setToolTip("Dossier contenant pyproject.toml. Vide : l'outil est installé depuis la release GitHub du projet.")
        form.addRow("Dossier source de l'outil :", self.source)
        tl.addLayout(form)
        rb = QHBoxLayout()
        bchk = QPushButton("Vérifier l'installation")
        bchk.clicked.connect(lambda: self.refresh_tool_status(save=True, notify=True))
        rb.addWidget(bchk)
        self.tool_summary = ui.Label("")
        rb.addWidget(self.tool_summary, 1)
        tl.addLayout(rb)
        self.tool_box = tool
        lay.addWidget(tool)
        lay.addStretch(1)
        lay.addLayout(_next_button("Commencer : 1. Vidéo \u2192", lambda: self.goto(TAB_VIDEO)))
        return w

    def _copy(self, text):
        QGuiApplication.clipboard().setText(text)
        self.bar.pushMessage("", "Commande copiée : collez-la dans un terminal (PowerShell).", Qgis.MessageLevel.Info, 5)

    def refresh_tool_status(self, save=False, notify=False):
        """Diagnostic en arriere-plan de l'outil externe, affiche etape par etape avec l'action a faire."""
        if save:
            QgsSettings().setValue(SETTINGS + "python", self.python.text().strip())
            QgsSettings().setValue(SETTINGS + "tool_source", self.source.filePath())
        cfg = self.python.text().strip()
        self.tool_summary.setText("Vérification...")

        def work(task):
            return external.diagnose(cfg)

        def done(result, error):
            self._tool_done(result, error, notify)

        task = FuncTask("Panoramax : vérification de l'outil", work, done)
        start(task)

    def _tool_done(self, diag, error, notify):
        if error is not None or diag is None:
            self.tool_summary.setText("Vérification impossible : %s" % error)
            return
        self.tool = diag
        info, cmd = diag["info"], diag["cmd"] or "python"
        source = self.source.filePath().strip()
        target = '"%s[extract]"' % source if source else '"%s"' % external.install_target()
        pip = "%s -m pip install --upgrade %s" % (cmd, target)
        steps = []
        if not info:
            steps.append((KO, "<b>Python non trouvé.</b> Installez Python 3.10 ou plus (cochez « Add python.exe to PATH »), "
                              "ou indiquez son chemin ci-dessus.", "Ouvrir python.org",
                          lambda: QDesktopServices.openUrl(QUrl(external.PYTHON_URL))))
            steps += [(TODO, "Outil streetcam2panoramax", None, None), (TODO, "Décodeur vidéo (PyAV) et Pillow", None, None)]
        else:
            v = ".".join(str(x) for x in info["python"])
            if diag["python_ok"]:
                steps.append((OK, "Python %s détecté (%s)" % (v, cmd), None, None))
            else:
                steps.append((KO, "Python %s trop ancien : il faut 3.10 ou plus." % v, "Ouvrir python.org",
                              lambda: QDesktopServices.openUrl(QUrl(external.PYTHON_URL))))
            found = info.get("streetcam2panoramax_cli")
            if found and found != __version__:
                # la commande est trop longue pour le panneau : elle n'est que copiee
                steps.append((KO, "<b>Outil %s</b>, extension %s : mettez l'outil à jour (commande à coller dans un "
                                  "terminal)." % (found, __version__), "Copier la commande", lambda p=pip: self._copy(p)))
            elif found:
                steps.append((OK, "Outil streetcam2panoramax %s" % found, None, None))
            else:
                steps.append((KO, "<b>Outil streetcam2panoramax non installé.</b> Dans un terminal :<br><code>%s</code>" % pip,
                              "Copier la commande", lambda p=pip: self._copy(p)))
            if info.get("av") and info.get("PIL"):
                steps.append((OK, "Décodeur vidéo (PyAV %s) et Pillow %s" % (info["av"], info["PIL"]), None, None))
            elif info.get("streetcam2panoramax_cli"):
                steps.append((KO, "<b>PyAV / Pillow manquants.</b> Dans un terminal :<br><code>%s</code>" % pip,
                              "Copier la commande", lambda p=pip: self._copy(p)))
            else:
                steps.append((TODO, "Décodeur vidéo (PyAV) et Pillow : installés avec l'étape précédente", None, None))
        # tout est pret : le detail se replie, l'onglet tient sans defiler
        ready = all(step[0] == OK for step in steps)
        self.tool_box.setTitle("Extraction des images d'une vidéo : " + ("outil prêt" if ready else "outil externe"))
        if not notify:
            self.tool_box.setCollapsed(ready)
        for (icon, text, btn), (mark, msg, label, action) in zip(self.steps, steps):
            icon.setText(mark)
            icon.setStyleSheet({OK: "color:#2e7d32", KO: "color:#c62828"}.get(mark, "color:#3f465a"))
            text.setText(msg)
            try:
                btn.clicked.disconnect()
            except TypeError:
                pass
            btn.setVisible(bool(label))
            if label:
                btn.setText(label)
                btn.clicked.connect(action)
        ready = diag["ready"]
        self.tool_summary.setText("<span style='color:%s'>%s</span>" % (
            "#2e7d32" if ready else "#c62828", "Prêt : l'extraction vidéo est disponible." if ready
            else "Non prêt : l'extraction vidéo est indisponible (le reste du plugin fonctionne)."))
        self.btn_extract.setEnabled(ready and "job" not in self._jobs)
        found = (info or {}).get("streetcam2panoramax_cli")
        outdated = ready and found != __version__  # l'extraction reste possible
        self.video_state.setText(
            "<span style='color:#c62828'>%s Outil d'extraction non configuré</span> \u2014 voir l'onglet "
            "Configuration." % KO if not ready else
            "<span style='color:#8a6100'>Outil d'extraction %s, extension %s : mise à jour conseillée (onglet "
            "Configuration).</span>" % (found, __version__) if outdated else "")
        self.btn_setup.setVisible(not ready or outdated)
        if notify:
            self.info("Outil d'extraction : %s" % ("pret." if ready else "installation incomplete (voir Configuration)."),
                      Qgis.MessageLevel.Success if ready else Qgis.MessageLevel.Warning, 5)

    # --------------------------------------------------------------- connexion --
    def do_login(self):
        inst = self.instance.currentText().strip()
        self.run_alg("login", {"INSTANCE": inst}, "Connexion",
                     lambda res, ctx: (self.info("Connecté en tant que %s." % res.get("USER", "?"), Qgis.MessageLevel.Success),
                                       self._refresh_who()), load=False)

    def do_paste_token(self):
        text, ok = QInputDialog.getText(self, "Jeton Panoramax", "Collez votre jeton (profil > jetons) :")
        if not ok or not text.strip():
            return
        client = self.client(need_token=False)

        def work(task):
            mem = _MemoryStore()
            user = login_with_token(client, mem, text)
            return user, mem.token

        def done(result):
            user, token = result
            self.store.save(client.base_url, token, user=user.get("name", ""))
            self.info("Connecté en tant que %s." % user.get("name", "?"), Qgis.MessageLevel.Success)
            self._refresh_who()

        self.run_task("Panoramax : vérification du jeton", work, done)

    def do_logout(self):
        url = normalize_url(self.instance.currentText())
        token = self.store.load(url)

        def done(revoked):
            self.store.delete(url)
            self._refresh_who()
            if revoked:
                self.info("Déconnecté : le jeton est révoqué sur le serveur.", Qgis.MessageLevel.Success, 6)
            else:
                self.warn("Jeton local supprimé. Le serveur ne l'a pas révoqué : retirez-le depuis votre profil.")

        if not token:
            return done(False)
        client = PanoramaxClient(url, transport=QgisTransport())
        self.run_task("Panoramax : révocation du jeton", lambda *_: revoke(client, token), done)

    # ------------------------------------------------------------------- video --
    def _tab_route(self):
        from .route_editor import RouteTab

        self.route_tab = RouteTab(self.iface)
        return self.route_tab

    def _tab_video(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        intro = _hint("Extrait des images géolocalisées le long du trajet.")
        intro.setToolTip("Une image tous les N mètres. Le GPS de la caméra est utilisé ; à défaut, une trace GPX "
                         "(téléphone).")
        lay.addWidget(intro)
        self.video_state = ui.Label("")
        self.video_state.setWordWrap(True)
        lay.addWidget(self.video_state)
        self.btn_setup = QPushButton("Configurer l'outil d'extraction...")
        self.btn_setup.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.btn_setup.clicked.connect(lambda: self.goto(TAB_CONFIG))
        lay.addWidget(self.btn_setup)
        form = QFormLayout()
        self.video = _file_widget(QgsFileWidget.StorageMode.GetMultipleFiles, "Vidéos", "Vidéos (*.mp4 *.MP4 *.mov *.MOV *.glv *.GLV *.insv *.INSV *.360)", "file")
        self.video.fileChanged.connect(self._videos_changed)
        form.addRow("Vidéo(s) :", self.video)
        self.gpx = _file_widget(QgsFileWidget.StorageMode.GetFile, "Trace GPX ou FIT", "Traces (*.gpx *.GPX *.fit *.FIT)", "file")
        self.gpx.lineEdit().setPlaceholderText("facultatif : si la vidéo n'a pas de GPS exploitable")
        form.addRow("Trace GPX de secours :", self.gpx)
        self.start_utc = ""  # demande seulement si la video ne donne pas son heure
        self.video.fileChanged.connect(lambda _: setattr(self, "start_utc", ""))
        self.out_dir = _file_widget(QgsFileWidget.StorageMode.GetDirectory, "Dossier de sortie des images")
        form.addRow("Dossier de sortie :", self.out_dir)
        self.every = QDoubleSpinBox()
        self.every.setRange(1, 100)
        self.every.setValue(5)
        self.every.setSuffix(" m")
        self.every.setToolTip("Distance entre deux images le long du trajet.")
        form.addRow("Une image tous les :", self.every)
        self.camera = QComboBox()
        for label, _ in CAMERA:
            self.camera.addItem(label)
        self.camera.setToolTip("Où regarde la caméra par rapport au sens de déplacement : corrige le cap écrit "
                               "dans les images.")
        form.addRow("Caméra tournée :", self.camera)
        privacy = "Aucune image n'est extraite sur cette distance (pour ne pas montrer votre domicile)."
        self.trim_start = _spin(20000, " m", privacy)
        form.addRow("Couper au départ :", self.trim_start)
        self.trim_end = _spin(20000, " m", privacy)
        form.addRow("Couper à l'arrivée :", self.trim_end)
        for key, box in (("trim_start", self.trim_start), ("trim_end", self.trim_end)):
            box.setValue(float(QgsSettings().value(SETTINGS + key, 0)))
            box.valueChanged.connect(lambda v, k=key: QgsSettings().setValue(SETTINGS + k, v))
        adv = QgsCollapsibleGroupBox("Options avancées")
        adv.setCollapsed(True)
        af = QFormLayout(adv)
        self.offset_ms = QDoubleSpinBox()
        self.offset_ms.setRange(-86400000, 86400000)
        self.offset_ms.setSuffix(" ms")
        self.offset_ms.setToolTip("Décale la trace par rapport à la vidéo (positif = plus tard).")
        af.addRow("Décalage trace/video :", self.offset_ms)
        self.max_dop = QDoubleSpinBox()
        self.max_dop.setRange(1, 50)
        self.max_dop.setValue(5)
        self.max_dop.setToolTip("DOP maximal des points GPS. Relevez-le si la vidéo est refusée pour imprécision "
                                "(les positions seront moins justes).")
        af.addRow("Précision GPS exigée (DOP) :", self.max_dop)
        self.blur_on = QCheckBox("Écarter les images floues après extraction")
        self.blur_on.setChecked(True)
        af.addRow("", self.blur_on)
        self.make = QLineEdit(QgsSettings().value(SETTINGS + "make", ""))
        self.make.setPlaceholderText("GoPro : reconnue automatiquement")
        af.addRow("Marque de la caméra :", self.make)
        self.model = QLineEdit(QgsSettings().value(SETTINGS + "model", ""))
        self.model.setPlaceholderText("ex. Theta X, VIRB 360, X5")
        af.addRow("Modèle :", self.model)
        lay.addLayout(form)
        lay.addWidget(adv)
        self.ask_box = QFrame()
        self.ask_box.setObjectName("demande")
        self.ask_box.setStyleSheet("#demande{background:#fff3cd;border:1px solid #e0c060;border-radius:4px}"
                                   "#demande QLabel{color:#5f4300}")
        al = QVBoxLayout(self.ask_box)
        self.ask_text = ui.Label("")
        self.ask_text.setWordWrap(True)
        al.addWidget(self.ask_text)
        self.ask_start = QLineEdit()
        self.ask_start.setPlaceholderText("2026-12-03T08:00:00Z")
        al.addWidget(self.ask_start)
        self.ask_button = QPushButton("")
        self.ask_button.clicked.connect(lambda _: self._answer_ask())
        al.addWidget(self.ask_button)
        self.ask_box.hide()
        self.video.fileChanged.connect(lambda _: self.ask_box.hide())
        lay.addWidget(self.ask_box)
        rb = QHBoxLayout()
        b = QPushButton("Vérifier le GPS")
        b.setToolTip("Lit le GPS de la vidéo et affiche la trace dans QGIS, sans l'outil externe.")
        b.clicked.connect(self.do_inspect)
        rb.addWidget(b)
        self.btn_extract = QPushButton("Extraire les images")
        self.btn_extract.setEnabled(False)
        self.btn_extract.clicked.connect(self.do_extract)
        rb.addWidget(self.btn_extract)
        lay.addLayout(rb)
        self.video_report = QPlainTextEdit()
        self.video_report.setReadOnly(True)
        self.video_report.setPlaceholderText("Le compte rendu du GPS et de l'extraction s'affiche ici.")
        self.video_report.setMinimumHeight(90)
        self.video_report.setVisible(False)  # montre des qu'il y a un compte rendu
        self.video_report.textChanged.connect(
            lambda: self.video_report.setVisible(bool(self.video_report.toPlainText())))
        lay.addWidget(self.video_report, 1)
        lay.addStretch(0)
        lay.addLayout(_next_button("Déjà des images ? 2. Photos \u2192", lambda: self.goto(TAB_IMAGES)))
        return w

    def _videos(self):
        return QgsFileWidget.splitFilePaths(self.video.filePath())

    def _videos_changed(self, _):
        vids = self._videos()
        if vids and not self.out_dir.filePath():
            self.out_dir.setFilePath(os.path.splitext(vids[0])[0] + "_images")

    def do_extract(self):
        videos, out = self._videos(), self.out_dir.filePath().strip()
        if not videos or not out:
            self.warn("Choisissez la ou les vidéos et le dossier de sortie.")
            return
        if not self.tool.get("ready"):
            self.warn("L'outil d'extraction n'est pas prêt : onglet Configuration.")
            self.goto(TAB_CONFIG)
            return
        params = {"VIDEOS": videos, "GPX": self.gpx.filePath().strip() or None, "EVERY": self.every.value(),
                  "OFFSET_MS": self.offset_ms.value(), "BLUR_FILTER": self.blur_on.isChecked(),
                  "PYTHON": self.python.text().strip(), "OUTPUT_FOLDER": out,
                  "HEADING_OFFSET": CAMERA[self.camera.currentIndex()][1], "MAX_DOP": self.max_dop.value(),
                  "START": self.start_utc, "TRIM_START": self.trim_start.value(), "TRIM_END": self.trim_end.value(),
                  "MAKE": self.make.text().strip(), "MODEL": self.model.text().strip(),
                  "IMAGES": self.sink("Images (%s)" % os.path.basename(os.path.normpath(out)))}
        QgsSettings().setValue(SETTINGS + "make", self.make.text().strip())
        QgsSettings().setValue(SETTINGS + "model", self.model.text().strip())

        def done(res, ctx):
            self.folder.setFilePath(out)
            if not self.title.text():
                self.title.setText(os.path.basename(os.path.normpath(out)))
            for lyr in QgsProject.instance().mapLayersByName("Images (%s)" % os.path.basename(os.path.normpath(out))):
                self._show_layer(lyr, out)
            self.info("Extraction terminée : %d images." % res.get("COUNT", 0), Qgis.MessageLevel.Success)
            if self.tabs.currentIndex() == TAB_VIDEO:  # ne pas deplacer quelqu'un parti sur un autre onglet
                self.goto(TAB_IMAGES)

        if self.run_alg("extract_video", params, "Extraction", done,
                        on_error=lambda e: self.ask_track(e, self.do_extract)) is None:
            return
        self.video_report.clear()
        self.ask_box.hide()
        self.bar.pushMessage("", "Extraction lancée, QGIS reste utilisable.", Qgis.MessageLevel.Info, 5)
        self._jobs["job"][1].info.connect(lambda line: self.video_report.appendPlainText(_plain(line)))

    def do_inspect(self):
        videos = self._videos()
        if not videos:
            self.warn("Choisissez d'abord une vidéo.")
            return
        gpx = self.gpx.filePath().strip() or None
        self.video_report.clear()
        self.ask_box.hide()

        def done(res, ctx):
            self.video_report.setPlainText(_plain(res.get("REPORT", "")))
            self.bar.pushMessage("", "GPS vérifie : trace ajoutée à la carte.", Qgis.MessageLevel.Success, 5)
            if self.iface:
                self.iface.mapCanvas().refreshAllLayers()

        self.run_alg("inspect_video", {"VIDEO": videos[0], "GPX": gpx, "OFFSET_MS": self.offset_ms.value(),
                                       "MAX_DOP": self.max_dop.value(), "START": self.start_utc,
                                       "TRACK": self.sink("Trace GPS (%s)" % os.path.basename(videos[0]))},
                     "Vérification du GPS", done, on_error=lambda e: self.ask_track(e, self.do_inspect))

    # ------------------------------------------------------------------ images --
    def _tab_images(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_hint("Dossier de JPEG géolocalisés (issus de l'étape Vidéo, ou déjà positionnés). "
                            "Vérifiez-les sur la carte, écartez les images floues, puis passez à l'envoi."))
        form = QFormLayout()
        self.folder = _file_widget(QgsFileWidget.StorageMode.GetDirectory, "Dossier d'images")
        self.folder.fileChanged.connect(self._folder_changed)
        form.addRow("Dossier d'images :", self.folder)
        lay.addLayout(form)
        # 1. verifier
        check, cl = self._card("Vérifier")
        see = ui.tile("Feuilleter\nles photos", "photos",
                      "Ouvre la fenêtre des photos : cliquez sur un point de la carte pour voir la photo.")
        see.clicked.connect(lambda _=False: self.open_viewer())
        on_map = ui.tile("Placer sur\nla carte", "map",
                         "Charge track.geojson et images.geojson du dossier (flèches orientées selon le cap).")
        on_map.clicked.connect(self.do_load_folder)
        self.btn_blur = ui.tile("Écarter\nles floues", "blur",
                                "Les images floues sont déplacées dans le sous-dossier _flous ; rien n'est supprimé.")
        self.btn_blur.clicked.connect(self.do_blur)
        if not qt_sharpness.available():
            self.btn_blur.setEnabled(False)
            self.btn_blur.setToolTip("Nécessite numpy (absent de cette installation de QGIS).")
        cl.addLayout(_grid((see, on_map, self.btn_blur), 3))
        lay.addWidget(check)
        # 2. caler
        card, cl = self._card("Caler les photos (facultatif, conseillé)")
        state = QFormLayout()
        self.card_height, self.card_shift = ui.Label(""), ui.Label("")
        state.addRow("Hauteur de la caméra :", self.card_height)
        state.addRow("Recalage des positions :", self.card_shift)
        cl.addLayout(state)
        self.card_bar = CoverageBar()
        cl.addWidget(self.card_bar)
        self.btn_calibrate = _primary("Caler les photos")
        self.btn_calibrate.setToolTip("Mesurer la hauteur de la caméra sur une photo et recaler les positions sur "
                                      "une vue de dessus.")
        self.btn_calibrate.clicked.connect(lambda _: self.open_calibration())
        cl.addWidget(self.btn_calibrate)
        lay.addWidget(card)
        # 3. decrire
        describe, cl = self._card("Décrire les objets (facultatif)")
        row = QHBoxLayout()
        self.card_objects = ui.Label("")
        self.card_objects.setWordWrap(True)
        row.addWidget(self.card_objects, 1)
        btag = QPushButton("Décrire")
        btag.setToolTip("Parcourir les photos, les taguer ou encadrer un objet. Les tags partent à l'envoi.")
        btag.clicked.connect(self.do_tag_photos)
        row.addWidget(btag)
        cl.addLayout(row)
        lay.addWidget(describe)
        self.btn_next_send = _primary("Préparer l'envoi \u2192")
        self.btn_next_send.clicked.connect(lambda _: self.goto(TAB_SEND))
        lay.addWidget(self.btn_next_send)
        self.send_why = _hint("")  # pourquoi le bouton annonce moins de photos que le dossier n'en contient
        self.send_why.hide()
        lay.addWidget(self.send_why)
        removal = QgsCollapsibleGroupBox("Retirer des photos de l'envoi")
        removal.setCollapsed(True)
        rl = QVBoxLayout(removal)
        rl.addWidget(_hint("Une photo à la fois : bouton « Retirer de l'envoi » sous la photo. Ou toutes celles prises près "
                           "du départ et de l'arrivée :"))
        rf = QFormLayout()
        self.cut_start = _spin(20000, " m", "Distance autour du départ")
        rf.addRow("Depuis le départ :", self.cut_start)
        self.cut_end = _spin(20000, " m", "Distance autour de l'arrivée")
        rf.addRow("Avant l'arrivée :", self.cut_end)
        rl.addLayout(rf)
        self.btn_cut = QPushButton("Retirer ces photos")
        self.btn_cut.clicked.connect(self.do_cut)
        self.btn_restore = QPushButton("Remettre les photos retirées")
        self.btn_restore.clicked.connect(lambda _=False: self.do_remove(restore=True))
        rl.addLayout(_grid((self.btn_cut, self.btn_restore)))
        lay.addWidget(removal)
        other = QgsCollapsibleGroupBox("Photos sans position : les caler sur un GPX")
        other.setCollapsed(True)
        of = QFormLayout(other)
        lab = _hint("Si vos images portent déjà leur position, ignorez ce bloc. Sinon, indiquez la trace GPX : "
                    "chaque image est rapprochée de la trace par son heure de prise de vue. Les originaux ne sont pas "
                    "modifiés : le résultat est une copie dans un nouveau dossier.")
        of.addRow(lab)
        self.tag_gpx = _file_widget(QgsFileWidget.StorageMode.GetFile, "Trace GPX ou FIT", "Traces (*.gpx *.GPX *.fit *.FIT)", "file")
        of.addRow("Trace GPX :", self.tag_gpx)
        self.tag_tz = QDoubleSpinBox()
        self.tag_tz.setRange(-12, 14)
        self.tag_tz.setSingleStep(0.5)
        self.tag_tz.setSuffix(" h")
        self.tag_tz.setValue(datetime.now().astimezone().utcoffset().total_seconds() / 3600.0)
        self.tag_tz.setToolTip("Heure de l'appareil par rapport à UTC (France : +1 en hiver, +2 en été).")
        of.addRow("Fuseau de l'heure des images :", self.tag_tz)
        self.tag_clock = QDoubleSpinBox()
        self.tag_clock.setRange(-86400, 86400)
        self.tag_clock.setSuffix(" s")
        self.tag_clock.setToolTip("Avance de l'horloge de l'appareil sur l'heure réelle (négatif = en retard).")
        of.addRow("Avance de l'horloge appareil :", self.tag_clock)
        self.tag_force = QCheckBox("Recalculer aussi les images déjà positionnées")
        of.addRow("", self.tag_force)
        self.btn_tag = QPushButton("Positionner les images (crée une copie)")
        self.btn_tag.clicked.connect(self.do_geotag)
        of.addRow("", self.btn_tag)
        lay.addWidget(other)
        background = QgsCollapsibleGroupBox("Fond de plan")
        background.setCollapsed(True)
        QVBoxLayout(background).addLayout(self._basemap_row())
        lay.addWidget(background)
        lay.addStretch(1)
        return w

    def _card(self, title):
        box = QGroupBox(title)
        return box, QVBoxLayout(box)

    def _basemap_row(self):
        """Quel fond de plan ajouter quand le projet n'en a aucun."""
        row = QHBoxLayout()
        row.addWidget(ui.Label("Fond de plan si aucun :"))
        combo = QComboBox()
        for label, key in (("Plan IGN", "plan"), ("Photos aériennes IGN", "ortho"),
                           ("CyclOSM (vélo)", "cyclosm"), ("OpenCycleMap (clé)", "opencyclemap"), ("Aucun", "")):
            combo.addItem(label, key)
        combo.setCurrentIndex(max(0, combo.findData(QgsSettings().value(layers.BASEMAP_SETTING, "plan"))))
        combo.currentIndexChanged.connect(
            lambda _, c=combo: QgsSettings().setValue(layers.BASEMAP_SETTING, c.currentData()))
        row.addWidget(combo, 1)
        return row

    # -- cartes de l'onglet « Photos » -------------------------------------------
    def refresh_cards(self):
        """Ou en sont le calage et la description, et combien de photos partiront."""
        if not hasattr(self, "card_bar"):
            return
        d = self.folder.filePath().strip()
        files = service.jpeg_files(d) if d and os.path.isdir(d) else []
        try:
            n_tagged, n_boxes = tags.summary(d, [os.path.basename(f) for f in files]) if files else (0, 0)
            self.card_objects.setText("%d cadre(s), %d photo(s)" % (n_boxes, n_tagged) if n_tagged
                                      else "Aucun objet décrit")
        except ValueError:
            self.card_objects.setText("Fichier de tags illisible")
        found = self.send_count(d)
        count = found[0] if found else len(files)
        self.btn_next_send.setText("Préparer l'envoi de %d photos \u2192" % count if count
                                   else "Préparer l'envoi \u2192")
        why = found[1] if found else ""
        self.send_why.setText("Sur %d photos, non envoyées : %s." % (len(files), why) if why else "")
        self.send_why.setVisible(bool(why))
        self.btn_calibrate.setEnabled(bool(files))
        if not files:
            self._show_calibration({})
            return
        try:
            stamp = os.path.getmtime(os.path.join(d, calibration.FILE))
        except OSError:
            stamp = 0
        state = (d, len(files), os.path.getmtime(d), stamp, self._lens_file())
        if self._card_state and self._card_state[0] == state:
            self._show_calibration(self._card_state[1])
            return

        def done(res, ctx):
            status = json.loads(res["RESULT"])
            if os.path.normpath(status["dossier"]) != os.path.normpath(d):
                return
            self._card_state = (state, status)
            if os.path.normpath(self.folder.filePath().strip()) == os.path.normpath(d):
                self._show_calibration(status)

        self._background("calage_card", "calibration_status", {"FOLDER": d, "LENS": self._lens_file()}, "Calage", done)

    def _show_calibration(self, status):
        height = status.get("hauteur", [None])[0] if status else None
        meters = status.get("metres") if status else None
        total = sum(meters.values()) if meters else 0
        done = total - meters[calibration.NON_RECALE] if meters else 0
        green, amber = "#1c6b3c", "#9a4d00"

        def paint(label, text, colour):
            label.setText("<span style='color:%s'><b>%s</b></span>" % (colour, text))

        paint(self.card_height, "%.2f m" % height if height else "à mesurer", green if height else amber)
        paint(self.card_shift, "%d m sur %d m" % (done, total) if total else "\u2013",
              green if total and done >= total else amber)
        self.card_bar.set_track(status.get("trace", []) if status else [])
        todo = any(s["etat"] == "a_faire" for s in status.get("jalons", [])) if status else True
        if done and height and not todo:
            text = "Revoir le calage"
        elif done:
            text = "Continuer le recalage"
        elif height:
            text = "Recaler les positions"
        else:
            text = "Caler les photos"
        self.btn_calibrate.setText(text)

    def send_count(self, folder):
        """(photos qui partiront, motifs d'exclusion) d'apres la derniere verification de ce dossier."""
        if not self._checked or not folder or self.folder.filePath().strip() != folder:
            return None
        state, report = self._checked
        if dict(state[-1]).get("FOLDER") != folder or state[1] != len(service.jpeg_files(folder)):
            return None
        refused = report["refused"]
        return state[1] - len(refused), precheck.describe(refused) if refused else ""

    def follow_photo(self, name, folder):
        """La fenetre des photos montre une photo : le volet Calage la suit."""
        panel = self.calibrator
        if panel is not None and folder and panel.folder and os.path.normpath(folder) == os.path.normpath(panel.folder):
            panel.follow(name)

    def open_window(self, folder="", upload="", layer=None):
        """La fenetre « Photos » (une seule) : voir, trier, publier, decrire et relire."""
        try:
            if self.viewer is None:
                self.viewer = Workshop(folder, self, self.instance.currentText().strip(), upload, self.run_alg,
                                       layer=layer, host=self)
                self._dock_viewer()
            else:
                self.viewer.instance = self.instance.currentText().strip()
                self.viewer.set_context(folder, upload, layer)
        except ValueError as e:
            self.warn("Fichier de tags illisible : %s" % e)
            return None
        self.viewer.show()  # jamais modale : la carte reste utilisable
        shown = self.viewer.dock or self.viewer
        shown.show()
        shown.raise_()
        return self.viewer

    def _dock_viewer(self):
        """Place la vue « Photos » dans un volet sous la carte, qui ne la recouvre pas."""
        window = self.iface.mainWindow() if self.iface else None
        if not isinstance(window, QMainWindow) or not hasattr(self.iface, "addDockWidget"):
            return
        viewer = self.viewer
        dock = QDockWidget(viewer.windowTitle(), window)
        dock.setObjectName("StreetCam2PanoramaxPhotos")
        viewer.setWindowFlags(Qt.WindowType.Widget)
        viewer.windowTitleChanged.connect(dock.setWindowTitle)
        viewer.dock = dock
        viewer.compact()
        dock.setWidget(viewer)
        dock.installEventFilter(viewer)
        self.iface.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        QTimer.singleShot(0, lambda: window.resizeDocks([dock], [int(window.height() * 0.45)], Qt.Orientation.Vertical))

    # -- volet « Calage » --------------------------------------------------------
    def open_calibration(self):
        """La photo et les quatre etapes, dans un volet sous la carte, qui sert de vue de dessus."""
        folder = self._folder()
        if not folder:
            self.goto(TAB_IMAGES)
            return None
        if self.calibrator is None:
            self.calibrator = CalibratePanel(self)
            window = self.iface.mainWindow() if self.iface else None
            if isinstance(window, QMainWindow) and hasattr(self.iface, "addDockWidget"):
                dock = QDockWidget("StreetCam2Panoramax : calage", window)
                dock.setObjectName("StreetCam2PanoramaxCalage")
                dock.setWidget(self.calibrator)
                self.iface.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
                if self.viewer is not None and self.viewer.dock is not None:
                    window.tabifyDockWidget(self.viewer.dock, dock)
                self.calibrator.dock = dock
                dock.visibilityChanged.connect(
                    lambda shown, panel=self.calibrator: panel.refresh() if shown else panel._stop_picking())
                QTimer.singleShot(0, lambda: window.resizeDocks([dock], [int(window.height() * 0.5)],
                                                                Qt.Orientation.Vertical))
            else:
                self.calibrator.dock = None
                self.calibrator.setWindowFlags(Qt.WindowType.Window)
                self.calibrator.resize(1100, 600)
        self.calibrator.set_folder(folder)
        shown = self.calibrator.dock or self.calibrator
        shown.show()
        shown.raise_()
        return self.calibrator

    def background(self, key, name, params, title, on_done):
        self._background(key, name, params, title, on_done)

    def lens_file(self):
        return self._lens_file()

    def goto_send(self):
        self._show_panel()
        self.goto(TAB_SEND)

    def publish_from_calibration(self):
        """Le bouton « Publier » du volet : l'envoi habituel, avec sa verification et sa confirmation."""
        self.goto_send()
        self.do_upload()

    def _show_panel(self):
        if getattr(self, "dock", None) is not None:
            self.dock.show()
            self.dock.raise_()

    def open_viewer(self, layer=None):
        """Photos d'une couche de la carte, qu'on peut ensuite parcourir en cliquant sur les points."""
        if not self.iface:
            return
        layer = layer or next(iter(photo_layers()[::-1]), None)
        if layer is None:
            self.warn("Aucune photo sur la carte : « Voir sur la carte » ou « Voir la séquence dans QGIS » d'abord.")
            return
        if self.open_window(layer_property(layer, layers.FOLDER_PROPERTY),
                            layer_property(layer, layers.UPLOAD_PROPERTY), layer):
            calage = getattr(self, "calibrator", None)
            if calage is None or not calage.isVisible():  # le calage garde son outil de carte
                self.viewer.activate_tool()

    def _show_layer(self, layer, folder=""):
        """Apres chargement de photos : fond de plan, emprise, visualiseur."""
        if folder:
            layer.setCustomProperty(layers.FOLDER_PROPERTY, folder)
        layers.style_images(layer)
        layers.ensure_basemap()
        if not self.iface:
            return
        canvas = self.iface.mapCanvas()
        box = canvas.mapSettings().layerExtentToOutputExtent(layer, layer.extent())
        box.grow(max(box.width(), box.height()) * 0.2 or 0.001)
        canvas.setExtent(box)
        canvas.refresh()
        self.open_viewer(layer)

    def _folder_changed(self, _):
        if os.path.isdir(self.folder.filePath().strip()):
            QgsSettings().setValue(SETTINGS + "dernier_dossier", self.folder.filePath().strip())
        d = self.folder.filePath().strip()
        if d and not self.title.text():
            self.title.setText(os.path.basename(os.path.normpath(d)))
        if hasattr(self, "lens_choice"):
            self.lens_choice.setCurrentIndex(0)  # autres photos : retour a l'automatique
        if not self._following:  # un dossier choisi par l'utilisateur : c'est lui qu'on regarde
            self._looking = None
            if hasattr(self, "table"):
                self.table.clearSelection()
            if d and os.path.isdir(d) and self._viewer_open():
                layer = next((l for l in photo_layers() if layer_property(l, layers.FOLDER_PROPERTY) == d
                              and not layer_property(l, layers.UPLOAD_PROPERTY)), None)
                try:  # le contenu change, sans repasser devant le volet de calage
                    self.viewer.instance = self.instance.currentText().strip()
                    self.viewer.set_context(d, "", layer)
                except ValueError as e:
                    self.warn("Fichier de tags illisible : %s" % e)
        if hasattr(self, "outing"):
            self.refresh_outing()
        if hasattr(self, "send_summary"):
            self.refresh_send_summary()  # dont les cartes de l'onglet Photos
        if getattr(self, "calibrator", None) is not None and os.path.isdir(d):
            self.calibrator.set_folder(d)

    def _folder(self):
        d = self.folder.filePath().strip()
        if not d or not os.path.isdir(d):
            self.warn("Choisissez un dossier d'images.")
            return None
        return d

    def do_load_folder(self):
        d = self._folder()
        if d:
            got = layers.load_folder(d)
            if got:
                for layer in QgsProject.instance().mapLayersByName("Images (%s)" % os.path.basename(d))[-1:]:
                    self._show_layer(layer, d)
                self.info("Couches chargées : %s." % ", ".join(got), Qgis.MessageLevel.Success, 4)
            else:
                self.warn("Pas de track.geojson / images.geojson dans ce dossier.")

    # -- retrait de photos, couverture, calage de la trace ---------------------
    def _apply_removed(self, folder):
        """Masque des couches du dossier les photos retirees (sans toucher aux fichiers de la couche)."""
        def same(path):
            return os.path.normcase(os.path.normpath(str(path)))

        for layer in QgsProject.instance().mapLayers().values():
            own = layer.customProperty(layers.FOLDER_PROPERTY, "")
            if own and same(own) == same(folder) and not layer.customProperty(layers.UPLOAD_PROPERTY):
                layers.hide_removed(layer, folder)
        if self.viewer is not None and self.viewer.has_folder and same(self.viewer.folder) == same(folder):
            self.viewer.reload_photos()

    def do_remove(self, names=(), folder=None, restore=False, start=0.0, end=0.0):
        folder = folder or self._folder()
        if not folder:
            return

        def done(res, ctx):
            self._apply_removed(folder)
            self.info("%d photo(s) %s." % (res.get("COUNT", 0), "remise(s)" if restore else
                      "retirée(s) de l'envoi (dossier _retirees)"), Qgis.MessageLevel.Success, 5)

        self.run_alg("remove_photos", {"FOLDER": folder, "FILES": ";".join(names), "RESTORE": restore,
                                       "START_M": start, "END_M": end}, "Retrait de photos", done, load=False)

    def do_cut(self):
        if not self.cut_start.value() and not self.cut_end.value():
            self.warn("Indiquez une distance depuis le départ ou avant l'arrivée.")
            return
        self.do_remove(start=self.cut_start.value(), end=self.cut_end.value())

    def do_coverage(self):
        self.run_alg("add_coverage", {"INSTANCE": self.instance.currentText().strip()}, "Couverture Panoramax",
                     lambda res, ctx: self.info("Couverture Panoramax ajoutée à la carte.", Qgis.MessageLevel.Success, 5),
                     load=False)

    def sync_source(self, layer):
        """(trace, vrai si les photos viennent d'une video) pour recaler les photos de cette couche, ou None."""
        folder = str(layer.customProperty(layers.FOLDER_PROPERTY, "") or "")
        video = not folder.endswith("_geotagues")
        trace = (self.gpx if video else self.tag_gpx).filePath().strip()
        return (trace, video) if trace and os.path.exists(trace) else None

    def start_sync(self, layer, when):
        """Attend un clic sur la carte : l'endroit ou la photo horodatee `when` a ete prise."""
        source = self.sync_source(layer)
        if not source or not self.iface:
            return
        canvas = self.iface.mapCanvas()
        self._sync_tool = QgsMapToolEmitPoint(canvas)

        def clicked(point, button=None):
            canvas.unsetMapTool(self._sync_tool)
            wgs = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(),
                                         QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance()).transform(point)
            self.apply_sync(source, when, wgs.x(), wgs.y())

        self._sync_tool.canvasClicked.connect(clicked)
        canvas.setMapTool(self._sync_tool)
        self.info("Cliquez sur la carte à l'endroit où cette photo a été prise.", Qgis.MessageLevel.Info, 0)

    def apply_sync(self, source, when, lon, lat):
        trace, video = source

        def done(res, ctx):
            offset = res["NEW_OFFSET_MS"]
            if video:  # decalage de la trace : il s'ajoute a celui deja applique dans l'heure de la photo
                self.offset_ms.setValue(offset)
                text = "Décalage trace/video réglé sur %.1f s." % (offset / 1000.0)
                again, tab = self.do_extract, TAB_VIDEO
            else:
                self.tag_clock.setValue(self.tag_clock.value() + offset / 1000.0)
                self.tag_force.setChecked(True)
                text = "Avance de l'horloge réglée sur %.0f s." % self.tag_clock.value()
                again, tab = None, TAB_IMAGES
            self.goto(tab)
            if again:
                self.ask_bar.ask(text + "\n\nRefaire l'extraction maintenant ?", [("Refaire l'extraction", again)],
                                 cancel="Plus tard")
            else:
                self.info(text + " Relancez « Positionner les images ».", Qgis.MessageLevel.Info, 0)

        self.run_alg("sync_offset", {"GPX": trace, "TIME": when, "POINT": "%f,%f [EPSG:4326]" % (lon, lat),
                                     "OFFSET_MS": self.offset_ms.value() if video else 0.0},
                     "Calage de la trace", done, load=False)

    def do_blur(self):
        d = self._folder()
        if not d:
            return
        self.run_alg("filter_blur", {"FOLDER": d, "MIN_SCORE": 80.0, "RATIO": 0.5, "DRY_RUN": False}, "Netteté",
                     lambda res, ctx: (self.info("Netteté : %d images, %d floues mises de côté (dossier _flous)."
                                                 % (res["TOTAL"], res["REJECTED"]), Qgis.MessageLevel.Info),
                                       self.refresh_send_summary()), load=False)

    def do_tag_photos(self):
        d = self._folder()
        if not d:
            return
        if not service.jpeg_files(d):
            self.warn("Aucun JPEG dans ce dossier.")
            return
        layer = next((l for l in layers.photo_layers_of(d) if not layer_property(l, layers.UPLOAD_PROPERTY)), None)
        self.open_window(d, "", layer)

    def do_geotag(self):
        d = self._folder()
        gpx = self.tag_gpx.filePath().strip()
        if not d:
            return
        if not gpx or not os.path.exists(gpx):
            self.warn("Choisissez la trace GPX associée aux images.")
            return
        d = os.path.normpath(d)
        if d.endswith("_geotagues") and os.path.isdir(d[:-len("_geotagues")]):
            d = d[:-len("_geotagues")]  # on recalcule la copie a partir des originaux
        out = d + "_geotagues"
        for old in QgsProject.instance().mapLayersByName("Images positionnées (%s)" % os.path.basename(out)):
            QgsProject.instance().removeMapLayer(old.id())
        params = {"FOLDER": d, "GPX": gpx, "TZ": self.tag_tz.value(), "CLOCK_OFFSET": self.tag_clock.value(),
                  "OVERWRITE": self.tag_force.isChecked(), "OUTPUT_FOLDER": out,
                  "IMAGES": self.sink("Images positionnées (%s)" % os.path.basename(out))}

        def done(res, ctx):
            if res.get("TAGGED", 0) or os.path.isdir(out):
                self.folder.setFilePath(out)
                for lyr in QgsProject.instance().mapLayersByName("Images positionnées (%s)" % os.path.basename(out)):
                    self._show_layer(lyr, out)
            self.info("Images positionnées : %d (hors trace : %d). Copies dans %s (originaux intacts)."
                      % (res.get("TAGGED", 0), res.get("OUTSIDE", 0), out),
                      Qgis.MessageLevel.Success if not res.get("OUTSIDE") else Qgis.MessageLevel.Warning, 0)

        self.run_alg("geotag", params, "Positionnement des images", done)

    # ------------------------------------------------------------------- envoi --
    def _tab_send(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.send_summary = ui.Label("")
        self.send_summary.setWordWrap(True)
        self.send_summary.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.send_summary)
        form = QFormLayout()
        self.title = QLineEdit()
        self.title.setPlaceholderText("nom de la séquence sur Panoramax")
        form.addRow("Titre de la séquence :", self.title)
        self.visibility = QComboBox()
        for label, _ in VISIBILITIES:
            self.visibility.addItem(label)
        self.visibility.setCurrentIndex(1)  # premier envoi : prudence
        self.visibility.setToolTip("Vous pourrez la modifier ensuite dans « Suivi ».")
        form.addRow("Visibilité :", self.visibility)
        self.transport_mode = QComboBox()
        self.transport_mode.addItems(TRANSPORTS)
        self.transport_mode.setCurrentIndex(int(QgsSettings().value(SETTINGS + "transport_mode", 0)))
        form.addRow("Mode de déplacement :", self.transport_mode)
        self.seq_tags = QPlainTextEdit()
        self.seq_tags.setPlaceholderText("facultatif, un par ligne : clé=valeur (ex. osm|highway=cycleway)")
        self.seq_tags.setMaximumHeight(50)
        form.addRow("Tags de la séquence :", self.seq_tags)
        self.weather = QCheckBox("Ajouter la météo")
        self.weather.setChecked(False)
        self.weather.setToolTip("La position et la date des photos sont envoyées à Open-Meteo.com (gratuit, usage non "
                                "commercial). Pour corriger, saisissez weather=... dans les tags de la séquence.")
        form.addRow("Météo :", self.weather)
        self.skip_refused = QCheckBox("Écarter les doublons")
        self.skip_refused.setChecked(True)
        self.skip_refused.setToolTip("Ne pas envoyer les photos que le serveur refuserait : déjà envoyées depuis cet "
                                     "ordinateur, ou trop proches de la précédente (à l'arrêt).")
        self.skip_refused.toggled.connect(lambda _: self.refresh_send_summary())
        form.addRow("Envoi :", self.skip_refused)
        lens = QVBoxLayout()  # liste puis boutons : sur une ligne, l'onglet debordait d'un panneau etroit
        self.lens_choice = QComboBox()
        self.lens_choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.lens_choice.setMinimumContentsLength(20)
        self.lens_choice.setToolTip("Automatique : réglages écrits par la GoPro, sinon objectif importé pour cet "
                                    "appareil, sinon Lensfun. Ou choisissez un objectif en réserve.")
        lens.addWidget(self.lens_choice)
        row = QHBoxLayout()
        self.btn_lens_import = QPushButton("Importer vidéo ou fichier…")
        self.btn_lens_import.setToolTip("Un cameras.json (OpenSfM / OpenDroneMap), ou une vidéo de la même caméra "
                                        "avec les mêmes réglages. L'objectif est conservé pour les fois suivantes.")
        self.btn_lens_import.clicked.connect(lambda _: self.import_lens())
        row.addWidget(self.btn_lens_import)
        self.btn_lens_forget = QPushButton("Retirer")
        self.btn_lens_forget.setToolTip("Retirer de la réserve l'objectif importé sélectionné.")
        self.btn_lens_forget.clicked.connect(lambda _: self.forget_lens())
        row.addWidget(self.btn_lens_forget)
        row.addStretch(1)
        lens.addLayout(row)
        form.addRow("Objectif :", lens)
        self.camera_height = QDoubleSpinBox()
        self.camera_height.setRange(0.0, 5.0)
        self.camera_height.setSingleStep(0.05)
        self.camera_height.setSuffix(" m")
        self.camera_height.setSpecialValueText("non renseignée")
        self.camera_height.setKeyboardTracking(False)
        self.camera_height.setToolTip("De l'objectif au sol, mesurée au mètre, caméra en place (0,5 à 5 m). Elle vaut "
                                      "pour toutes les photos du dossier et part avec elles.")
        self.camera_height.valueChanged.connect(lambda _: self.save_height())
        self._height_folder = ""
        form.addRow("Hauteur caméra :", self.camera_height)
        self._lens_stock, self._picture_size = [], None
        self.fill_lenses()
        self.lens_choice.currentIndexChanged.connect(lambda _: self.refresh_send_summary())
        self.transport_mode.currentIndexChanged.connect(lambda _: self.refresh_send_summary())
        lay.addLayout(form)
        lay.addWidget(_hint("Le flou des visages et des plaques est appliqué par le serveur. Un envoi interrompu "
                            "reprend là où il s'était arrêté."))
        self.btn_upload = QPushButton("Envoyer sur Panoramax")
        self.btn_upload.clicked.connect(self.do_upload)
        self.btn_send_blur = QPushButton("")
        self.btn_send_blur.clicked.connect(self.do_blur)
        self.btn_send_blur.hide()
        lay.addWidget(self.btn_send_blur)
        lay.addWidget(self.btn_upload)
        lay.addStretch(1)
        lay.addLayout(_next_button("4. Suivi \u2192", lambda: self.goto(TAB_UPLOADS)))
        return w

    def _size_of(self, files):
        """Dimensions de la premiere photo du dossier, ou None."""
        if not files:
            return None
        size = QImageReader(files[0]).size()
        return (size.width(), size.height()) if size.width() > 0 and size.height() > 0 else None

    def fill_lenses(self, select=""):
        """La liste des objectifs ; `select` : fichier de l'objectif a selectionner."""
        size = self._picture_size
        current = self._lens_entry()
        keep = (current["file"], current["key"]) if current else None

        def fitting(entry):
            return not size or lens.fits(entry["camera"], *size)

        rejected = lens.library_rejected()
        if rejected and rejected != getattr(self, "_rejected", None) and hasattr(self, "notice"):
            self._rejected = rejected
            self.warn("Objectif importé non utilisable : %s" % " ; ".join(rejected))
        self.lens_choice.blockSignals(True)
        self._lens_stock = sorted(lens.stock(), key=lambda e: not fitting(e))  # ceux qui conviennent d'abord
        self.lens_choice.clear()
        self.lens_choice.addItem("Automatique")
        for entry in self._lens_stock:
            camera = entry["camera"]
            text = "%s · %s" % (re.sub(r", (photo|16:9).*$", "", lens.label(camera))
                                if entry["origin"] != lens.LIBRARY else lens.label(camera),
                                lens.format_of(camera["width"], camera["height"]))
            if entry["origin"] == lens.LIBRARY:
                text += " · importé"
            elif entry["origin"] == lens.VIDEO:
                text += " Large · caméra"
            else:
                text += " · Lensfun" + (" recadré" if camera.get("manual") else "")
            if not fitting(entry):
                text += " (vos images : %s)" % lens.format_of(*size)
            self.lens_choice.addItem(text)
            index = self.lens_choice.count() - 1
            self.lens_choice.model().item(index).setEnabled(fitting(entry))
            if (select and entry["file"] == select) or (not select and keep == (entry["file"], entry["key"])
                                                       and fitting(entry)):
                self.lens_choice.setCurrentIndex(index)
        self.lens_choice.blockSignals(False)

    def _lens_entry(self):
        i = self.lens_choice.currentIndex() - 1
        return self._lens_stock[i] if i >= 0 else None

    def _lens_file(self):
        entry = self._lens_entry()
        return lens.as_file(entry) if entry else ""

    def import_lens(self, path=""):
        """Ajoute un objectif a la reserve et le selectionne. Retourne False si rien n'a ete importe."""
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, "Importer un objectif : cameras.json, ou vidéo de la même caméra",
                QgsSettings().value(SETTINGS + "dir", ""),
                "Objectif (*.json *.mp4 *.mov *.360 *.jpg *.jpeg)")
        if not path:
            return False
        try:
            added = lens.import_lens(path)
        except ValueError as e:
            self.warn(str(e))
            return False
        self._checked = None
        self.fill_lenses(select=added[0])
        self.refresh_send_summary()
        return True

    def forget_lens(self):
        entry = self._lens_entry()
        if not entry or entry["origin"] != lens.LIBRARY:
            return
        self.ask_bar.ask("Retirer « %s » des objectifs en réserve ?" % lens.label(entry["camera"]),
                         [("Retirer l'objectif", lambda: self._forget_lens(entry["file"]))])

    def _forget_lens(self, path):
        lens.forget(path)
        self._checked = None
        self.fill_lenses()
        self.refresh_send_summary()

    def _import_then_upload(self):
        if self.import_lens():
            self.do_upload()  # relire les photos avec le nouvel objectif

    def refresh_send_summary(self):
        d = self.folder.filePath().strip() if hasattr(self, "folder") else ""
        url = normalize_url(self.instance.currentText())
        lines = []
        if d and os.path.isdir(d):
            n = len(service.jpeg_files(d))
            # un chemin long doit pouvoir passer a la ligne apres chaque separateur, sinon il elargit le panneau
            shown = html.escape(d).replace("\\", "\\\u200b").replace("/", "/\u200b")
            lines.append("%s <b>%d images</b> dans %s" % (OK if n else KO, n, shown))
            blurred = self._blurred(d)
            if n and not os.path.exists(os.path.join(d, service.SHARPNESS_CSV)):
                lines.append("%s Netteté non vérifiée (étape 2, « Écarter les images floues »)." % TODO)
            elif blurred:
                lines.append("%s %d photo(s) floue(s) : bouton ci-dessous pour les mettre de côté." % (TODO, len(blurred)))
        else:
            lines.append("%s Aucun dossier d'images choisi (étape 2)." % KO)
        if d and os.path.isdir(d):
            try:
                n_tagged, n_boxes = tags.summary(d, [os.path.basename(f) for f in service.jpeg_files(d)])
                if n_tagged:
                    lines.append("%s Tags : %d photo(s), %d cadre(s)." % (OK, n_tagged, n_boxes))
            except ValueError as e:
                lines.append("%s Fichier de tags illisible : %s" % (KO, e))
        files = service.jpeg_files(d) if d and os.path.isdir(d) else []
        blurred = self._blurred(d) if files else []
        self.btn_send_blur.setText("Écarter les %d photo(s) floue(s)" % len(blurred))
        self.btn_send_blur.setToolTip("\n".join(blurred[:20]))
        self.btn_send_blur.setVisible(bool(blurred))
        if self._size_of(files) != self._picture_size:
            self._picture_size = self._size_of(files)
            self.fill_lenses()
        try:
            height, with_height = calibration.height(files)
            # le volet Calage change aussi la hauteur : relire, sauf pendant une saisie dans ce champ
            if d != self._height_folder or not self.camera_height.hasFocus():
                self._show_height(height)
                self._height_folder = d
            if with_height:
                lines.append("%s Hauteur de la caméra : %s, %d photo(s)." % (
                    OK if height else TODO, "%.2f m" % height if height else "plusieurs valeurs", with_height))
        except (OSError, ValueError) as e:
            lines.append("%s %s" % (KO, html.escape(str(e))))
        entry = self._lens_entry()
        self.btn_lens_forget.setVisible(bool(entry and entry["origin"] == lens.LIBRARY))
        report = self._report(d, files, url) if files else None
        if files and report is None:
            lines.append("%s Lecture des photos (objectif, doublons)…" % TODO)
        elif report:
            if report["refused"]:
                lines.append("%s Ne seront pas envoyées : %s." % (TODO, precheck.describe(report["refused"])))
            if "lens_error" in report:
                lines.append("%s %s" % (KO, html.escape(report["lens_error"])))
            else:
                total, known, warped = report["files"], report["known"], report["warped"]
                if warped:
                    lines.append("%s %s : photos étirées sans modèle (%d sur %d) ; importez la vidéo d'origine."
                                 % (TODO, " / ".join(report["warped_reasons"]), warped, total))
                if report.get("refused_lens"):
                    lines.append("%s Objectif refusé : %s." % (KO, html.escape(report["refused_lens"])))
                if entry and not report["chosen"]:
                    lines.append("%s L'objectif choisi ne convient pas à ces photos (autres proportions)." % KO)
                if known:
                    lines.append("%s Objectif : %s" % (OK if known == total else TODO, html.escape(report["lens"])))
                elif warped < total:
                    size = self._picture_size
                    listed = size and any(lens.fits(e["camera"], *size) for e in self._lens_stock)
                    lines.append("%s Objectif non reconnu : importez la vidéo d'origine (bouton « Importer », "
                                 "conservé ensuite)%s." % (TODO, " ou choisissez un objectif dans la liste"
                                                           if listed else ""))
        lines.append("%s Instance : %s &mdash; licence : %s" % (
            OK if self.store.load(url) else KO, url, licence_for(url) or "inconnue, vérifiez les conditions du site"))
        if not self.store.load(url):
            lines.append("%s Non connecté : onglet Configuration." % KO)
        self.send_summary.setText("<br>".join(lines))
        self.refresh_cards()
        if self.calibrator is not None:
            self.calibrator.show_send_count()

    def _show_height(self, height):
        self.camera_height.blockSignals(True)
        self.camera_height.setValue(height or 0.0)
        self.camera_height.blockSignals(False)

    def save_height(self):
        d, meters = self.folder.filePath().strip(), self.camera_height.value()
        if not d or not os.path.isdir(d) or not service.jpeg_files(d):
            self._show_height(None)
            self.warn("Choisissez d'abord un dossier d'images (étape 2).")
            return
        self._background("height", "camera_height", {"FOLDER": d, "HEIGHT": meters}, "Hauteur",
                         lambda res, ctx: self.refresh_send_summary())

    def _check_params(self, folder, weather=False):
        return {"FOLDER": folder, "INSTANCE": self.instance.currentText().strip(),
                "SKIP_REFUSED": self.skip_refused.isChecked(), "LENS": self._lens_file(), "WEATHER": weather}

    def _report(self, folder, files, url):
        """Compte rendu deja calcule pour ces photos ; sinon lance le traitement et renvoie None."""
        sent = os.path.join(os.path.dirname(history_path()), "sent_files.json")
        params = self._check_params(folder)
        state = (url, len(files), os.path.getmtime(folder), service.current_lot(folder),
                 os.path.getmtime(sent) if os.path.exists(sent) else 0, tuple(sorted(params.items())))
        if self._checked and self._checked[0] == state:
            return self._checked[1]

        def done(res, ctx):
            self._checked = (state, json.loads(res["RESULT"]))
            self.refresh_send_summary()

        self._background("check_summary", "check_upload", params, "Lecture des photos", done)
        return None

    def _blurred(self, folder):
        return outing.blurred(folder)

    def auto_sharpness(self):
        """Mesure sans rien deplacer la nettete d'un dossier jamais controle (photos venues d'ailleurs)."""
        d = self.folder.filePath().strip()
        if not d or not os.path.isdir(d) or "job" in self._jobs or not qt_sharpness.available():
            return
        if os.path.exists(os.path.join(d, service.SHARPNESS_CSV)) or not service.jpeg_files(d):
            return
        self.run_alg("filter_blur", {"FOLDER": d, "MIN_SCORE": 80.0, "RATIO": 0.5, "DRY_RUN": True}, "Netteté",
                     lambda res, ctx: self.refresh_send_summary(), load=False)

    def do_upload(self):
        d = self._folder()
        if not d:
            self.goto(TAB_IMAGES)
            return
        files = service.jpeg_files(d)
        if not files:
            self.warn("Aucun JPEG dans ce dossier.")
            return
        inst = self.instance.currentText().strip()
        url = normalize_url(inst)
        if not self.store.load(url):
            self.warn("Non connecté à %s : onglet Configuration." % url)
            self.goto(TAB_CONFIG)
            return
        self.run_alg("check_upload", self._check_params(d, self.weather.isChecked()), "Vérification avant envoi",
                     lambda res, ctx: self._confirm_upload(d, json.loads(res["RESULT"])), load=False, key="job")

    def _confirm_upload(self, d, report):
        found_refused = report["refused"]
        files = service.jpeg_files(d)
        inst = self.instance.currentText().strip()
        url = normalize_url(inst)
        vis = VISIBILITIES[self.visibility.currentIndex()][1]
        files = [f for f in files if os.path.basename(f) not in found_refused]
        if not files:
            self.warn("Rien à envoyer : %s. Décochez « Écarter les doublons » pour envoyer quand même."
                      % precheck.describe(found_refused))
            return
        licence = licence_for(url) or "inconnue : vérifiez les conditions du site"
        note = "" if os.path.exists(os.path.join(d, service.SHARPNESS_CSV)) else "\n\nNetteté non vérifiée."
        mode = self.transport_mode.currentIndex()
        try:
            semantics = tags.sequence_tags(([""] + list(tags.TRANSPORTS))[mode], self.seq_tags.toPlainText())
            n_tagged, n_boxes = tags.summary(d, [os.path.basename(f) for f in files])
        except ValueError as e:
            self.warn(str(e))
            return
        QgsSettings().setValue(SETTINGS + "transport_mode", mode)
        note += "\n\nMode de déplacement : %s\nPhotos taguées : %d, cadres : %d" % (
            TRANSPORTS[mode], n_tagged, n_boxes)
        if found_refused:
            note += "\nNon envoyées : %s" % precheck.describe(found_refused)
        try:
            height, with_height = calibration.height(files)
        except (OSError, ValueError) as e:
            self.warn(str(e))
            return
        if with_height:
            note += "\nHauteur de la caméra : %s" % ("%.2f m" % height if height else "plusieurs valeurs")
        blurred = self._blurred(d)
        if blurred:
            note += "\nAttention : %d photo(s) floue(s) encore dans le dossier" % len(blurred)
        others = [t for t in semantics if t["key"] != "transport"]
        if others:
            note += "\nTags de la séquence : %s" % tags.format_tags(others)
        if "lens_error" in report:
            self.warn(report["lens_error"])
            return
        lens_file = self._lens_file()
        if lens_file and not report["chosen"]:
            self.warn("L'objectif choisi ne convient pas à ces photos (proportions ou modèle d'appareil).")
            return
        missing = len(files) - report["known"] - report["warped"]
        note += "\nObjectif : %s" % (report["lens"] or "aucun modèle joint")
        if report.get("refused_lens"):
            note += "\nObjectif refusé, non joint : %s" % report["refused_lens"]
        if report["warped"]:
            note += "\n%s : aucun modèle pour %d photo(s) étirée(s)" % (" / ".join(report["warped_reasons"]),
                                                                       report["warped"])
        if self.weather.isChecked():
            if "weather_error" in report:
                self.warn("Météo indisponible : %s. Décochez « Ajouter la météo » pour envoyer sans elle."
                          % report["weather_error"])
                return
            note += "\nMétéo : %s" % report.get("weather", "aucune donnée")
            if any(t["key"] == "weather" for t in semantics):
                note += " (remplacée par votre tag weather)"
        question = "Envoyer %d images vers %s ?\n\nLicence appliquée par l'instance : %s\nVisibilité : %s%s" % (
            len(files), url, licence, VISIBILITY_TEXT.get(vis, "celle du compte ou de l'instance"), note)
        title = self.title.text().strip() or os.path.basename(os.path.abspath(d))

        def done(res, ctx):
            self.info("Envoi terminé (lot %s) : traitement à suivre dans « Suivi »."
                      % res.get("UPLOAD_SET"), Qgis.MessageLevel.Success, 0)
            if self.tabs.currentIndex() == TAB_SEND:
                self.goto(TAB_UPLOADS)
            self.refresh_uploads()

        # tout est releve maintenant : ce qui part est exactement ce que la question annonce
        params = {"FOLDER": d, "INSTANCE": inst, "TITLE": title, "VISIBILITY": self.visibility.currentIndex(),
                  "TRANSPORT": mode, "TAGS": self.seq_tags.toPlainText(), "WEATHER": self.weather.isChecked(),
                  "LENS": lens_file, "SKIP_REFUSED": self.skip_refused.isChecked()}

        def send():
            self.run_alg("upload", params, "Envoi des images", done, load=False)

        if missing:
            question += ("\n\nL'objectif de %d photo(s) sur %d n'est pas connu. Importez-le (cameras.json, ou une vidéo "
                         "de la même caméra), choisissez-en un à la ligne « Objectif », ou envoyez ces photos sans "
                         "modèle." % (missing, len(files)))
            choices = [("Envoyer sans modèle", send), ("Importer un objectif…", self._import_then_upload)]
        else:
            choices = [("Envoyer", send)]
        self.ask_bar.ask(question, choices)

    # ------------------------------------------------------------------ envois --
    def _tab_uploads(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Titre", "Créé (UTC)", "Images", "État", "Avancement", "Visibilité", "ID du lot"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)  # le titre prend la place restante
        header.setSectionResizeMode(COL_PROGRESS, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(COL_PROGRESS, 80)
        self.table.setColumnHidden(1, True)  # date de creation et identifiant du lot : en info-bulle sur le titre
        self.table.setColumnHidden(6, True)
        self.table.setColumnHidden(COL_PROGRESS, True)  # montree pendant un traitement du serveur
        self.table.setMinimumHeight(100)
        lay.addWidget(self.table)
        self.errors = ui.Label("")
        self.errors.setWordWrap(True)
        self.errors.setStyleSheet("color: #c62828")
        self.errors.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.errors.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.errors_box = QScrollArea()  # tous les motifs, avec un ascenseur au besoin
        self.errors_box.setWidgetResizable(True)
        self.errors_box.setFrameShape(QFrame.Shape.NoFrame)
        self.errors_box.setWidget(self.errors)
        self.errors_box.hide()
        lay.addWidget(self.errors_box)
        self.table.cellClicked.connect(self.look_at_lot)
        self.table.itemSelectionChanged.connect(self._show_errors)
        self.table.itemSelectionChanged.connect(self.refresh_outing)
        lay.addWidget(_hint("Le traitement par le serveur est suivi automatiquement : la liste se met à jour seule."))
        buttons = []
        for label, slot in (("Voir les photos et publier", self.do_show_sequence), ("Relire les objets...", self.do_review),
                            ("Visibilité du lot...", self.do_visibility), ("Actualiser", self.refresh_uploads)):
            b = QPushButton(label)
            b.clicked.connect(slot)
            buttons.append(b)
        self.btn_see = buttons[0]  # son libelle suit la visibilite du lot choisi
        lay.addLayout(_grid(buttons))
        self.btn_tags = QPushButton("Compléter les tags de la campagne...")
        self.btn_tags.clicked.connect(lambda _=False: self.do_tags())
        lay.addWidget(self.btn_tags)
        self.tags_panel = TagsPanel(self._run_tags, self._ask_in_panel)
        lay.addWidget(self.tags_panel)
        self.table.itemSelectionChanged.connect(self.tags_panel.hide)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        lay.addWidget(line)
        delete = QPushButton("Supprimer le lot...")
        delete.clicked.connect(self.do_delete)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(delete)
        lay.addLayout(bottom)
        return w

    def refresh_uploads(self):
        inst = self.instance.currentText().strip()
        if not self.store.load(normalize_url(inst)):
            self.warn("Non connecté à %s : onglet Configuration." % normalize_url(inst))
            return

        def done(res, ctx):
            lyr = QgsProcessingUtils.mapLayerFromString(res["OUTPUT"], ctx)
            rows = []
            for f in (lyr.getFeatures() if lyr else []):
                rows.append({"id": f["id"], "titre": f["titre"], "cree": f["cree"], "images": f["images"], "etat": f["etat"],
                             "visibilite": f["visibilite"], "sequences": [s for s in str(f["sequences"] or "").split(",") if s],
                             "dossier": f["dossier"], "erreurs": str(f["erreurs"] or "")})
            self._fill_table(rows)
            self.log("%d envoi(s)." % len(rows))
            if res.get("SERVER_ERROR"):
                hint = " Reconnectez-vous (onglet Configuration)." if "401" in res["SERVER_ERROR"] else ""
                self.warn(res["SERVER_ERROR"] + hint)
            self._poll_errors = 0
            if self._pending():
                self._poll_timer.start()

        self._background("list_uploads", "list_uploads", {"INSTANCE": inst, "OUTPUT": "TEMPORARY_OUTPUT"},
                         "Liste des envois", done)

    def _fill_table(self, rows):
        row = self.table.currentRow()
        selected = self.rows[row]["id"] if 0 <= row < len(self.rows) else None
        self.rows = rows
        if self._looking:
            self._looking = next((r for r in rows if r["id"] == self._looking["id"]), self._looking)
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, v in enumerate((r["titre"], r["cree"], r["images"], _state_text(r["etat"]), "",
                                   VISIBILITY_TEXT.get(r["visibilite"], r["visibilite"]), r["id"])):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
            self.table.item(i, 0).setToolTip("%s\nCréé le %s (UTC)\nIdentifiant du lot : %s"
                                             % (r["titre"], r["cree"], r["id"]))
            self._show_progress(i)
            if r["id"] == selected:
                self.table.selectRow(i)
        self._show_errors()
        if self._show_pending and any(r["id"] == self._show_pending for r in rows):
            self._show_lot(self._show_pending)
        self.table.setColumnHidden(COL_PROGRESS, not any(str(r["etat"]).startswith("traitement") for r in rows))

    def _show_errors(self):
        """Motifs des rejets du lot choisi (et en info-bulle sur son etat)."""
        for i, r in enumerate(self.rows):
            item = self.table.item(i, COL_STATE)
            if item:
                item.setToolTip(r.get("erreurs", ""))
        row = self.table.currentRow()
        self._label_see(row)
        text = self.rows[row].get("erreurs", "") if 0 <= row < len(self.rows) else ""
        if not text and not 0 <= row < len(self.rows):  # rien de choisi : tous les motifs, sans survol
            text = "\n".join("« %s » : %s" % (r["titre"] or r["id"], r["erreurs"].split("\n")[0])
                             for r in self.rows if r.get("erreurs"))
        self.errors.setToolTip(text)
        self.errors.setText("Images refusées par le serveur :\n" + text if text else "")
        self.errors.setVisible(bool(text))
        self.errors_box.setVisible(bool(text))
        if text:
            needed = self.errors.heightForWidth(max(self.errors_box.width() - 20, 300))
            self.errors_box.setMinimumHeight(min(needed + 4, 130))
            self.errors_box.setMaximumHeight(max(needed + 4, 130))

    def _label_see(self, row):
        """« Publier » n'est propose que pour un lot qui n'est pas deja public."""
        public = 0 <= row < len(self.rows) and self.rows[row]["visibilite"] == "anyone"
        self.btn_see.setText("Voir les photos" if public or not 0 <= row < len(self.rows)
                             else "Voir les photos et publier")
        ui.style(self.btn_see)

    def _show_progress(self, i):
        """Barre d'avancement du traitement par le serveur (etat « traitement n/total » ou « pret »)."""
        etat = str(self.rows[i]["etat"])
        m = re.match(r"traitement (\d+)/(\d+)$", etat)
        if not m and etat != "pret":
            self.table.removeCellWidget(i, COL_PROGRESS)
            return
        bar = self.table.cellWidget(i, COL_PROGRESS)
        if bar is None:
            bar = QProgressBar()
            self.table.setCellWidget(i, COL_PROGRESS, bar)
        done, total = (int(m.group(1)), int(m.group(2))) if m else (1, 1)
        bar.setRange(0, total)  # total 0 (pas encore connu) : barre defilante
        bar.setValue(done)

    def _pending(self):
        return [r["id"] for r in self.rows if str(r["etat"]).startswith("traitement")]

    def _poll_uploads(self):
        """Relit en silence les seuls lots en cours de traitement ; s'arrete quand il n'y en a plus."""
        ids = self._pending()
        if not ids:
            self._poll_timer.stop()
            return
        if self._polling:
            return
        try:
            client = self.client()
        except RuntimeError:
            self._poll_timer.stop()
            return
        self._polling = True

        def work(task):
            sets = [client.get_upload_set(i) for i in ids]
            for us in sets:
                us["erreurs"] = service.with_errors(client, us)
            return sets

        def done(result, error):
            self._polling = False
            if error is not None:
                self._poll_errors += 1
                if self._poll_errors >= 5:
                    self._poll_timer.stop()
                    self.warn("Suivi des envois interrompu : %s. Utilisez « Actualiser »." % error)
                return
            self._poll_errors = 0
            fresh = {us["id"]: us for us in result}
            for i, r in enumerate(self.rows):
                us = fresh.get(r["id"])
                if not us:
                    continue
                r["etat"] = service.state_label(us)
                r["erreurs"] = us["erreurs"]
                r["sequences"] = [c["id"] for c in us.get("associated_collections") or []] or r["sequences"]
                self.table.item(i, COL_STATE).setText(_state_text(r["etat"]))
                self._show_progress(i)
                if r["etat"] == "pret":
                    self.info("« %s » est prêt sur Panoramax." % (r["titre"] or r["id"]), Qgis.MessageLevel.Success, 0)
                elif r["etat"].startswith("ERREURS"):
                    self.warn("« %s » : %s" % (r["titre"] or r["id"], r["erreurs"].split("\n")[0] or r["etat"]))
            self._show_errors()
            if not self._pending():
                self._poll_timer.stop()

        start(FuncTask("Panoramax : suivi des envois", work, done, silent=True))

    def _selected(self):
        r = self.table.currentRow()
        if r < 0 or r >= len(self.rows):
            self.bar.pushMessage("", "Sélectionnez d'abord un envoi dans la liste.", Qgis.MessageLevel.Info, 4)
            return None
        return self.rows[r]

    def do_show_sequence(self):
        row = self._selected()
        if not row:
            return
        if not row["sequences"]:
            self.warn("Pas de séquence associée (traitement en cours ou lot supprimé).")
            return
        name = "Panoramax %s" % (row["titre"] or row["id"][:8])
        folder = row["dossier"] if row["dossier"] and os.path.isdir(row["dossier"]) else ""

        def done(res, ctx):
            project = QgsProject.instance()
            for layer in project.mapLayersByName(name)[-1:]:
                layer.setCustomProperty(layers.UPLOAD_PROPERTY, row["id"])
                layer.setCustomProperty(layers.TITLE_PROPERTY, row["titre"] or row["id"])
                layer.setCustomProperty(layers.VISIBILITY_PROPERTY, row["visibilite"])
                self._show_layer(layer, folder)
                # une seule couche par lot : la relire remplace la precedente
                project.removeMapLayers([other.id() for other in project.mapLayers().values() if other.id() != layer.id()
                                         and other.customProperty(layers.UPLOAD_PROPERTY) == row["id"]])
            self.info("Séquence chargée sur la carte.", Qgis.MessageLevel.Success, 4)

        self.run_alg("load_sequence", {"INSTANCE": self.instance.currentText().strip(), "UPLOAD_SET": row["id"],
                                       "OUTPUT": self.sink(name)}, "Lecture de la séquence", done)

    def do_review(self):
        row = self._selected()
        if not row:
            return
        if not row["sequences"]:
            self.warn("Pas de séquence associée (traitement en cours ou lot supprimé).")
            return
        folder = row["dossier"]
        if not folder or not os.path.isdir(folder):
            folder = QFileDialog.getExistingDirectory(self, "Dossier des images de cet envoi")
            if not folder:
                return
        layer = next((l for l in photo_layers()
                      if layer_property(l, layers.UPLOAD_PROPERTY) == row["id"]), None)
        self.open_window(folder, row["id"], layer)

    def do_tags(self):
        row = self._selected()
        if not row:
            return
        if not row["sequences"]:
            self.warn("Pas de séquence associée (traitement en cours ou lot supprimé).")
            return
        self.tags_panel.open(row["id"], row["titre"] or row["id"][:8], row["dossier"])

    def _run_tags(self, params, on_done):
        params = dict(params, INSTANCE=self.instance.currentText().strip())
        self.run_alg("edit_tags", params, "Tags de la campagne", lambda res, ctx: on_done(res), load=False)

    def _ask_in_panel(self, question, choices):
        self.ask_bar.ask(question, choices)

    def do_visibility(self):
        row = self._selected()
        if not row:
            return
        if row["etat"] == "sequence":
            self.warn("Campagne sans lot (envoyée autrement) : changez sa visibilité sur le site Panoramax.")
            return
        labels = [l for l, v in VISIBILITIES if v]
        label, ok = QInputDialog.getItem(self, "Visibilité", "Nouvelle visibilité de « %s » :" % row["titre"], labels, 0, False)
        if not ok:
            return
        idx = labels.index(label)
        public = VISIBILITIES[1 + idx][1] == "anyone"
        if public:
            self.ask_bar.ask("Rendre le lot « %s » (%s images) visible par tout le monde ?\nLes photos que vous avez "
                             "masquées restent masquées." % (row["titre"], row["images"]),
                             [("Publier le lot", lambda: self._set_visibility(row["id"], idx))])
            return
        self._set_visibility(row["id"], idx)

    def publish_layer(self, layer, pictures, public):
        """Depuis le visualiseur : publie ou retire des photos (`pictures` vide : tout le lot)."""
        upload = str(layer.customProperty(layers.UPLOAD_PROPERTY))
        title = layer.customProperty(layers.TITLE_PROPERTY)
        lot_public = layer.customProperty(layers.VISIBILITY_PROPERTY, "") == "anyone"
        masked = sum(1 for f in layer.getFeatures() if str(f["visibility"]) == "owner-only")
        what = "%d photo(s)" % len(pictures) if pictures else "TOUT le lot (%d photos chargées)" % layer.featureCount()
        if public:
            text = "Rendre %s de « %s » visibles par tout le monde ?" % (what, title)
            if pictures and not lot_public:
                text += "\n\nLes autres photos du lot seront masquées : elles resteront visibles de vous seul."
            elif not pictures and masked:
                text += "\n\n%d photo(s) que vous aviez masquée(s) seront publiées aussi." % masked
        else:
            text = "Retirer %s de « %s » du public ? Elles resteront visibles de vous." % (what, title)
        bar = self.viewer.ask_bar if self.viewer is not None and self.viewer.isVisible() else self.ask_bar
        layer_id = layer.id()
        bar.ask(text, [("Publier" if public else "Retirer du public",
                        lambda: self._publish(layer_id, upload, list(pictures), public))])

    def _publish(self, layer_id, upload, pictures, public):
        def done(res, ctx):
            state = json.loads(res["RESULT"])
            layer = QgsProject.instance().mapLayer(layer_id)
            if layer is None:  # retiree de la carte entre-temps
                self.refresh_uploads()
                return
            column = layer.fields().indexOf("visibility")
            layer.dataProvider().changeAttributeValues(
                {f.id(): {column: state["pictures"].get(str(f["picture"]), str(f["visibility"]))}
                 for f in layer.getFeatures()})
            layer.setCustomProperty(layers.VISIBILITY_PROPERTY, state["visibility"])
            if self.viewer is not None:
                self.viewer.reload_photos()
            self.info("%d photo(s) publique(s) sur %d." % (state["public"], state["total"]),
                      Qgis.MessageLevel.Success, 6)
            self.refresh_uploads()

        self.run_alg("publish_pictures", {"INSTANCE": self.instance.currentText().strip(), "UPLOAD_SET": upload,
                                          "PICTURES": ",".join(pictures), "PUBLIC": public, "CONFIRM": public},
                     "Publication", done, load=False)

    def _set_visibility(self, upload, idx):
        value = [v for _, v in VISIBILITIES if v][idx]

        def done(res, ctx):
            for layer in QgsProject.instance().mapLayers().values():
                if layer.customProperty(layers.UPLOAD_PROPERTY) == upload:
                    layer.setCustomProperty(layers.VISIBILITY_PROPERTY, value)
            if self.viewer is not None:
                self.viewer.reload_photos()
            self.info("Visibilité modifiée.", Qgis.MessageLevel.Success, 4)
            self.refresh_uploads()

        self.run_alg("set_visibility", {"INSTANCE": self.instance.currentText().strip(), "UPLOAD_SET": upload,
                                        "VISIBILITY": idx, "CONFIRM": value == "anyone"}, "Visibilité", done, load=False)

    def do_delete(self):
        row = self._selected()
        if not row:
            return
        if row["etat"] == "sequence":
            self.warn("Campagne sans lot (envoyée autrement) : supprimez-la sur le site Panoramax.")
            return
        params = {"INSTANCE": self.instance.currentText().strip(), "UPLOAD_SET": row["id"], "CONFIRM": True}

        def delete():
            self.run_alg("delete_upload", params, "Suppression",
                         lambda res, ctx: (self.info("Lot %s supprimé." % row["id"], Qgis.MessageLevel.Success, 4),
                                           self.refresh_uploads()), load=False)

        self.ask_bar.ask("Supprimer « %s » (%s images) ?\n\nLe lot, ses images et ses séquences seront supprimés du "
                         "serveur. Irréversible." % (row["titre"], row["images"]), [("Supprimer définitivement", delete)])

class _MemoryStore:
    """Garde le jeton en memoire le temps du thread de connexion ; l'enregistrement se fait ensuite dans QGIS."""

    token = None

    def load(self, api_url):
        return self.token

    def save(self, api_url, token, token_id="", user=""):
        self.token = token

    def delete(self, api_url):
        self.token = None
