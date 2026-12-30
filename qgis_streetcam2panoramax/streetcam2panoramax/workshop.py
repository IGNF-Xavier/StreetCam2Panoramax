"""Fenetre « Photos » : voir, trier et publier les photos, saisir et relire leurs objets.

A gauche les familles et types (tires des listes de l'utilisateur), au centre la photo ou la grille d'un type, a droite
les actions. Avant envoi les cadres sont gardes a cote des images ; apres envoi tout passe par les algorithmes
`list_objects` et `edit_object`, une requete a la fois. « Confirmer » reste une note sur le poste.
"""
from __future__ import annotations

import json
import os

from qgis.core import QgsProcessingUtils, QgsProject
from qgis.PyQt.QtCore import QEvent, QPoint, QRect, QSize, QTimer, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QImage, QImageReader, QKeySequence, QPainter, QPen, QPixmap
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                                 QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QScrollArea,
                                 QSplitter, QStackedWidget, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

try:  # QGIS 4 : QShortcut a change de module
    from qgis.PyQt.QtGui import QShortcut
except ImportError:
    from qgis.PyQt.QtWidgets import QShortcut

from . import layers
from . import ui
from .help import HelpBox, Notice
from .ask import AskBar
from .core import catalog, objects, review, tags
from .lists_dialog import ListsDialog, lists_path
from .photos import ROLE, THUMB, PhotoActions, _value, layer_property, notes_folder
from .tag_dialog import ObjectForm, PhotoView, _button, _pos, map_selection

SEEN_FILE = "panoramax_relecture.json"  # cadres confirmes : memoire locale, rien n'est envoye
PHOTOS_FILE = "panoramax_avancement.json"  # photos declarees verifiees ou sans rien a saisir
PHOTO_FILTERS = (("Toutes les photos", None), ("À vérifier", (0, objects.TO_CHECK)),
                 ("Vérifiées", (0, objects.CHECKED)), ("Pas encore saisies", (1, objects.NOT_ENTERED)),
                 ("Saisies", (1, objects.ENTERED)), ("Rien à saisir", (1, objects.NOTHING)))
CHECK_TEXT = {objects.TO_CHECK: ("à vérifier", "#b26a00"), objects.CHECKED: ("vérifiée", "#2e7d32"),
              objects.NO_DETECTION: ("aucune détection", "#666666")}
ENTRY_TEXT = {objects.ENTERED: ("saisie", "#2e7d32"), objects.NOTHING: ("rien à saisir", "#666666"),
              objects.NOT_ENTERED: ("pas saisie", "#b26a00")}
ADD, CORRECT, DELETE = 0, 1, 2  # ordre du parametre ACTION de edit_object
STATES = (("À relire", objects.TODO), ("Tous les états", None), ("Confirmés", objects.DONE),
          ("Saisies", objects.MINE))
STATE_TEXT = {objects.TODO: "détecté par le serveur, à relire", objects.DONE: "confirmé", objects.MINE: "saisi"}


# ce que deviennent les descriptions, dit la ou on les saisit
SHARED = ("Une fois la campagne publi\u00e9e, vos descriptions sont "
          "visibles de tous : elles aident \u00e0 retrouver des photos, et les cadres peuvent servir \u00e0 entra\u00eener la "
          "reconnaissance automatique.<br>Un cadre d\u00e9signe un objet <b>dans la photo</b>, pas sur la carte. Pour saisir "
          "des objets g\u00e9olocalis\u00e9s \u00e0 partir de votre campagne publi\u00e9e, utilisez "
          "<a href='https://github.com/IGNF-Xavier/Panoramax2Vector'>Panoramax2Vector</a>.")

