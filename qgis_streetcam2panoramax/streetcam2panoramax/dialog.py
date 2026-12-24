"""Fenetre du plugin.

Onglets : Configuration (compte + outil d'extraction video) puis le parcours en 4 etapes
Video -> Images -> Envoi -> Mes envois. Messages dans la barre QGIS (QgsMessageBar), journal replie.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime

from qgis.core import (Qgis, QgsApplication, QgsProcessingAlgRunnerTask, QgsProcessingContext,
                       QgsProcessingFeedback, QgsProcessingOutputLayerDefinition, QgsProcessingUtils,
                       QgsProject, QgsSettings)
from qgis.gui import QgsCollapsibleGroupBox, QgsFileWidget, QgsMessageBar
from qgis.PyQt.QtCore import Qt, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices, QGuiApplication
from qgis.PyQt.QtWidgets import (QFileDialog, QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout,
                                 QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
                                 QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QTableWidget,
                                 QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from . import external, layers, qt_sharpness
from .core import service, tags
from .core.auth import login, login_with_token
from .core.export import frames_geojson, quality_summary, track_geojson
from .core.history import UploadHistory
from .core.panoramax_api import KNOWN_INSTANCES, PanoramaxClient, licence_for, normalize_url
from .qgis_io import QgisTokenStore, QgisTransport
from .review_dialog import Reviewer
from .tag_dialog import PhotoTagger
from .lists_dialog import load_lists
from .tasks import FuncTask, start
from .viewer import PhotoViewer, photo_layers

VISIBILITIES = [("Par defaut (compte / instance)", None), ("Moi seul (owner-only)", "owner-only"),
                ("Utilisateurs connectes (logged-only)", "logged-only"), ("Tout le monde (anyone)", "anyone")]
SETTINGS = "streetcam2panoramax/"
TAB_CONFIG, TAB_VIDEO, TAB_IMAGES, TAB_SEND, TAB_UPLOADS = range(5)
OK, KO, TODO = "\u2714", "\u2718", "\u25CB"
# Traitements longs : un seul a la fois (ils ecrivent dans les dossiers d'images). Le reste tourne en parallele.
HEAVY = ("extract_video", "filter_blur", "geotag", "upload")
POLL_MS = 4000
COL_STATE, COL_PROGRESS = 3, 4
CAMERA = (("Vers l'avant", 0.0), ("Vers la droite", 90.0), ("Vers l'arriere", 180.0), ("Vers la gauche", -90.0))
TRANSPORTS = ("Non renseigne", "A pied", "A velo", "En voiture")  # meme ordre que tags.TRANSPORTS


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


def _hint(text):
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setStyleSheet("color: palette(placeholder-text);")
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


class PanoramaxDialog(QDialog):
    def __init__(self, iface=None, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle("StreetCam2Panoramax")
        self.resize(900, 680)
        self.store = QgisTokenStore()
        self.transport = QgisTransport()
        self.history = _history()
        self._jobs = {}  # operations en cours : cle -> (tache, retour, contexte, titre)
        self._polling = False
        self.tagger = None
        self.viewer = None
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
        lay.addWidget(self.bar)
        top = QHBoxLayout()
        top.addWidget(QLabel("Instance :"))
        self.instance = QComboBox()
        self.instance.setEditable(True)
        for key in KNOWN_INSTANCES:
            self.instance.addItem(key)
        self.instance.setCurrentText(QgsSettings().value(SETTINGS + "instance", "ign"))
        self.instance.currentTextChanged.connect(self._instance_changed)
        top.addWidget(self.instance, 1)
        self.who = QLabel("")
        top.addWidget(self.who, 2)
        bhelp = QPushButton("Documentation")
        bhelp.setToolTip("Ouvre la page du guide qui correspond a l'onglet affiche")
        bhelp.clicked.connect(self.open_help)
        top.addWidget(bhelp)
        lay.addLayout(top)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self.tabs.addTab(self._tab_config(), "\u2699 Configuration")
        self.tabs.addTab(self._tab_video(), "1. Video")
        self.tabs.addTab(self._tab_images(), "2. Images")
        self.tabs.addTab(self._tab_send(), "3. Envoi")
        self.tabs.addTab(self._tab_uploads(), "4. Mes envois")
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
        if lists_problem:
            self.warn(lists_problem)
        if not self.store.load(normalize_url(self.instance.currentText())):
            self.tabs.setCurrentIndex(TAB_CONFIG)  # premiere utilisation : on commence par configurer
        else:
            self.tabs.setCurrentIndex(TAB_VIDEO)

    # ------------------------------------------------------------ utilitaires --
    def log(self, text: str) -> None:
        self.log_box.appendPlainText(text)

    def info(self, text, level=Qgis.MessageLevel.Info, seconds=8):
        self.log(text)
        self.bar.pushMessage("Panoramax", text, level, seconds)
        if self.iface and not self.isVisible():  # fenetre fermee : le message passe par la carte
            self.iface.messageBar().pushMessage("Panoramax", text, level, seconds)

    def warn(self, text):
        self.info(text, Qgis.MessageLevel.Warning, 0)

    def client(self, need_token: bool = True) -> PanoramaxClient:
        url = normalize_url(self.instance.currentText())
        c = PanoramaxClient(url, transport=self.transport)
        c.token = self.store.load(url)
        if need_token and not c.token:
            raise RuntimeError("Non connecte a %s : ouvrez l'onglet « Configuration »." % url)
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
            self.who.setText("<span style='color:#2e7d32'>%s Connecte</span>" % OK)
        else:
            self.who.setText("<span style='color:#c62828'>%s Non connecte</span> "
                             "(onglet Configuration)" % KO)
        if hasattr(self, "conn_label"):
            self.conn_label.setText("<span style='color:%s'>%s %s</span>" % (
                ("#2e7d32", OK, "Connecte a %s" % normalize_url(self.instance.currentText())) if tok
                else ("#c62828", KO, "Non connecte")))

    def _tab_changed(self, i):
        if i == TAB_SEND:
            self.refresh_send_summary()
        elif i == TAB_UPLOADS and self.store.load(normalize_url(self.instance.currentText())):
            self.refresh_uploads()

    def goto(self, tab):
        self.tabs.setCurrentIndex(tab)

    def open_help(self):
        """Ouvre la page du guide qui correspond a l'onglet affiche."""
        page, anchor = {TAB_CONFIG: ("installation/", ""), TAB_VIDEO: ("guide/assistant/", "vidéo"),
                        TAB_IMAGES: ("guide/assistant/", "images"), TAB_SEND: ("guide/assistant/", "envoi"),
                        TAB_UPLOADS: ("guide/envois/", "")}.get(self.tabs.currentIndex(), ("", ""))
        QDesktopServices.openUrl(QUrl(external.doc_url(page, anchor)))

    def run_task(self, title, func, on_done, on_claim=None):
        if "task" in self._jobs:
            self.bar.pushMessage("Panoramax", "Une operation est deja en cours.", Qgis.MessageLevel.Info, 4)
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
        """Fermer la fenetre n'interrompt rien : les traitements continuent dans QGIS."""
        if "job" in self._jobs and self.iface:
            self.iface.messageBar().pushMessage(
                "Panoramax", "%s : continue en arriere-plan. Rouvrez la fenetre pour suivre ou annuler."
                % self._jobs["job"][3], Qgis.MessageLevel.Info, 8)
        super().reject()

    def shutdown(self):
        """Dechargement du plugin : tout arreter."""
        self._poll_timer.stop()
        if self.viewer is not None:
            self.viewer.shutdown()
            if self.iface:
                self.iface.removeDockWidget(self.viewer)
            self.viewer.deleteLater()
            self.viewer = None
        for task, feedback, _, _ in list(self._jobs.values()):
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
        """La video n'a pas de GPS exploitable : propose de choisir une trace puis relance."""
        if "--start" in error:  # la video ne dit pas quand elle a commence
            text, ok = QInputDialog.getText(self, "Heure de debut de la video",
                                            "Debut de l'enregistrement en UTC (ex. 2026-12-03T08:00:00Z) :")
            if ok and text.strip():
                self.start_utc = text.strip()
                retry()
            return
        if "--gpx" not in error or self.gpx.filePath().strip():
            return
        answer = QMessageBox.question(
            self, "Trace GPS manquante",
            "%s\n\nChoisir maintenant une trace (GPX du telephone ou d'une montre, FIT d'une camera Garmin) ?"
            % error.split("--gpx")[0].rstrip(" :"))
        if answer != QMessageBox.StandardButton.Yes:
            return
        path = QFileDialog.getOpenFileName(self, "Trace du trajet", "", "Traces (*.gpx *.GPX *.fit *.FIT)")[0]
        if path:
            self.gpx.setFilePath(path)
            retry()

    def run_alg(self, name, params, title, on_done=None, load=True, on_error=None):
        """Lance `streetcam2panoramax:<name>` en arriere-plan (QgsProcessingAlgRunnerTask), sans bloquer la fenetre."""
        key = "job" if name in HEAVY else name
        if key in self._jobs:
            self.bar.pushMessage("Panoramax", "%s : deja en cours, patientez." % self._jobs[key][3], Qgis.MessageLevel.Info, 4)
            return None
        alg = QgsApplication.processingRegistry().algorithmById("streetcam2panoramax:" + name)
        if alg is None:
            self.warn("Algorithme introuvable : streetcam2panoramax:%s (fournisseur Processing non charge)." % name)
            return None
        context = QgsProcessingContext()
        context.setProject(QgsProject.instance())
        feedback = _Feedback()
        feedback.info.connect(self.log)
        task = QgsProcessingAlgRunnerTask(alg, params, context, feedback)

        def finished(ok, results):
            self._jobs.pop(key, None)
            if key == "job":
                self.job_row.setVisible(False)
                self._busy_hook(False)
            if feedback.canceled_by_user and not ok:
                self.info("%s : annule." % title, Qgis.MessageLevel.Info, 5)
                return
            if not ok:
                self.warn("%s : %s" % (title, feedback.last_error or "echec (voir le journal)."))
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
        al.addWidget(_hint("Le navigateur s'ouvre pour valider la connexion a l'instance choisie en haut de la fenetre. "
                           "Le jeton est range dans le gestionnaire d'authentification de QGIS (chiffre par le mot de passe maitre)."))
        self.conn_label = QLabel(self.who.text() if hasattr(self, "who") else "")
        al.addWidget(self.conn_label)
        row = QHBoxLayout()
        b = QPushButton("Se connecter (ouvre le navigateur)")
        b.clicked.connect(self.do_login)
        row.addWidget(b)
        b2 = QPushButton("Coller un jeton...")
        b2.clicked.connect(self.do_paste_token)
        row.addWidget(b2)
        b3 = QPushButton("Se deconnecter")
        b3.clicked.connect(self.do_logout)
        row.addWidget(b3)
        al.addLayout(row)
        lay.addWidget(acc)
        # -- outil video
        tool = QgsCollapsibleGroupBox("Extraction des images d'une video : outil externe")
        tl = QVBoxLayout(tool)
        tl.addWidget(_hint(
            "L'extraction demande un decodeur video, interdit dans un plugin QGIS : elle est confiee a l'outil "
            "<i>streetcam2panoramax</i>, a installer une fois dans un Python du systeme (pas celui de QGIS). "
            "Le plugin le lance ensuite tout seul, en arriere-plan. Pas de video ? Cette partie est facultative."))
        grid = QGridLayout()
        self.steps = []
        for i in range(3):
            icon, text, btn = QLabel(TODO), QLabel(""), QPushButton("")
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
        form.addRow("Python a utiliser :", self.python)
        self.source = _file_widget(QgsFileWidget.StorageMode.GetDirectory, "Dossier de l'outil streetcam2panoramax")
        self.source.setFilePath(QgsSettings().value(SETTINGS + "tool_source", ""))
        self.source.setToolTip("Dossier contenant pyproject.toml. Vide : l'outil est installe depuis la release GitHub du projet.")
        form.addRow("Dossier source de l'outil :", self.source)
        tl.addLayout(form)
        rb = QHBoxLayout()
        bchk = QPushButton("Verifier l'installation")
        bchk.clicked.connect(lambda: self.refresh_tool_status(save=True, notify=True))
        rb.addWidget(bchk)
        self.tool_summary = QLabel("")
        rb.addWidget(self.tool_summary, 1)
        tl.addLayout(rb)
        lay.addWidget(tool)
        lay.addStretch(1)
        lay.addLayout(_next_button("Commencer : 1. Video \u2192", lambda: self.goto(TAB_VIDEO)))
        return w

    def _copy(self, text):
        QGuiApplication.clipboard().setText(text)
        self.bar.pushMessage("Panoramax", "Commande copiee : collez-la dans un terminal (PowerShell).", Qgis.MessageLevel.Info, 5)

    def refresh_tool_status(self, save=False, notify=False):
        """Diagnostic en arriere-plan de l'outil externe, affiche etape par etape avec l'action a faire."""
        if save:
            QgsSettings().setValue(SETTINGS + "python", self.python.text().strip())
            QgsSettings().setValue(SETTINGS + "tool_source", self.source.filePath())
        cfg = self.python.text().strip()
        self.tool_summary.setText("Verification...")

        def work(task):
            return external.diagnose(cfg)

        def done(result, error):
            self._tool_done(result, error, notify)

        task = FuncTask("Panoramax : verification de l'outil", work, done)
        start(task)

    def _tool_done(self, diag, error, notify):
        if error is not None or diag is None:
            self.tool_summary.setText("Verification impossible : %s" % error)
            return
        self.tool = diag
        info, cmd = diag["info"], diag["cmd"] or "python"
        source = self.source.filePath().strip()
        target = '"%s[extract]"' % source if source else '"%s"' % external.install_target()
        pip = "%s -m pip install --upgrade %s" % (cmd, target)
        steps = []
        if not info:
            steps.append((KO, "<b>Python non trouve.</b> Installez Python 3.10 ou plus (cochez « Add python.exe to PATH »), "
                              "ou indiquez son chemin ci-dessus.", "Ouvrir python.org",
                          lambda: QDesktopServices.openUrl(QUrl(external.PYTHON_URL))))
            steps += [(TODO, "Outil streetcam2panoramax", None, None), (TODO, "Decodeur video (PyAV) et Pillow", None, None)]
        else:
            v = ".".join(str(x) for x in info["python"])
            if diag["python_ok"]:
                steps.append((OK, "Python %s detecte (%s)" % (v, cmd), None, None))
            else:
                steps.append((KO, "Python %s trop ancien : il faut 3.10 ou plus." % v, "Ouvrir python.org",
                              lambda: QDesktopServices.openUrl(QUrl(external.PYTHON_URL))))
            if info.get("streetcam2panoramax_cli"):
                steps.append((OK, "Outil streetcam2panoramax %s" % info["streetcam2panoramax_cli"], None, None))
            else:
                steps.append((KO, "<b>Outil streetcam2panoramax non installe.</b> Dans un terminal :<br><code>%s</code>" % pip,
                              "Copier la commande", lambda p=pip: self._copy(p)))
            if info.get("av") and info.get("PIL"):
                steps.append((OK, "Decodeur video (PyAV %s) et Pillow %s" % (info["av"], info["PIL"]), None, None))
            elif info.get("streetcam2panoramax_cli"):
                steps.append((KO, "<b>PyAV / Pillow manquants.</b> Dans un terminal :<br><code>%s</code>" % pip,
                              "Copier la commande", lambda p=pip: self._copy(p)))
            else:
                steps.append((TODO, "Decodeur video (PyAV) et Pillow : installes avec l'etape precedente", None, None))
        for (icon, text, btn), (mark, msg, label, action) in zip(self.steps, steps):
            icon.setText(mark)
            icon.setStyleSheet({OK: "color:#2e7d32", KO: "color:#c62828"}.get(mark, "color:gray"))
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
            "#2e7d32" if ready else "#c62828", "Pret : l'extraction video est disponible." if ready
            else "Non pret : l'extraction video est indisponible (le reste du plugin fonctionne)."))
        self.btn_extract.setEnabled(ready and "job" not in self._jobs)
        self.video_state.setText("" if ready else "<span style='color:#c62828'>%s Outil d'extraction non configure</span> "
                                 "\u2014 voir l'onglet Configuration." % KO)
        self.btn_setup.setVisible(not ready)
        if notify:
            self.info("Outil d'extraction : %s" % ("pret." if ready else "installation incomplete (voir Configuration)."),
                      Qgis.MessageLevel.Success if ready else Qgis.MessageLevel.Warning, 5)

    # --------------------------------------------------------------- connexion --
    def do_login(self):
        inst = self.instance.currentText().strip()
        self.run_alg("login", {"INSTANCE": inst}, "Connexion",
                     lambda res, ctx: (self.info("Connecte en tant que %s." % res.get("USER", "?"), Qgis.MessageLevel.Success),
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
            self.info("Connecte en tant que %s." % user.get("name", "?"), Qgis.MessageLevel.Success)
            self._refresh_who()

        self.run_task("Panoramax : verification du jeton", work, done)

    def do_logout(self):
        self.store.delete(normalize_url(self.instance.currentText()))
        self._refresh_who()
        self.info("Jeton local supprime (il reste valide cote serveur tant qu'il n'est pas revoque sur votre profil).")

    # ------------------------------------------------------------------- video --
    def _tab_video(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_hint("Extrait des images geolocalisees d'une ou plusieurs videos (une tous les N metres le long "
                            "du trajet). Le GPS de la camera est utilise ; a defaut, une trace GPX (telephone)."))
        self.video_state = QLabel("")
        self.video_state.setWordWrap(True)
        lay.addWidget(self.video_state)
        self.btn_setup = QPushButton("Configurer l'outil d'extraction...")
        self.btn_setup.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.btn_setup.clicked.connect(lambda: self.goto(TAB_CONFIG))
        lay.addWidget(self.btn_setup)
        form = QFormLayout()
        self.video = _file_widget(QgsFileWidget.StorageMode.GetMultipleFiles, "Videos", "Videos (*.mp4 *.MP4 *.mov *.MOV *.glv *.GLV *.insv *.INSV *.360)", "file")
        self.video.fileChanged.connect(self._videos_changed)
        form.addRow("Video(s) :", self.video)
        self.gpx = _file_widget(QgsFileWidget.StorageMode.GetFile, "Trace GPX ou FIT", "Traces (*.gpx *.GPX *.fit *.FIT)", "file")
        self.gpx.lineEdit().setPlaceholderText("facultatif : si la video n'a pas de GPS exploitable")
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
        self.camera.setToolTip("Ou regarde la camera par rapport au sens de deplacement : corrige le cap ecrit "
                               "dans les images.")
        form.addRow("Camera tournee :", self.camera)
        adv = QgsCollapsibleGroupBox("Options avancees")
        adv.setCollapsed(True)
        af = QFormLayout(adv)
        self.offset_ms = QDoubleSpinBox()
        self.offset_ms.setRange(-10000, 10000)
        self.offset_ms.setSuffix(" ms")
        self.offset_ms.setToolTip("Decale la trace par rapport a la video (positif = plus tard).")
        af.addRow("Decalage trace/video :", self.offset_ms)
        self.max_dop = QDoubleSpinBox()
        self.max_dop.setRange(1, 50)
        self.max_dop.setValue(5)
        self.max_dop.setToolTip("DOP maximal des points GPS. Relevez-le si la video est refusee pour imprecision "
                                "(les positions seront moins justes).")
        af.addRow("Precision GPS exigee (DOP) :", self.max_dop)
        self.blur_on = QCheckBox("Ecarter les images floues apres extraction")
        self.blur_on.setChecked(True)
        af.addRow("", self.blur_on)
        lay.addLayout(form)
        lay.addWidget(adv)
        rb = QHBoxLayout()
        b = QPushButton("Verifier le GPS")
        b.setToolTip("Lit le GPS de la video et affiche la trace dans QGIS, sans l'outil externe.")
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
        lay.addWidget(self.video_report, 1)
        lay.addLayout(_next_button("Deja des images ? 2. Images \u2192", lambda: self.goto(TAB_IMAGES)))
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
            self.warn("Choisissez la ou les videos et le dossier de sortie.")
            return
        if not self.tool.get("ready"):
            self.warn("L'outil d'extraction n'est pas pret : onglet Configuration.")
            self.goto(TAB_CONFIG)
            return
        params = {"VIDEOS": videos, "GPX": self.gpx.filePath().strip() or None, "EVERY": self.every.value(),
                  "OFFSET_MS": self.offset_ms.value(), "BLUR_FILTER": self.blur_on.isChecked(),
                  "PYTHON": self.python.text().strip(), "OUTPUT_FOLDER": out,
                  "HEADING_OFFSET": CAMERA[self.camera.currentIndex()][1], "MAX_DOP": self.max_dop.value(),
                  "START": self.start_utc,
                  "IMAGES": self.sink("Images (%s)" % os.path.basename(os.path.normpath(out)))}
        def done(res, ctx):
            self.folder.setFilePath(out)
            if not self.title.text():
                self.title.setText(os.path.basename(os.path.normpath(out)))
            for lyr in QgsProject.instance().mapLayersByName("Images (%s)" % os.path.basename(os.path.normpath(out))):
                self._show_layer(lyr, out)
            self.info("Extraction terminee : %d images." % res.get("COUNT", 0), Qgis.MessageLevel.Success)
            if self.tabs.currentIndex() == TAB_VIDEO:  # ne pas deplacer quelqu'un parti sur un autre onglet
                self.goto(TAB_IMAGES)

        if self.run_alg("extract_video", params, "Extraction", done,
                        on_error=lambda e: self.ask_track(e, self.do_extract)) is None:
            return
        self.video_report.clear()
        self.bar.pushMessage("Panoramax", "Extraction en cours en arriere-plan : QGIS reste utilisable.", Qgis.MessageLevel.Info, 5)
        self._jobs["job"][1].info.connect(self.video_report.appendPlainText)

    def do_inspect(self):
        videos = self._videos()
        if not videos:
            self.warn("Choisissez d'abord une video.")
            return
        gpx = self.gpx.filePath().strip() or None
        self.video_report.clear()

        def done(res, ctx):
            self.video_report.setPlainText(res.get("REPORT", ""))
            self.bar.pushMessage("Panoramax", "GPS verifie : trace ajoutee a la carte.", Qgis.MessageLevel.Success, 5)
            if self.iface:
                self.iface.mapCanvas().refreshAllLayers()

        self.run_alg("inspect_video", {"VIDEO": videos[0], "GPX": gpx, "OFFSET_MS": self.offset_ms.value(),
                                       "MAX_DOP": self.max_dop.value(), "START": self.start_utc,
                                       "TRACK": self.sink("Trace GPS (%s)" % os.path.basename(videos[0]))},
                     "Verification du GPS", done, on_error=lambda e: self.ask_track(e, self.do_inspect))

    # ------------------------------------------------------------------ images --
    def _tab_images(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_hint("Dossier de JPEG geolocalises (issus de l'etape Video, ou deja positionnes). "
                            "Verifiez-les sur la carte, ecartez les images floues, puis passez a l'envoi."))
        form = QFormLayout()
        self.folder = _file_widget(QgsFileWidget.StorageMode.GetDirectory, "Dossier d'images")
        self.folder.fileChanged.connect(self._folder_changed)
        form.addRow("Dossier d'images :", self.folder)
        lay.addLayout(form)
        row = QHBoxLayout()
        b = QPushButton("Voir sur la carte")
        b.setToolTip("Charge track.geojson et images.geojson du dossier (fleches orientees selon le cap).")
        b.clicked.connect(self.do_load_folder)
        row.addWidget(b)
        self.btn_blur = QPushButton("Ecarter les images floues")
        self.btn_blur.setToolTip("Les images floues sont deplacees dans le sous-dossier _flous ; rien n'est supprime.")
        self.btn_blur.clicked.connect(self.do_blur)
        if not qt_sharpness.available():
            self.btn_blur.setEnabled(False)
            self.btn_blur.setToolTip("Necessite numpy (absent de cette installation de QGIS).")
        row.addWidget(self.btn_blur)
        lay.addLayout(row)
        btag = QPushButton("Decrire les objets des photos...")
        btag.setToolTip("Parcourir les photos, les taguer ou encadrer un objet. Les tags partent a l'envoi.")
        btag.clicked.connect(self.do_tag_photos)
        lay.addWidget(btag)
        lay.addLayout(self._view_row())
        other = QgsCollapsibleGroupBox("Images prises autrement (appareil photo, telephone...) : les positionner avec un GPX")
        other.setCollapsed(True)
        of = QFormLayout(other)
        lab = _hint("Si vos images portent deja leur position, ignorez ce bloc. Sinon, indiquez la trace GPX : "
                    "chaque image est rapprochee de la trace par son heure de prise de vue. Les originaux ne sont pas "
                    "modifies : le resultat est une copie dans un nouveau dossier.")
        of.addRow(lab)
        self.tag_gpx = _file_widget(QgsFileWidget.StorageMode.GetFile, "Trace GPX ou FIT", "Traces (*.gpx *.GPX *.fit *.FIT)", "file")
        of.addRow("Trace GPX :", self.tag_gpx)
        self.tag_tz = QDoubleSpinBox()
        self.tag_tz.setRange(-12, 14)
        self.tag_tz.setSingleStep(0.5)
        self.tag_tz.setSuffix(" h")
        self.tag_tz.setValue(datetime.now().astimezone().utcoffset().total_seconds() / 3600.0)
        self.tag_tz.setToolTip("Heure de l'appareil par rapport a UTC (France : +1 en hiver, +2 en ete).")
        of.addRow("Fuseau de l'heure des images :", self.tag_tz)
        self.tag_clock = QDoubleSpinBox()
        self.tag_clock.setRange(-3600, 3600)
        self.tag_clock.setSuffix(" s")
        self.tag_clock.setToolTip("Avance de l'horloge de l'appareil sur l'heure reelle (negatif = en retard).")
        of.addRow("Avance de l'horloge appareil :", self.tag_clock)
        self.tag_force = QCheckBox("Recalculer aussi les images deja positionnees")
        of.addRow("", self.tag_force)
        self.btn_tag = QPushButton("Positionner les images (cree une copie)")
        self.btn_tag.clicked.connect(self.do_geotag)
        of.addRow("", self.btn_tag)
        lay.addWidget(other)
        lay.addStretch(1)
        lay.addLayout(_next_button("3. Envoi \u2192", lambda: self.goto(TAB_SEND)))
        return w

    def _view_row(self):
        """Voir les photos, et quel fond de plan ajouter quand le projet n'en a aucun."""
        row = QHBoxLayout()
        b = QPushButton("Voir les photos")
        b.setToolTip("Ouvre le visualiseur : cliquez sur un point de la carte pour voir la photo.")
        b.clicked.connect(lambda _=False: self.open_viewer())
        row.addWidget(b)
        row.addStretch(1)
        row.addWidget(QLabel("Fond de plan si le projet n'en a pas :"))
        combo = QComboBox()
        for label, key in (("Plan IGN", "plan"), ("Photos aeriennes IGN", "ortho"), ("Aucun", "")):
            combo.addItem(label, key)
        combo.setCurrentIndex(max(0, combo.findData(QgsSettings().value(layers.BASEMAP_SETTING, "plan"))))
        combo.currentIndexChanged.connect(
            lambda _, c=combo: QgsSettings().setValue(layers.BASEMAP_SETTING, c.currentData()))
        row.addWidget(combo)
        return row

    def open_viewer(self, layer=None):
        """Panneau des photos, ancre a droite de la carte."""
        if not self.iface:
            return
        layer = layer or next(iter(photo_layers()[::-1]), None)
        if layer is None:
            self.warn("Aucune photo sur la carte : « Voir sur la carte » ou « Voir la sequence dans QGIS » d'abord.")
            return
        if self.viewer is None:
            self.viewer = PhotoViewer(self.iface, self.client, self.iface.mainWindow(), self.publish_layer)
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.viewer)
        self.viewer.show()
        self.viewer.set_layer(layer)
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
        d = self.folder.filePath().strip()
        if d and not self.title.text():
            self.title.setText(os.path.basename(os.path.normpath(d)))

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
                self.info("Couches chargees : %s." % ", ".join(got), Qgis.MessageLevel.Success, 4)
            else:
                self.warn("Pas de track.geojson / images.geojson dans ce dossier.")

    def do_blur(self):
        d = self._folder()
        if not d:
            return
        self.run_alg("filter_blur", {"FOLDER": d, "MIN_SCORE": 80.0, "RATIO": 0.5, "DRY_RUN": False}, "Nettete",
                     lambda res, ctx: self.info("Nettete : %d images, %d floues deplacees dans _flous/ (detail : sharpness.csv)."
                                                % (res["TOTAL"], res["REJECTED"]), Qgis.MessageLevel.Info), load=False)

    def do_tag_photos(self):
        d = self._folder()
        if not d:
            return
        if not service.jpeg_files(d):
            self.warn("Aucun JPEG dans ce dossier.")
            return
        if self.tagger is not None:
            self.tagger.close()
        try:
            self.tagger = PhotoTagger(d, self)
        except ValueError as e:
            self.warn("Fichier de tags illisible : %s" % e)
            return
        self.tagger.show()  # non modale : la carte reste utilisable pour selectionner des points

    def do_geotag(self):
        d = self._folder()
        gpx = self.tag_gpx.filePath().strip()
        if not d:
            return
        if not gpx or not os.path.exists(gpx):
            self.warn("Choisissez la trace GPX associee aux images.")
            return
        out = os.path.normpath(d) + "_geotagues"
        params = {"FOLDER": d, "GPX": gpx, "TZ": self.tag_tz.value(), "CLOCK_OFFSET": self.tag_clock.value(),
                  "OVERWRITE": self.tag_force.isChecked(), "OUTPUT_FOLDER": out,
                  "IMAGES": self.sink("Images positionnees (%s)" % os.path.basename(out))}

        def done(res, ctx):
            if res.get("TAGGED", 0) or os.path.isdir(out):
                self.folder.setFilePath(out)
                for lyr in QgsProject.instance().mapLayersByName("Images positionnees (%s)" % os.path.basename(out)):
                    self._show_layer(lyr, out)
            self.info("Images positionnees : %d (hors trace : %d). Copies dans %s (originaux intacts)."
                      % (res.get("TAGGED", 0), res.get("OUTSIDE", 0), out),
                      Qgis.MessageLevel.Success if not res.get("OUTSIDE") else Qgis.MessageLevel.Warning, 0)

        self.run_alg("geotag", params, "Positionnement des images", done)

    # ------------------------------------------------------------------- envoi --
    def _tab_send(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.send_summary = QLabel("")
        self.send_summary.setWordWrap(True)
        self.send_summary.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.send_summary)
        form = QFormLayout()
        self.title = QLineEdit()
        self.title.setPlaceholderText("nom de la sequence sur Panoramax")
        form.addRow("Titre de la sequence :", self.title)
        self.visibility = QComboBox()
        for label, _ in VISIBILITIES:
            self.visibility.addItem(label)
        self.visibility.setCurrentIndex(1)  # premier envoi : prudence
        self.visibility.setToolTip("Vous pourrez la modifier ensuite dans « Mes envois ».")
        form.addRow("Visibilite :", self.visibility)
        self.transport_mode = QComboBox()
        self.transport_mode.addItems(TRANSPORTS)
        self.transport_mode.setCurrentIndex(int(QgsSettings().value(SETTINGS + "transport_mode", 0)))
        form.addRow("Mode de deplacement :", self.transport_mode)
        self.seq_tags = QPlainTextEdit()
        self.seq_tags.setPlaceholderText("facultatif, un par ligne : cle=valeur (ex. osm|highway=cycleway)")
        self.seq_tags.setMaximumHeight(70)
        form.addRow("Tags de la sequence :", self.seq_tags)
        self.transport_mode.currentIndexChanged.connect(lambda _: self.refresh_send_summary())
        lay.addLayout(form)
        lay.addWidget(_hint("Le flou des visages et des plaques est applique par le serveur. Un envoi interrompu "
                            "reprend la ou il s'etait arrete."))
        self.btn_upload = QPushButton("Envoyer sur Panoramax")
        self.btn_upload.clicked.connect(self.do_upload)
        lay.addWidget(self.btn_upload)
        lay.addStretch(1)
        lay.addLayout(_next_button("4. Mes envois \u2192", lambda: self.goto(TAB_UPLOADS)))
        return w

    def refresh_send_summary(self):
        d = self.folder.filePath().strip() if hasattr(self, "folder") else ""
        url = normalize_url(self.instance.currentText())
        lines = []
        if d and os.path.isdir(d):
            n = len(service.jpeg_files(d))
            lines.append("%s <b>%d images</b> dans %s" % (OK if n else KO, n, d))
            if n and not os.path.exists(os.path.join(d, service.SHARPNESS_CSV)):
                lines.append("%s Nettete non verifiee (etape 2, « Ecarter les images floues »)." % TODO)
        else:
            lines.append("%s Aucun dossier d'images choisi (etape 2)." % KO)
        if d and os.path.isdir(d):
            try:
                n_tagged, n_boxes = tags.summary(d, [os.path.basename(f) for f in service.jpeg_files(d)])
                if n_tagged:
                    lines.append("%s Tags : %d photo(s), %d cadre(s)." % (OK, n_tagged, n_boxes))
            except ValueError as e:
                lines.append("%s Fichier de tags illisible : %s" % (KO, e))
        lines.append("%s Instance : %s &mdash; licence : %s" % (
            OK if self.store.load(url) else KO, url, licence_for(url) or "inconnue, verifiez les conditions du site"))
        if not self.store.load(url):
            lines.append("%s Non connecte : onglet Configuration." % KO)
        self.send_summary.setText("<br>".join(lines))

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
            self.warn("Non connecte a %s : onglet Configuration." % url)
            self.goto(TAB_CONFIG)
            return
        vis = VISIBILITIES[self.visibility.currentIndex()][1]
        licence = licence_for(url) or "inconnue : verifiez les conditions du site"
        note = "" if os.path.exists(os.path.join(d, service.SHARPNESS_CSV)) else "\n\nNettete non verifiee."
        mode = self.transport_mode.currentIndex()
        try:
            semantics = tags.sequence_tags(([""] + list(tags.TRANSPORTS))[mode], self.seq_tags.toPlainText())
            n_tagged, n_boxes = tags.summary(d, [os.path.basename(f) for f in files])
        except ValueError as e:
            self.warn(str(e))
            return
        QgsSettings().setValue(SETTINGS + "transport_mode", mode)
        note += "\n\nTags de la sequence : %s\nPhotos taguees : %d, cadres : %d" % (
            tags.format_tags(semantics) or "aucun", n_tagged, n_boxes)
        ok = QMessageBox.question(
            self, "Envoyer ?",
            "Envoyer %d images vers %s ?\n\nLicence appliquee par l'instance : %s\nVisibilite : %s%s"
            % (len(files), url, licence, vis or "defaut", note))
        if ok != QMessageBox.StandardButton.Yes:
            return
        title = self.title.text().strip() or os.path.basename(os.path.abspath(d))

        def done(res, ctx):
            self.info("Envoi termine (lot %s). Le serveur traite maintenant les images : suivez l'etat dans « Mes envois »."
                      % res.get("UPLOAD_SET"), Qgis.MessageLevel.Success, 0)
            if self.tabs.currentIndex() == TAB_SEND:
                self.goto(TAB_UPLOADS)
            self.refresh_uploads()

        self.run_alg("upload", {"FOLDER": d, "INSTANCE": inst, "TITLE": title,
                                "VISIBILITY": self.visibility.currentIndex(), "TRANSPORT": mode,
                                "TAGS": self.seq_tags.toPlainText()}, "Envoi des images", done, load=False)

    # ------------------------------------------------------------------ envois --
    def _tab_uploads(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Titre", "Cree (UTC)", "Images", "Etat", "Avancement", "Visibilite", "ID du lot"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.table)
        self.errors = QLabel("")
        self.errors.setWordWrap(True)
        self.errors.setStyleSheet("color: #c62828")
        lay.addWidget(self.errors)
        self.table.itemSelectionChanged.connect(self._show_errors)
        lay.addWidget(_hint("Le traitement par le serveur est suivi automatiquement : la liste se met a jour seule."))
        row = QHBoxLayout()
        for label, slot in (("Actualiser", self.refresh_uploads), ("Voir la sequence dans QGIS", self.do_show_sequence),
                            ("Relire les objets...", self.do_review),
                            ("Changer la visibilite...", self.do_visibility), ("Supprimer le lot...", self.do_delete)):
            b = QPushButton(label)
            b.clicked.connect(slot)
            row.addWidget(b)
        lay.addLayout(row)
        return w

    def refresh_uploads(self):
        inst = self.instance.currentText().strip()
        if not self.store.load(normalize_url(inst)):
            self.warn("Non connecte a %s : onglet Configuration." % normalize_url(inst))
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
            self._poll_errors = 0
            if self._pending():
                self._poll_timer.start()

        self.run_alg("list_uploads", {"INSTANCE": inst, "OUTPUT": "TEMPORARY_OUTPUT"}, "Liste des envois", done,
                     load=False)

    def _fill_table(self, rows):
        row = self.table.currentRow()
        selected = self.rows[row]["id"] if 0 <= row < len(self.rows) else None
        self.rows = rows
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, v in enumerate((r["titre"], r["cree"], r["images"], r["etat"], "", r["visibilite"], r["id"])):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
            self._show_progress(i)
            if r["id"] == selected:
                self.table.selectRow(i)
        self._show_errors()
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(COL_PROGRESS, 130)

    def _show_errors(self):
        """Motifs des rejets du lot choisi (et en info-bulle sur son etat)."""
        for i, r in enumerate(self.rows):
            item = self.table.item(i, COL_STATE)
            if item:
                item.setToolTip(r.get("erreurs", ""))
        row = self.table.currentRow()
        text = self.rows[row].get("erreurs", "") if 0 <= row < len(self.rows) else ""
        self.errors.setText("Images refusees par le serveur :\n" + text if text else "")
        self.errors.setVisible(bool(text))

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
                self.table.item(i, COL_STATE).setText(r["etat"])
                self._show_progress(i)
                if r["etat"] == "pret":
                    self.info("« %s » est pret sur Panoramax." % (r["titre"] or r["id"]), Qgis.MessageLevel.Success, 0)
                elif r["etat"].startswith("ERREURS"):
                    self.warn("« %s » : %s" % (r["titre"] or r["id"], r["erreurs"].split("\n")[0] or r["etat"]))
            self._show_errors()
            if not self._pending():
                self._poll_timer.stop()

        start(FuncTask("Panoramax : suivi des envois", work, done, silent=True))

    def _selected(self):
        r = self.table.currentRow()
        if r < 0 or r >= len(self.rows):
            self.bar.pushMessage("Panoramax", "Selectionnez d'abord un envoi dans la liste.", Qgis.MessageLevel.Info, 4)
            return None
        return self.rows[r]

    def do_show_sequence(self):
        row = self._selected()
        if not row:
            return
        if not row["sequences"]:
            self.warn("Pas de sequence associee (traitement en cours ou lot supprime).")
            return
        name = "Panoramax %s" % (row["titre"] or row["id"][:8])
        folder = row["dossier"] if row["dossier"] and os.path.isdir(row["dossier"]) else ""

        def done(res, ctx):
            for layer in QgsProject.instance().mapLayersByName(name)[-1:]:
                layer.setCustomProperty(layers.UPLOAD_PROPERTY, row["id"])
                layer.setCustomProperty(layers.TITLE_PROPERTY, row["titre"] or row["id"])
                layer.setCustomProperty(layers.VISIBILITY_PROPERTY, row["visibilite"])
                self._show_layer(layer, folder)
            self.info("Sequence chargee sur la carte.", Qgis.MessageLevel.Success, 4)

        self.run_alg("load_sequence", {"INSTANCE": self.instance.currentText().strip(), "UPLOAD_SET": row["id"],
                                       "OUTPUT": self.sink(name)}, "Lecture de la sequence", done)

    def do_review(self):
        row = self._selected()
        if not row:
            return
        if not row["sequences"]:
            self.warn("Pas de sequence associee (traitement en cours ou lot supprime).")
            return
        folder = row["dossier"]
        if not folder or not os.path.isdir(folder):
            folder = QFileDialog.getExistingDirectory(self, "Dossier des images de cet envoi")
            if not folder:
                return
        self.reviewer = Reviewer(folder, self.instance.currentText().strip(), row["id"], self.run_alg, self)
        self.reviewer.show()

    def do_visibility(self):
        row = self._selected()
        if not row:
            return
        labels = [l for l, v in VISIBILITIES if v]
        label, ok = QInputDialog.getItem(self, "Visibilite", "Nouvelle visibilite de « %s » :" % row["titre"], labels, 0, False)
        if not ok:
            return
        idx = labels.index(label)
        public = VISIBILITIES[1 + idx][1] == "anyone"
        if public and QMessageBox.question(
                self, "Publier ?", "Rendre ce lot (%s images) visible par tout le monde ?\n"
                "Les photos que vous avez masquees restent masquees." % row["images"]) != QMessageBox.StandardButton.Yes:
            return
        self._set_visibility(row["id"], idx)

    def publish_layer(self, layer, pictures, public):
        """Depuis le visualiseur : publie ou retire des photos (`pictures` vide : tout le lot)."""
        upload = str(layer.customProperty(layers.UPLOAD_PROPERTY))
        title = layer.customProperty(layers.TITLE_PROPERTY)
        lot_public = layer.customProperty(layers.VISIBILITY_PROPERTY, "") == "anyone"
        masked = sum(1 for f in layer.getFeatures() if str(f["visibility"]) == "owner-only")
        what = "%d photo(s)" % len(pictures) if pictures else "TOUT le lot (%d photos chargees)" % layer.featureCount()
        if public:
            text = "Rendre %s de « %s » visibles par tout le monde ?" % (what, title)
            if pictures and not lot_public:
                text += "\n\nLes autres photos du lot seront masquees : elles resteront visibles de vous seul."
            elif not pictures and masked:
                text += "\n\n%d photo(s) que vous aviez masquee(s) seront publiees aussi." % masked
        else:
            text = "Retirer %s de « %s » du public ? Elles resteront visibles de vous." % (what, title)
        if QMessageBox.question(self.viewer or self, "Publier ?" if public else "Retirer ?",
                                text) != QMessageBox.StandardButton.Yes:
            return

        def done(res, ctx):
            state = json.loads(res["RESULT"])
            column = layer.fields().indexOf("visibility")
            layer.dataProvider().changeAttributeValues(
                {f.id(): {column: state["pictures"].get(str(f["picture"]), str(f["visibility"]))}
                 for f in layer.getFeatures()})
            layer.setCustomProperty(layers.VISIBILITY_PROPERTY, state["visibility"])
            if self.viewer is not None:
                self.viewer.refresh_actions()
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
                self.viewer.refresh_actions()
            self.info("Visibilite modifiee.", Qgis.MessageLevel.Success, 4)
            self.refresh_uploads()

        self.run_alg("set_visibility", {"INSTANCE": self.instance.currentText().strip(), "UPLOAD_SET": upload,
                                        "VISIBILITY": idx, "CONFIRM": value == "anyone"}, "Visibilite", done, load=False)

    def do_delete(self):
        row = self._selected()
        if not row:
            return
        if QMessageBox.question(
                self, "Supprimer ?", "Supprimer « %s » (%s images) ?\n\nLe lot, ses images et ses sequences seront supprimes "
                "du serveur. Irreversible." % (row["titre"], row["images"])) != QMessageBox.StandardButton.Yes:
            return
        self.run_alg("delete_upload", {"INSTANCE": self.instance.currentText().strip(), "UPLOAD_SET": row["id"],
                                       "CONFIRM": True}, "Suppression",
                     lambda res, ctx: (self.info("Lot %s supprime." % row["id"], Qgis.MessageLevel.Success, 4), self.refresh_uploads()),
                     load=False)

class _MemoryStore:
    """Garde le jeton en memoire le temps du thread de connexion ; l'enregistrement se fait ensuite dans QGIS."""

    token = None

    def load(self, api_url):
        return self.token

    def save(self, api_url, token, token_id="", user=""):
        self.token = token

    def delete(self, api_url):
        self.token = None