class ObjectsView(PhotoView):
    """La photo avec les cadres du type choisi, les autres objets en simples points. Un clic choisit un objet."""

    picked = pyqtSignal(float, float)  # pixels de l'image

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 260)
        self.current = []  # cadre de l'objet courant
        self.dots = []
        self.loupe = False
        self._hover = None  # position de la souris, en pixels du widget
        self.setMouseTracking(True)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.image.isNull():
            return
        p = QPainter(self)
        p.setPen(QPen(QColor("#222222"), 1))
        p.setBrush(QColor("#ffffff"))
        for box in self.dots:
            p.drawEllipse(self.to_widget((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), 4, 4)
        if len(self.current) == 4:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#ff6d00"), 4))
            p.drawRect(QRect(self.to_widget(*self.current[:2]), self.to_widget(*self.current[2:])))
        if self.loupe:
            self._paint_loupe(p)

    def loupe_source(self) -> QRect:
        """Zone agrandie : autour de la souris quand elle est sur la photo, sinon l'objet courant."""
        whole = QRect(0, 0, int(self.image.width() / self.scale), int(self.image.height() / self.scale))
        if self._hover is not None and self.target().contains(self._hover):
            x, y = self.to_image(self._hover)
            w = max(80, whole.width() // 10)
            return QRect(int(x - w / 2), int(y - w * 3 / 8), w, w * 3 // 4).intersected(whole)
        if len(self.current) != 4:
            return QRect()
        box = self.current
        margin = max(20, (box[2] - box[0]) // 5, (box[3] - box[1]) // 5)
        return QRect(QPoint(box[0] - margin, box[1] - margin),
                     QPoint(box[2] + margin, box[3] + margin)).intersected(whole)

    def _paint_loupe(self, p):
        source = self.loupe_source()
        if source.isEmpty():
            return
        size = source.size().scaled(QSize(self.width() * 2 // 5, self.height() // 2),
                                    Qt.AspectRatioMode.KeepAspectRatio)
        # dans le coin oppose a ce qu'on regarde, pour ne pas le cacher
        left = self.to_widget(source.center().x(), source.center().y()).x() > self.width() / 2
        place = QRect(QPoint(6 if left else self.width() - size.width() - 6, 6), size)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(place, self.image, QRect(int(source.x() * self.scale), int(source.y() * self.scale),
                                             int(source.width() * self.scale), int(source.height() * self.scale)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#ff6d00"), 2))
        p.drawRect(place)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self.loupe:
            self._hover = _pos(event)
            self.update()

    def leaveEvent(self, event):
        self._hover = None
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        click = self._start is not None and QRect(self._start, _pos(event)).normalized().width() < 6
        super().mouseReleaseEvent(event)
        if click:
            self.picked.emit(*self.to_image(_pos(event)))


class Timeline(QWidget):
    """Le parcours : plus une tranche est foncee, plus il y reste a relire. Cliquer pour y aller."""

    clicked = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.values, self.count, self.index = [], 0, 0
        self.setFixedHeight(18)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_data(self, values, count, index):
        self.values, self.count, self.index = values, count, index
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        step = self.width() / max(1, len(self.values))
        for i, value in enumerate(self.values):
            color = QColor("#e08600")
            color.setAlphaF(0.12 + 0.88 * value)
            p.fillRect(QRect(int(i * step), 0, max(1, int(step) - 1), self.height()), color)
        if self.count:
            x = int((self.index + 0.5) * self.width() / self.count)
            p.fillRect(QRect(x - 1, 0, 3, self.height()), QColor(ui.BLUE))

    def mousePressEvent(self, event):
        if self.count:
            self.clicked.emit(min(self.count - 1, max(0, int(_pos(event).x() * self.count / max(1, self.width())))))


class Workshop(PhotoActions, QDialog):
    def __init__(self, folder="", parent=None, instance="", upload_set="", run_alg=None, layer=None, host=None):
        super().__init__(parent)
        self.host = host  # panneau de l'assistant : publication, retrait de photos, calage, carte
        self.dock = None  # volet QGIS qui contient la vue ; sans lui, c'est une fenetre
        self.instance, self.run_alg = instance, run_alg
        self.folder, self.has_folder, self.upload_set, self.server = "", False, "", False
        self.layer, self.tool, self.marker = None, None, None
        self.files, self.names, self.ids, self.items = [], [], [], []
        self.index, self.uid, self.kind = 0, "", None
        self._found = []
        self._cache, self._wanted, self._context = {}, None, None
        self._queue, self._total, self._undo = [], 0, []
        self._families_off, self._ids, self._loaded_once = set(), {}, False
        self._photo_tags = {}
        self.setWindowFlags(Qt.WindowType.Window)  # fenetre ordinaire : agrandissable, deplacable sur un autre ecran
        self.resize(1400, 820)
        self._build()
        self._shortcuts()
        QgsProject.instance().layersWillBeRemoved.connect(self._layers_removed)
        self.set_context(folder, upload_set, layer)
        ui.dress(self)

    def set_context(self, folder="", upload_set="", layer=None):
        """Change de photos : un dossier, une couche de la carte, ou un lot envoye."""
        context = (os.path.normcase(os.path.normpath(folder)) if folder else "", upload_set,
                   layer.id() if layer is not None else "")
        if context == self._context:
            self.reload_photos()
            return
        same_lot = self._context is not None and self._context[:2] == context[:2] and bool(context[0] or upload_set)
        self._context = context
        self.has_folder = bool(folder) and os.path.isdir(folder)
        self.folder = folder if self.has_folder else notes_folder(upload_set)
        self.upload_set = upload_set
        self.server = bool(upload_set) and self.run_alg is not None
        self.watch_layer(layer)
        if not same_lot:
            self._found, self._ids, self._loaded_once = [], {}, False
            self._queue, self._undo, self.kind = [], [], None
        self.index, self.uid = 0, ""
        self.stack.setCurrentIndex(0)  # nouvelles photos : on repart de la vue par photo
        self.tabs.setCurrentIndex(0)
        title = layer_property(layer, layers.TITLE_PROPERTY) or (
            os.path.basename(os.path.normpath(folder)) if folder else layer.name() if layer is not None else "")
        self.setWindowTitle("StreetCam2Panoramax · Photos : %s" % title)
        self._apply_mode()
        self.read_photos()
        self.refresh()
        if self.server and not same_lot:
            self.reload()

    def set_layer(self, layer, feature_id=None):
        """Photos d'une couche de la carte, en se placant sur `feature_id`."""
        if layer is None:
            return
        self.set_context(layer_property(layer, layers.FOLDER_PROPERTY),
                         layer_property(layer, layers.UPLOAD_PROPERTY), layer)
        if feature_id in self.ids:
            self.show_photo(self.ids.index(feature_id))

    def _apply_mode(self):
        """Ce qui n'a de sens qu'apres l'envoi, ou qu'avant."""
        server = self.server
        self.state.setVisible(server)
        self.state.blockSignals(True)
        self.state.setCurrentIndex(0 if server else 1)
        self.state.blockSignals(False)
        for b in (self.btn_confirm, self.btn_undo, self.btn_checked, self.btn_reload):
            b.setVisible(server)
        self.btn_clear.setVisible(not server)
        for b in (self.tag_choice, self.btn_untag):
            b.setVisible(server)
        if self.form.hide_detected == server:
            self.form.hide_detected = not server
            self.form.reload_lists()
        self.photo_filter.blockSignals(True)
        self.photo_filter.clear()
        for text, value in PHOTO_FILTERS:
            if server or not value or value[0] == 1:
                self.photo_filter.addItem(text, value)
        self.photo_filter.blockSignals(False)
        editable = server or (self.has_folder and not self.upload_set)
        self.form.setEnabled(editable)
        for b in (self.btn_correct, self.btn_delete, self.btn_photo, self.btn_points, self.btn_clear):
            b.setEnabled(editable)
        self.status.setText("Tracez un cadre sur la photo pour ajouter un objet oublié." if server else
                            "Choisissez l'objet à droite, puis tracez son cadre sur la photo." if editable else "")
        self._count_selection()

    # -- construction ---------------------------------------------------------
    def _build(self):
        lay = QVBoxLayout(self)
        self.ask_bar = AskBar()
        lay.addWidget(self.ask_bar)
        split = QSplitter()
        lay.addWidget(split, 1)

        left = QWidget()
        col = QVBoxLayout(left)
        col.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Chercher un type…")
        self.search.textChanged.connect(lambda _: self._fill_tree())
        col.addWidget(self.search)
        self.state = QComboBox()
        for text, value in STATES:
            self.state.addItem(text, value)
        self.state.currentIndexChanged.connect(lambda _: self.refresh())
        col.addWidget(self.state)
        self.tree = QTreeWidget()  # ses ascenseurs apparaissent des que la liste depasse
        self.tree.setHeaderLabels(["Famille / type", "Nb"])
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.itemClicked.connect(self._tree_clicked)
        self.tree.itemChanged.connect(self._family_toggled)
        col.addWidget(self.tree, 1)
        hint = ui.Label("Décochez les familles à laisser de côté.")
        hint.setWordWrap(True)
        col.addWidget(hint)
        col.addWidget(_button("Modifier les familles et types…", self.edit_lists))
        split.addWidget(left)

        middle = QWidget()
        col = QVBoxLayout(middle)
        col.setContentsMargins(0, 0, 0, 0)
        views = QHBoxLayout()
        self.by_photo = _button("Par photo", lambda: self.show_view(0))
        self.by_type = _button("Par type d'objet", lambda: self.show_view(1))
        self.all_photos = _button("Toutes les photos", lambda: self.show_view(2))
        for b in (self.by_photo, self.by_type, self.all_photos):
            b.setCheckable(True)
            views.addWidget(b)
        views.addStretch(1)
        self.title = ui.Label("")
        self.title.setWordWrap(True)  # sur une ligne, il elargissait la colonne et coupait le volet de droite
        views.addWidget(self.title, 1)
        col.addLayout(views)
        state_row = QHBoxLayout()
        self.photo_state = ui.Label("")
        self.photo_state.setWordWrap(True)
        state_row.addWidget(self.photo_state, 1)
        self.btn_checked = _button("Photo vérifiée", self.mark_checked)
        self.btn_nothing = _button("Rien à saisir ici", self.mark_nothing)
        for b in (self.btn_checked, self.btn_nothing):
            b.setCheckable(True)
            state_row.addWidget(b)
        self.photo_filter = QComboBox()
        self.photo_filter.setToolTip("« Précédente » et « Suivante » ne passent que par ces photos.")
        state_row.addWidget(self.photo_filter)
        col.addLayout(state_row)
        self.progress = ui.Label("")
        self.progress.setWordWrap(True)
        col.addWidget(self.progress)
        self.stack = QStackedWidget()
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.view = ObjectsView()
        self.view.drawn.connect(self.add_box)
        self.view.picked.connect(self.pick)
        pl.addWidget(self.view, 1)
        nav = QHBoxLayout()
        nav.addWidget(_button("◀ Précédente", lambda: self.step(-1)))
        nav.addWidget(_button("Suivante ▶", lambda: self.step(1)))
        self.dots_on = QCheckBox("Autres objets en points")
        self.dots_on.setChecked(True)
        self.bare = QCheckBox("Sans cadres (H)")
        self.loupe_on = QCheckBox("Loupe (L)")
        for box in (self.dots_on, self.bare, self.loupe_on):
            box.toggled.connect(lambda _: self.show_photo(self.index))
            nav.addWidget(box)
        nav.addStretch(1)
        pl.addLayout(nav)
        self.stack.addWidget(page)
        self.grid = QListWidget()
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setIconSize(THUMB)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.grid.itemSelectionChanged.connect(self._selection_changed)
        self.grid.itemDoubleClicked.connect(lambda item: self.open_object(item.data(ROLE), view=0))
        self.grid.verticalScrollBar().valueChanged.connect(lambda _: self._thumbs.start())
        self.stack.addWidget(self.grid)
        self.album = self._build_album()
        self.stack.addWidget(self.album)
        col.addWidget(self.stack, 1)
        self.timeline = Timeline()
        self.timeline.clicked.connect(self.show_photo)
        col.addWidget(self.timeline)
        split.addWidget(middle)

        right = QWidget()
        col = QVBoxLayout(right)
        self.info = ui.Label()
        self.info.setWordWrap(True)
        self.info.linkActivated.connect(self.show_everything)
        col.addWidget(HelpBox("objets"))
        self.shared = Notice("objets", "Descriptions partag\u00e9es avec Panoramax", SHARED)
        col.addWidget(self.shared)
        col.addWidget(self.info)
        self.btn_confirm = _button("Confirmer (Entrée)", self.confirm)
        self.btn_correct = _button("Corriger avec la description ci-dessous", self.correct)
        self.btn_delete = _button("Supprimer (Suppr)", self.remove)
        self.btn_next = _button("Objet suivant (N)", self.next_object)
        self.btn_undo = _button("Annuler la dernière confirmation", self.undo)
        for b in (self.btn_confirm, self.btn_correct, self.btn_delete, self.btn_next, self.btn_undo):
            col.addWidget(b)
        self.select_all = _button("Cocher toute la grille", lambda: self.grid.selectAll())
        col.addWidget(self.select_all)
        self.form = ObjectForm(hide_detected=True)
        self.form.on_lists = self._lists_changed
        self.form.lists_button.hide()  # le meme bouton est sous l'arbre
        col.addWidget(self.form)
        self.apply_title = ui.Label("Décrire une photo entière, sans cadre :")
        self.apply_title.setWordWrap(True)
        ui.heading(self.apply_title)
        col.addWidget(self.apply_title)
        self.btn_photo = _button("Cette photo", self.add_to_photo)
        self.btn_points = _button("Les photos sélectionnées sur la carte", self.add_to_selection)
        self.apply_hint = ui.Label("Pour en viser plusieurs, sélectionnez-les sur la carte avec l'outil de sélection "
                                 "de QGIS.")
        self.apply_hint.setWordWrap(True)
        self.apply_hint.setStyleSheet("color: #3f465a;")
        self.btn_clear = _button("Retirer tout de cette photo", self.clear_photo)
        for b in (self.btn_photo, self.btn_points):
            col.addWidget(b)
        col.addWidget(self.apply_hint)
        self.tag_choice = QComboBox()  # photo deja envoyee : ses tags, pour en retirer un
        self.btn_untag = _button("Retirer ce tag de la photo", self.untag)
        col.addWidget(self.tag_choice)
        col.addWidget(self.btn_untag)
        canvas = getattr(getattr(self.host, "iface", None), "mapCanvas", lambda: None)()
        if canvas is not None:
            canvas.selectionChanged.connect(self._count_selection)
        col.addSpacing(self.fontMetrics().height() * 2)  # le retrait, a l'ecart des ajouts
        col.addWidget(self.btn_clear)
        self.btn_reload = _button("Relire le serveur", self.reload)
        col.addWidget(self.btn_reload)
        col.addStretch(1)
        self.tabs = QTabWidget()
        for page, label in ((right, "Objets"), (self._build_photo_tab(), "Tri et publication")):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.tabs.addTab(scroll, label)
        ui.fit_tabs(self.tabs)
        split.addWidget(self.tabs)
        self.tabs.currentChanged.connect(lambda _: QTimer.singleShot(0, self._fit_panel))
        split.setStretchFactor(1, 1)
        split.setSizes([290, 760, 350])
        self.split = split

        self.status = ui.Label("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self._thumbs = QTimer(self)
        self._thumbs.setSingleShot(True)
        self._thumbs.setInterval(30)
        self._thumbs.timeout.connect(lambda: (self.load_thumbnails(), self.load_album_thumbnails()
                                              if self.stack.currentIndex() == 2 else None))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self._fit_panel)

    def _fit_panel(self):
        """Ancree en bas, la vue est etroite : le volet de droite garde sa largeur, pris sur la photo.

        Pas de largeur minimale : sur un petit ecran, la vue doit pouvoir rester etroite.
        """
        page = self.tabs.currentWidget()
        need = page.widget().minimumSizeHint().width() + page.verticalScrollBar().sizeHint().width() + 8
        sizes = self.split.sizes()
        for index in (1, 0):  # d'abord la photo, puis l'arbre : chacun jusqu'a sa largeur minimale
            give = min(need - sizes[2], sizes[index] - self.split.widget(index).minimumSizeHint().width())
            if give > 0:
                sizes[index] -= give
                sizes[2] += give
        if sizes != self.split.sizes():
            self.split.setSizes(sizes)

    def _shortcuts(self):
        # actifs seulement quand on travaille dans la vue : ancree, elle partage la fenetre de QGIS
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.view.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        for key, slot in (("Left", lambda: self.step(-1)), ("Right", lambda: self.step(1)), ("N", self.next_object),
                          ("Return", self.confirm), ("Delete", self.remove), ("H", self.bare.toggle),
                          ("L", self.loupe_on.toggle)):
            shortcut = QShortcut(QKeySequence(key), self, slot)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

    # -- donnees --------------------------------------------------------------
    def reload(self):
        self.info.setText("Lecture du serveur…")
        lot = self.upload_set

        def done(res, ctx):
            if lot == self.upload_set:
                self._loaded(res, ctx)
            elif self.server:  # on a change de lot entre-temps
                self.reload()

        self.run_alg("list_objects", {"INSTANCE": self.instance, "UPLOAD_SET": lot, "OUTPUT": "TEMPORARY_OUTPUT"},
                     "Lecture des objets", done, load=False)

    def _loaded(self, res, ctx):
        layer = QgsProcessingUtils.mapLayerFromString(res["OUTPUT"], ctx)
        found = []
        for f in (layer.getFeatures() if layer else []):
            wanted = str(f["tags"])
            found.append({"collection": f["collection"], "picture": f["picture"], "annotation": f["annotation"],
                          "file": f["file"], "tags": wanted, "source": f["source"],
                          "box": [int(v) for v in str(f["box"]).split(",")], "confidence": int(f["confidence"]),
                          "semantics": [{"key": k, "value": v} for k, v in
                                        (tags._split(t) for t in wanted.split(" ; ") if t)]})
        self._ids = json.loads(res["PICTURES"])
        self._photo_tags = json.loads(res["TAGS"])
        self._found = found
        if not self._loaded_once:
            items = self._read()
            # « À relire » cacherait les objets saisis soi-meme ; sans rien a relire, il ne montrerait rien
            if any(o["source"] != "auto" for o in items) or not any(o["state"] == objects.TODO for o in items):
                self.state.setCurrentIndex(1)  # « Tous les états »
        self._loaded_once = True
        self.refresh()
        QTimer.singleShot(0, self._fit_panel)  # la relecture ajoute des commandes : la largeur change
        if not found:
            self.status.setText("Aucun objet pour l'instant : la détection du serveur peut prendre plusieurs jours.")

    def _seen(self):
        path = os.path.join(self.folder, SEEN_FILE)
        if not os.path.exists(path):
            return set()
        with open(path, encoding="utf-8") as f:
            return set(json.load(f))

    def _save_seen(self, seen):
        with open(os.path.join(self.folder, SEEN_FILE), "w", encoding="utf-8") as f:
            json.dump(sorted(seen), f)

    def _layer_objects(self):
        if self.layer is None or self.layer.fields().indexOf("annotations") < 0:
            return []
        out = []
        for f in self.layer.getFeatures():
            try:
                annotations = json.loads(str(f["annotations"] or "[]"))
            except ValueError:
                continue
            for i, a in enumerate(annotations):
                out.append({"annotation": a.get("id") or "%s#%d" % (f.id(), i), "file": str(f["file"]),
                            "collection": "", "picture": "", "box": review.bbox(a.get("shape")),
                            "semantics": a.get("semantics") or [], "confidence": -1, "source": "saisie"})
        return out

    def _read(self):
        if self.server:
            found = objects.from_server(self._found, self._seen())
        elif self.has_folder and not self.upload_set:
            found = objects.from_folder(tags.load(self.folder))
        else:  # sequence chargee sans son lot : les objets de la couche, en lecture seule
            found = objects.from_server(self._layer_objects(), set())
        present = set(self.names)  # une photo retiree de l'envoi ne se montre plus
        return [o for o in found if o["file"] in present]

    def shown(self, kind=None):
        """Objets des familles cochees et de l'etat choisi (du type `kind` s'il est donne)."""
        families = {o["family"] for o in self.items} - self._families_off
        return objects.select(self.items, families, kind, self.state.currentData())

    def refresh(self):
        self.items = self._read()
        if self.kind and not self.shown(self.kind):
            self.kind = None
        self._fill_tree()
        self._fill_grid()
        self.show_view(self.stack.currentIndex())
        self.show_photo(self.index)

    # -- avancement -----------------------------------------------------------
    def _marks(self):
        path = os.path.join(self.folder, PHOTOS_FILE)
        data = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        return {key: set(data.get(key, [])) for key in ("verifiees", "sans_objet")}

    def _toggle_mark(self, key):
        if not self.names:
            return False
        marks, name = self._marks(), self.names[self.index]
        marks[key] ^= {name}
        with open(os.path.join(self.folder, PHOTOS_FILE), "w", encoding="utf-8") as f:
            json.dump({k: sorted(v) for k, v in marks.items()}, f)
        return name in marks[key]

    def status_of_photos(self):
        marks = self._marks()
        tagged = [n for n, e in tags.load(self.folder).items() if e.get("semantics")]
        return objects.photo_status(self.names, self.items, tagged, marks["verifiees"], marks["sans_objet"])

    def mark_checked(self):
        """Declare la photo verifiee : confirme ses detections restantes. Un second clic retire la marque."""
        if not self.names:
            return
        todo = [o["uid"] for o in self.items if o["file"] == self.names[self.index] and o["state"] == objects.TODO]
        if todo:
            self._save_seen(self._seen() | set(todo))
            self._undo.append(todo)
            if self.names[self.index] not in self._marks()["verifiees"]:
                self._toggle_mark("verifiees")
            self.refresh()
            self.status.setText("Photo vérifiée : %d détection(s) confirmée(s)." % len(todo))
        else:
            on = self._toggle_mark("verifiees")
            self.show_photo(self.index)
            self.status.setText("Photo vérifiée." if on else "Marque retirée.")

    def mark_nothing(self):
        on = self._toggle_mark("sans_objet")
        self.show_photo(self.index)
        self.status.setText("Notée « rien à saisir »." if on else "Marque retirée.")

    def _show_status(self):
        status = self.status_of_photos()
        check, entry = status[self.names[self.index]]
        parts = []
        if self.server:
            parts.append("Détections : <b style='color:%s'>%s</b>" % CHECK_TEXT[check][::-1])
        parts.append("Saisie : <b style='color:%s'>%s</b>" % ENTRY_TEXT[entry][::-1])
        self.photo_state.setText(" · ".join(parts))
        self.btn_checked.setChecked(check == objects.CHECKED)
        self.btn_nothing.setChecked(entry == objects.NOTHING)
        self.btn_nothing.setEnabled(entry != objects.ENTERED)
        values = list(status.values())
        count = lambda rank, value: sum(v[rank] == value for v in values)  # noqa: E731
        text = []
        if self.server:
            text.append("Vérification : %d à vérifier, %d vérifiée(s), %d sans détection"
                        % (count(0, objects.TO_CHECK), count(0, objects.CHECKED), count(0, objects.NO_DETECTION)))
        text.append("Saisie : %d saisie(s), %d rien à saisir, %d pas encore"
                    % (count(1, objects.ENTERED), count(1, objects.NOTHING), count(1, objects.NOT_ENTERED)))
        self.progress.setText("<span style='color:#3f465a'>%s · sur %d photo(s)</span>"
                              % (" — ".join(text), len(values)))

    def step(self, way):
        """Photo suivante ou precedente parmi celles du filtre d'avancement."""
        wanted = self.photo_filter.currentData()
        status = self.status_of_photos() if wanted else {}
        i = self.index + way
        while 0 <= i < len(self.names):
            if not wanted or status[self.names[i]][wanted[0]] == wanted[1]:
                self.show_photo(i)
                return
            i += way
        self.status.setText("Pas d'autre photo « %s » dans ce sens." % self.photo_filter.currentText()
                            if wanted else "Bout du parcours.")

    # -- arbre des types ------------------------------------------------------
    def _fill_tree(self):
        wanted = self.search.text().strip().lower()
        state = self.state.currentData()
        position = self.tree.verticalScrollBar().value()
        opened = {self.tree.topLevelItem(i).data(0, ROLE) for i in range(self.tree.topLevelItemCount())
                  if self.tree.topLevelItem(i).isExpanded()}
        first = not self.tree.topLevelItemCount()
        self.tree.blockSignals(True)
        self.tree.clear()
        for family, kinds in objects.counts(objects.select(self.items, state=state)).items():
            rows = [(k, c) for k, c in kinds.items() if wanted in k.lower() or wanted in family.lower()]
            if not rows:
                continue
            top = QTreeWidgetItem([family, str(sum(c[0] for _, c in rows))])
            top.setData(0, ROLE, family)
            top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            top.setCheckState(0, Qt.CheckState.Unchecked if family in self._families_off else Qt.CheckState.Checked)
            self.tree.addTopLevelItem(top)
            for name, count in sorted(rows, key=lambda r: (-r[1][0], r[0])):
                child = QTreeWidgetItem([name, str(count[0])])
                child.setData(0, ROLE, (family, name))
                top.addChild(child)
                if self.kind == (family, name):
                    self.tree.setCurrentItem(child)
            top.setExpanded(bool(wanted) or family in opened or (first and len(kinds) <= 12)
                            or bool(self.kind and self.kind[0] == family))
        self.tree.blockSignals(False)
        self.tree.verticalScrollBar().setValue(position)

    def _family_toggled(self, item, column):
        family = item.data(0, ROLE)
        if isinstance(family, str):
            if item.checkState(0) == Qt.CheckState.Checked:
                self._families_off.discard(family)
            else:
                self._families_off.add(family)
            self.show_photo(self.index)

    def _tree_clicked(self, item, column=0):
        data = item.data(0, ROLE)
        if not data or isinstance(data, str):
            return
        self.choose(tuple(data))

    def choose(self, kind):
        """Met un type en avant : ses cadres sur la photo, ses vignettes dans la grille."""
        self.kind = kind
        self._fill_grid()
        here = self.shown(kind)
        if here and self.stack.currentIndex() == 0:
            found = objects.following(here, self.names, self.names[self.index] if self.names else "")
            self.open_object(found["uid"])
        else:
            self.show_photo(self.index)

    def _tree_menu(self, point):
        item = self.tree.itemAt(point)
        data = item.data(0, ROLE) if item else None
        if not data or isinstance(data, str):
            return
        menu = QMenu(self)
        action = menu.addAction("Ranger « %s » dans une famille et un type…" % data[1])
        if menu.exec(self.tree.viewport().mapToGlobal(point)) == action:
            family, ok = QInputDialog.getItem(self, "Famille", "Famille (existante ou nouvelle) :",
                                              list(catalog.CATALOG), 0, True)
            if not ok or not family.strip():
                return
            name, ok = QInputDialog.getText(self, "Type", "Nom du type :", text=data[1])
            if ok and name.strip():
                self.file_as(tuple(data), family.strip(), name.strip())

    def file_as(self, kind, family, name):
        """Ajoute aux listes de l'utilisateur le tag des objets de `kind`, sous (famille, type)."""
        found = objects.select(self.items, kind=kind)
        if not found:
            return
        plain = [t for t in found[0]["semantics"] if not review.is_qualifier(t["key"])]
        key = plain[0]["key"].split("|", 1)[-1]
        known = [b.split("=", 1)[0] for names in catalog.CATALOG.values() for b, _ in names.values()]
        key = next((t["key"].split("|", 1)[-1] for t in plain if t["key"].split("|", 1)[-1] in known), key)
        value = next(t["value"] for t in plain if t["key"].split("|", 1)[-1] == key)
        try:
            catalog.save(lists_path(), catalog.to_rows() + [[family, name, "%s=%s" % (key, value), "", "", ""]])
        except (ValueError, OSError) as e:
            self.status.setText(str(e))
            return
        self.kind = (family, name)
        self.form.reload_lists()
        self.refresh()
        self.status.setText("« %s » est rangé dans %s / %s. Vous pouvez le modifier dans les listes."
                            % (value, family, name))

    def edit_lists(self):
        if ListsDialog(self).exec():
            self.form.reload_lists()
            self._lists_changed()

    def _lists_changed(self):
        self.kind = None
        self.tree.clear()
        self.refresh()

    # -- photo ----------------------------------------------------------------
    def show_view(self, index):
        self.stack.setCurrentIndex(index)
        for i, b in enumerate((self.by_photo, self.by_type, self.all_photos)):
            b.setChecked(i == index)
        self.select_all.setVisible(index == 1)
        self.tabs.setCurrentIndex(1 if index == 2 else 0)  # les actions qui vont avec la vue
        if index:
            self._thumbs.start()
        self._describe()

    def _on_photo(self):
        name = self.names[self.index] if self.names else ""
        return [o for o in self.shown() if o["file"] == name]

    def show_photo(self, index):
        if not self.names:
            self.info.setText("Aucune photo.")
            self.photo_info.setText("Aucune photo. Cliquez sur un point de la carte.")
            self.title.setText("")
            self.view.image, self.view.boxes, self.view.current, self.view.dots = QImage(), [], [], []
            self.view.update()
            self.refresh_actions()
            return
        previous, self.index = self.index, max(0, min(index, len(self.names) - 1))
        if previous != self.index:
            self.ask_bar.dismiss()  # la question portait sur les objets de la photo quittee
        name = self.names[self.index]
        here = self._on_photo()
        current = next((o for o in here if o["uid"] == self.uid), None)
        if current is None:
            current = next((o for o in here if (o["family"], o["kind"]) == self.kind), here[0] if here else None)
        self.uid = current["uid"] if current else ""
        of_kind = [o for o in here if not self.kind or (o["family"], o["kind"]) == self.kind]
        bare = self.bare.isChecked()
        self.view.loupe = self.loupe_on.isChecked()
        self.view.current = current["box"] if current and not bare else []
        self.view.dots = [o["box"] for o in here if o not in of_kind] if self.dots_on.isChecked() and not bare else []
        self.view.boxes = [] if bare else [(o["box"], "") for o in of_kind]
        f = self.feature()
        when = str(_value(f, "utc") or _value(f, "datetime"))[:19].replace("T", " ")
        heading = _value(f, "heading", None)
        self.photo_info.setText("%s  (%d / %d)%s%s" % (
            name, self.index + 1, len(self.names), " - %s UTC" % when if when else "",
            " - cap %d\u00b0" % round(float(heading)) if heading is not None and float(heading) >= 0 else ""))
        self.load_image()
        hidden = self._hidden_here()
        self.title.setText("%s  (%d / %d) · %d objet(s)%s" % (name, self.index + 1, len(self.names), len(here),
                                                          ", %d masqué(s)" % hidden if hidden else ""))
        self.timeline.set_data(objects.density(self.shown(), self.names, 120), len(self.names), self.index)
        self._show_status()
        self.mark_on_map()
        self.refresh_actions()
        self._describe()
        if self.server:
            self._fill_tags()
            self._count_selection()

    def current(self):
        return next((o for o in self.items if o["uid"] == self.uid), None)

    def open_object(self, uid, view=None):
        found = next((o for o in self.items if o["uid"] == uid), None)
        if not found:
            return
        self.uid = uid
        if view is not None:
            self.kind = (found["family"], found["kind"])
            self._fill_grid()
            self.show_view(view)
        self.show_photo(self.names.index(found["file"]) if found["file"] in self.names else self.index)

    def pick(self, x, y):
        inside = [o for o in self._on_photo()
                  if len(o["box"]) == 4 and o["box"][0] <= x <= o["box"][2] and o["box"][1] <= y <= o["box"][3]]
        if inside:
            found = min(inside, key=lambda o: (o["box"][2] - o["box"][0]) * (o["box"][3] - o["box"][1]))
            self.kind = (found["family"], found["kind"])
            self._fill_tree()
            self._fill_grid()
            self.open_object(found["uid"])

    def next_object(self):
        here = self.shown(self.kind)
        found = objects.following(here, self.names, self.names[self.index] if self.names else "", self.uid)
        if found:
            self.open_object(found["uid"])
        else:
            self.status.setText("Plus aucun objet dans cette sélection.")

    def _describe(self):
        if self.stack.currentIndex() == 1:
            n = len(self.grid.selectedItems())
            name = "%s / %s" % self.kind if self.kind else "Choisissez un type à gauche"
            self.info.setText("<b>%s</b><br>%d vignette(s), %d cochée(s). Double-clic : ouvrir la photo."
                              % (name, self.grid.count(), n))
            return
        o = self.current()
        if not o:
            hidden = self._hidden_here()
            if not hidden:
                self.info.setText("Aucun objet sur cette photo.")
                return
            why = []
            if self.state.currentData() is not None:
                why.append("le filtre « %s »" % self.state.currentText())
            if self._families_off:
                why.append("les familles décochées")
            self.info.setText("<b>%d objet(s) masqué(s)</b> sur cette photo par %s.<br><a href='all'>Tout montrer</a>"
                              % (hidden, " et ".join(why) or "la sélection"))
            return
        sure = " (%d %%)" % o["confidence"] if (o["confidence"] or -1) >= 0 else ""
        self.info.setText("<b>%s / %s</b><br>%s%s<br><span style='color:#3f465a'>%s</span>"
                          % (o["family"], o["kind"], STATE_TEXT[o["state"]], sure, tags.format_tags(o["semantics"])))

    def _hidden_here(self):
        """Objets de la photo que le filtre d'etat ou les familles decochees ne montrent pas."""
        name = self.names[self.index] if self.names else ""
        return sum(o["file"] == name for o in self.items) - len(self._on_photo())

    def show_everything(self, _link=""):
        self._families_off.clear()
        self.state.setCurrentIndex(1)  # « Tous les états »
        self.refresh()

    # -- grille ---------------------------------------------------------------
    def _fill_grid(self):
        self.grid.blockSignals(True)
        self.grid.clear()
        blank = QPixmap(THUMB)
        blank.fill(QColor("#dddddd"))
        for o in objects.ordered(self.shown(self.kind) if self.kind else [], self.names):
            item = QListWidgetItem(QIcon(blank), "%s%s" % ("✔ " if o["state"] == objects.DONE else "",
                                                          o["file"]))
            item.setData(ROLE, o["uid"])
            item.setSizeHint(QSize(THUMB.width() + 12, THUMB.height() + 30))
            self.grid.addItem(item)
        self.grid.blockSignals(False)
        self._thumbs.start()

    def load_thumbnails(self, limit=12):
        """Decoupe les vignettes visibles, quelques-unes a la fois pour ne jamais figer la fenetre."""
        if self.stack.currentIndex() != 1:
            return
        area = self.grid.viewport().rect()
        by_uid = {o["uid"]: o for o in self.items}
        done = 0
        for row in range(self.grid.count()):
            item = self.grid.item(row)
            if item.data(ROLE + 1) or not self.grid.visualItemRect(item).intersects(area):
                continue
            if done >= limit:
                self._thumbs.start()
                return
            o = by_uid.get(item.data(ROLE))
            if o:
                item.setIcon(QIcon(self.crop(o)))
            item.setData(ROLE + 1, True)
            done += 1

    def crop(self, o):
        """Le cadre de l'objet et un peu de son entourage, decoupe sans charger toute la photo en grand."""
        path = self.files[self.names.index(o["file"])]
        if not path:  # image absente de ce poste : pas de decoupe
            blank = QPixmap(THUMB)
            blank.fill(QColor("#dddddd"))
            return blank
        reader = QImageReader(path)
        if hasattr(reader, "setAllocationLimit"):
            reader.setAllocationLimit(1024)
        size = reader.size()
        box = o["box"]
        if len(box) == 4:
            margin = max(30, (box[2] - box[0]) // 3, (box[3] - box[1]) // 3)
            clip = QRect(QPoint(box[0] - margin, box[1] - margin), QPoint(box[2] + margin, box[3] + margin))
            reader.setClipRect(clip.intersected(QRect(QPoint(0, 0), size)))
            size = reader.clipRect().size()
        reader.setScaledSize(size.scaled(THUMB, Qt.AspectRatioMode.KeepAspectRatio))
        return QPixmap.fromImage(reader.read())

    def _selection_changed(self):
        self._describe()

    def chosen(self):
        """Objets vises par une action : les vignettes cochees, sinon l'objet courant."""
        if self.stack.currentIndex() == 2:
            found = []
        elif self.stack.currentIndex() == 1:
            wanted = {i.data(ROLE) for i in self.grid.selectedItems()}
            found = [o for o in self.items if o["uid"] in wanted]
        else:
            found = [o for o in [self.current()] if o]
        if not found:
            self.status.setText("Choisissez d'abord un objet.")
        return found

    # -- actions --------------------------------------------------------------
    def confirm(self):
        if not self.server:
            return
        found = self.chosen()
        if not found:
            return
        seen = self._seen()
        added = [o["uid"] for o in found if o["uid"] not in seen]
        self._save_seen(seen | set(added))
        self._undo.append(added)
        following = objects.following(self.shown(self.kind), self.names, self.names[self.index], self.uid)
        self.refresh()
        if following and self.stack.currentIndex() == 0 and following["uid"] != found[0]["uid"]:
            self.open_object(following["uid"])
        self.status.setText("%d objet(s) confirmé(s) (note sur votre poste)." % len(found))

    def undo(self):
        if not self._undo:
            self.status.setText("Rien à annuler.")
            return
        last = set(self._undo.pop())
        self._save_seen(self._seen() - last)
        self.refresh()
        self.status.setText("Confirmation annulée pour %d objet(s)." % len(last))

    def form_tags(self):
        try:
            found = self.form.current_tags()
        except ValueError as e:
            self.status.setText(str(e))
            return None
        if not found:
            self.status.setText("Choisissez d'abord un objet dans la description, ou saisissez un tag (clé=valeur).")
            return None
        return found

    def _ask(self, question, label, action):
        self.ask_bar.ask(question, [(label, action)])

    def correct(self):
        found = self.chosen()
        wanted = self.form_tags() if found else None
        if not wanted:
            return
        if not self.server:
            self._rewrite(found, wanted)
        elif len(found) == 1:
            self.send([(CORRECT, o, wanted, None) for o in found])
        else:
            self._ask("Corriger %d objets sur le serveur ?\n\n%s" % (len(found), tags.format_tags(wanted, "\n")),
                      "Corriger", lambda: self.send([(CORRECT, o, wanted, None) for o in found]))

    def remove(self):
        found = self.chosen()
        if not found:
            return
        if not self.server:
            self._rewrite(found, None)
        else:
            self._ask("Supprimer %d objet(s) du serveur ?\n\nUne nouvelle détection pourrait les recréer." % len(found),
                      "Supprimer", lambda: self.send([(DELETE, o, [], None) for o in found]))

    def _rewrite(self, found, wanted):
        """Avant envoi : retire les cadres choisis et, s'il y a une nouvelle description, les repose avec elle."""
        for o in sorted(found, key=lambda o: (o["file"], -o["index"])):  # du dernier au premier : rangs stables
            tags.remove_item(self.folder, o["file"], o["index"])
        if wanted:
            for o in found:
                tags.add_annotation(self.folder, o["file"], o["box"], wanted)
        self.uid = ""
        self.refresh()
        self._saved()
        self.status.setText("%d cadre(s) %s." % (len(found), "corrigé(s)" if wanted else "retiré(s)"))

    def add_box(self, shape):
        wanted = self.form_tags()
        if not wanted or not self.names or not self.form.isEnabled():
            return
        if self.server:
            if self.state.currentData() == objects.TODO:
                self.state.setCurrentIndex(1)  # sinon la saisie disparaitrait aussitot
            self.send([(ADD, None, wanted, shape)])
        else:
            tags.add_annotation(self.folder, self.names[self.index], shape, wanted)
            self.refresh()
            self._saved()
            self.status.setText("Cadre ajouté.")
        self.form.added()

    def _count_selection(self, *_):
        """Le bouton dit combien de photos il vise ; sans selection, il est grise et la ligne dit quoi faire."""
        count = len(self._map_names())
        self.btn_points.setText("Les %d photos sélectionnées sur la carte" % count if count > 1 else
                                "La photo sélectionnée sur la carte" if count else
                                "Les photos sélectionnées sur la carte")
        self.btn_points.setEnabled(bool(count) and self.form.isEnabled())
        self.apply_hint.setVisible(not count)

    def _map_names(self):
        """Photos selectionnees sur la carte : celles du dossier, ou de la sequence envoyee."""
        if not self.server:
            return map_selection(self.folder) if self.has_folder else []
        if self.layer is None:
            return []
        chosen = set(self.layer.selectedFeatureIds())
        return [name for name, fid in zip(self.names, self.ids) if fid in chosen]

    def _send_tags(self, names, tags_text="", remove=""):
        params = {"INSTANCE": self.instance, "UPLOAD_SET": self.upload_set, "PICTURES": " ; ".join(names),
                  "TAGS": tags_text, "REMOVE": remove}
        self.status.setText("Envoi à Panoramax…")

        def done(res, ctx):
            self.status.setText(res["MESSAGE"])
            self.reload()

        self.run_alg("edit_tags", params, "Tags des photos", done, load=False)

    def _fill_tags(self):
        self.tag_choice.clear()
        for key, value in self._photo_tags.get(self.names[self.index], []) if self.names else []:
            self.tag_choice.addItem("%s=%s" % (key, value), key)
        if not self.tag_choice.count():
            self.tag_choice.addItem("aucun tag sur cette photo", "")
        self.btn_untag.setEnabled(bool(self.tag_choice.currentData()))

    def untag(self):
        key, name = self.tag_choice.currentData(), self.names[self.index]
        if key:
            self._ask("Retirer « %s » de cette photo sur le serveur ?" % self.tag_choice.currentText(), "Retirer",
                      lambda: self._send_tags([name], remove=key))

    def add_to_photo(self):
        wanted = self.form_tags()
        if wanted and self.names and self.server:
            self._send_tags([self.names[self.index]], tags.format_tags(wanted))
            self.form.added()
        elif wanted and self.names:
            tags.add_tags(self.folder, [self.names[self.index]], wanted)
            self.show_photo(self.index)
            self._saved()
            self.status.setText("Ajouté à la photo.")
            self.form.added()

    def add_to_selection(self):
        wanted = self.form_tags()
        if not wanted:
            return
        if self.server:
            names = self._map_names()
            if names:
                text = tags.format_tags(wanted)
                self._ask("Ajouter à %d photo(s) sur le serveur ?\n\n%s" % (len(names), text), "Ajouter",
                          lambda: self._send_tags(names, text))
            return
        names = map_selection(self.folder)
        if not names:
            self.status.setText("Aucune photo de ce dossier n'est sélectionnée : affichez les points (« Voir sur la "
                                "carte »), puis sélectionnez-les avec l'outil de sélection de QGIS.")
            return
        tags.add_tags(self.folder, names, wanted)
        self._saved()
        self.status.setText("Ajouté à %d photo(s) sélectionnée(s)." % len(names))
        self.form.added()

    def clear_photo(self):
        if self.names:
            tags.clear(self.folder, [self.names[self.index]])
            self.refresh()
            self._saved()
            self.status.setText("Tags et cadres de la photo retirés.")

    def _saved(self):
        """Le panneau principal suit les compteurs des que les tags du dossier changent."""
        if hasattr(self.host, "refresh_cards"):
            self.host.refresh_cards()

    # -- file d'envoi au serveur ----------------------------------------------
    def send(self, changes):
        """Une requete par objet, l'une apres l'autre ; la liste n'est relue qu'a la fin."""
        if self._queue:
            self.status.setText("Des modifications sont déjà en cours.")
            return
        self._queue, self._total = list(changes), len(changes)
        self._send_next()

    def _send_next(self):
        action, o, found, shape = self._queue[0]
        collection, picture = (o["collection"], o["picture"]) if o else self._ids.get(self.names[self.index], ("", ""))
        if not picture:
            self._stop("Cette photo n'est pas (encore) sur le serveur.")
            return
        params = {"INSTANCE": self.instance, "ACTION": action, "COLLECTION": collection, "PICTURE": picture,
                  "ANNOTATION": o["annotation"] if o else "", "CONFIRM": action == DELETE,
                  "SHAPE": ",".join(str(v) for v in shape or []),
                  "TAGS": " ; ".join("%s=%s" % (t["key"], t["value"]) for t in found)}
        self.status.setText("Envoi %d / %d…" % (self._total - len(self._queue) + 1, self._total))

        def done(res, ctx):
            self._queue.pop(0)
            if self._queue:
                self._send_next()
            else:
                self.status.setText(res["MESSAGE"] if self._total == 1 else "%d modifications envoyées." % self._total)
                self.reload()

        self.run_alg("edit_object", params, "Mise à jour de l'objet", done, load=False,
                     on_error=lambda message: self._stop(message))

    def _stop(self, message):
        sent = self._total - len(self._queue)
        self._queue = []
        self.status.setText("Arrêt après %d modification(s) sur %d : %s" % (sent, self._total, message))
        if sent:
            self.reload()

    def compact(self):
        """Dans un volet bas, sur un ecran d'ordinateur portable : photo plus petite permise, libelles courts."""
        self.view.setMinimumSize(260, 150)
        for box, text in ((self.dots_on, "Autres en points"), (self.bare, "Sans cadres (H)")):
            box.setToolTip(box.text())
            box.setText(text)

    def stop_work(self):
        self._queue = []  # la requete en cours se termine, les suivantes ne partent pas
        self.hide_marker()
        self.release_tool()

    def closeEvent(self, event):
        self.stop_work()
        super().closeEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.dock and event.type() == QEvent.Type.Close:
            self.stop_work()
        return super().eventFilter(watched, event)

    def reject(self):
        if self.dock is None:  # Echap ne doit pas vider le volet
            super().reject()
