"""Aspect commun des boutons : une couleur par nature d'action, et une icone qui dit le geste.

Bleu plein : ce qui fait avancer. Contour bleu : navigation et actions d'appoint. Contour rouge : ce qui retire.
Les icones sont des traits SVG dessines ici, recolores selon le bouton.
"""
from __future__ import annotations

from qgis.PyQt.QtCore import QByteArray, QEvent, QObject, QSize, Qt
from qgis.PyQt.QtGui import QFont, QIcon, QPainter, QPixmap
from qgis.PyQt.QtSvg import QSvgRenderer
from qgis.PyQt.QtWidgets import (QApplication, QComboBox, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton,
                                 QWidget)

# les bleus du site Panoramax : vif, nuit, pale
BLUE, NIGHT, PALE = "#2954e9", "#0a1f69", "#f2f5ff"
RED, WHITE, GREY = "#b71c1c", "#ffffff", "#9e9e9e"

_PATHS = {
    "photos": '<path d="M13 13V7h31v23h-6"/><rect x="4" y="14" width="33" height="27" rx="3"/>'
              '<path d="M7 38l10-10 6 6 5-5 6 7"/>',
    "map": '<path d="M12 20l-8 3v20l12-4 16 4 12-4V19l-8 3"/><path d="M24 4c-6 0-10 4.500-10 10 0 7 10 18 10 18s10-11 '
           '10-18c0-5.500-4-10-10-10z"/><circle cx="24" cy="14" r="3"/>',
    "blur": '<path d="M24 38H7a3 3 0 01-3-3V11a3 3 0 013-3h28a3 3 0 013 3v8"/><circle cx="35" cy="34" r="10"/>'
            '<path d="M28 41l14-14"/><circle cx="19" cy="22" r="8" stroke-dasharray="2 5"/>',
    "upload": '<path d="M24 32V8M13 18L24 7l11 11M7 32v9h34v-9"/>',
    "film": '<rect x="5" y="9" width="38" height="30" rx="3"/><path d="M13 9v30M35 9v30M5 19h8M5 29h8M35 19h8M35 29h8"/>',
    "pin": '<path d="M24 5c-8 0-13 6-13 13 0 10 13 25 13 25s13-15 13-25c0-7-5-13-13-13z"/><circle cx="24" cy="18" r="4"/>',
    "target": '<circle cx="24" cy="24" r="14"/><circle cx="24" cy="24" r="4"/><path d="M24 3v10M24 35v10M3 24h10M35 24h10"/>',
    "user": '<circle cx="24" cy="16" r="9"/><path d="M7 43c2-11 9-15 17-15s15 4 17 15"/>',
    "key": '<circle cx="15" cy="24" r="9"/><path d="M24 24h20M37 24v9M44 24v7"/>',
    "trash": '<path d="M7 12h34M18 12V6h12v6M11 12l3 31h20l3-31M20 20v15M28 20v15"/>',
    "cross": '<path d="M11 11l26 26M37 11L11 37"/>',
    "check": '<path d="M7 25l11 11 23-24"/>',
    "plus": '<path d="M24 8v32M8 24h32"/>',
    "edit": '<path d="M8 40l3-11L32 8l8 8-21 21zM27 13l8 8"/>',
    "import": '<path d="M24 7v24M13 21l11 11 11-11M7 33v8h34v-8"/>',
    "save": '<path d="M7 7h27l7 7v27H7zM15 7v11h17V7M14 41V27h20v14"/>',
    "route": '<circle cx="11" cy="37" r="5"/><circle cx="37" cy="11" r="5"/><path d="M16 37h13a7 7 0 000-14H19a7 7 0 010-14h12"/>',
    "refresh": '<path d="M39 18a16 16 0 10 1 11M41 6v13H28"/>',
    "undo": '<path d="M17 9L7 19l10 10M7 19h21a12 12 0 010 24h-9"/>',
    "skip": '<path d="M9 10l18 14L9 38zM36 10v28"/>',
    "help": '<circle cx="24" cy="24" r="19"/><path d="M18 19a6 6 0 1112 2c-2 3-6 3-6 8M24 36v1"/>',
    "globe": '<circle cx="24" cy="24" r="19"/><path d="M5 24h38M24 5c-13 12-13 26 0 38 13-12 13-26 0-38"/>',
    "camera": '<path d="M5 15h9l4-6h12l4 6h9v26H5z"/><circle cx="24" cy="27" r="8"/>',
    "ruler": '<path d="M5 33L33 5l10 10-28 28zM13 27l5 5M20 20l5 5M27 13l5 5"/>',
    "list": '<path d="M17 12h26M17 24h26M17 36h26M6 12h2M6 24h2M6 36h2"/>',
    "grid": '<path d="M7 7h14v14H7zM27 7h14v14H27zM7 27h14v14H7zM27 27h14v14H27z"/>',
}

# mot du libelle -> icone ; le premier qui convient l'emporte
_WORDS = (("jeton", "key"), ("connecter", "user"), ("Supprimer", "trash"), ("Retirer", "trash"),
          ("Annuler la", "undo"), ("Annuler", "cross"), ("Remettre", "undo"), ("floues", "blur"), ("Envoyer", "upload"),
          ("Publier", "upload"), ("publier", "upload"), ("Extraire", "film"), ("Importer", "import"),
          ("Enregistrer", "save"), ("itinéraire", "route"), ("Relire", "refresh"), ("Actualiser", "refresh"),
          ("Refaire", "refresh"), ("Objet suivant", "skip"), ("Prochain", "skip"), ("Passer", "skip"), ("Reprendre", "undo"), ("Aide", "help"), ("Couverture", "globe"),
          ("Positionner", "pin"), ("Pointer", "pin"), ("GPS", "pin"), ("recal", "target"), ("Recal", "target"),
          ("Caler", "target"), ("calage", "target"), ("jalon", "target"), ("Modifier", "edit"), ("Corriger", "edit"),
          ("Décrire", "edit"), ("Compléter", "plus"), ("Ajouter", "plus"), ("Confirmer", "check"), ("vérifiée", "check"),
          ("Vérifier", "check"), ("Rien à", "skip"), ("Cocher", "check"), ("Configurer", "edit"), ("objectif", "camera"),
          ("Caméra", "camera"), ("caméra", "camera"), ("Hauteur", "ruler"), ("hauteur", "ruler"), ("Bande", "ruler"),
          ("Objet connu", "ruler"), ("Saisie au", "ruler"), ("Orthophoto", "map"), ("IGN", "map"), ("carte", "map"), ("Carte", "map"),
          ("type d'objet", "list"), ("Toutes les photos", "grid"), ("photo", "photos"), ("Photos", "photos"))

_DANGER = ("Supprimer", "Retirer", "déconnecter")
_SECONDARY = ("\u2190", "\u2192", "\u25c0", "\u25b6", "Aide", "Couverture", "jeton", "installation", "Modifier",
              "objectif", "Autre sortie", "Annuler", "Remettre", "Relire", "Recalage", "Caméra", "Hauteur", "Carte",
              "Orthophoto", "IGN", "Choisir une photo", "Configurer", "Prochain", "Passer", "Reprendre", "Rien à", "Cocher")

_CSS = {
    "main": "QPushButton, QToolButton { background: %s; color: white; border: 1px solid %s; border-radius: 4px; "
            "padding: 6px; } QPushButton:hover, QToolButton:hover { background: %s; } "
            "QPushButton:disabled, QToolButton:disabled { background: #dfe4f5; color: #4a5578; border-color: #9aa8d0; }" % (BLUE, BLUE, NIGHT),
    "secondary": "QPushButton { background: white; color: %s; border: 1px solid %s; border-radius: 4px; padding: 5px; } "
                 "QPushButton:hover { background: #d7dffc; } QPushButton:checked { background: %s; color: white; "
                 "} QPushButton:disabled { color: %s; border-color: #d0d0d0; }"
                 % (BLUE, BLUE, BLUE, GREY),
    "danger": "QPushButton { background: white; color: %s; border: 1px solid %s; border-radius: 4px; padding: 5px; } "
              "QPushButton:hover { background: #ffebee; } QPushButton:disabled { color: %s; border-color: #d0d0d0; }"
              % (RED, RED, GREY),
}


def icon(name: str, color: str = WHITE) -> QIcon:
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" fill="none" stroke="%s" stroke-width="3.500" '
           'stroke-linecap="round" stroke-linejoin="round">%s</svg>' % (color, _PATHS[name]))
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(96, 96)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)


def _name(text: str):
    return next((name for word, name in _WORDS if word in text), None)


def kind(button) -> str:
    text = button.text()
    if any(w in text for w in _DANGER):
        return "danger"
    if button.isCheckable() or any(w in text for w in _SECONDARY):
        return "secondary"
    return "main"


def style(button: QPushButton, name: str = None) -> None:
    """Habille un bouton d'apres son libelle. Un bouton deja habille (principal d'un bloc) garde son style."""
    what = kind(button)
    if not button.styleSheet():
        button.setStyleSheet(_CSS[what])
    if what == "main":
        _bold(button)
    else:
        button.setFont(font(extra=0.0))
    text = button.text()
    if any(a in text for a in ("\u2190", "\u2192", "\u25c0", "\u25b6")):
        return  # la fleche du libelle tient lieu d'icone
    name = name or _name(text)
    if name:
        color = {"main": WHITE, "secondary": BLUE, "danger": RED}[what]
        picture = icon(name, color)
        if button.isCheckable():  # bleue au repos, blanche quand le bouton est enfonce (fond bleu)
            picture = icon(name, BLUE)
            picture.addPixmap(icon(name, WHITE).pixmap(96, 96), QIcon.Mode.Normal, QIcon.State.On)
        button.setIcon(picture)
        button.setIconSize(QSize(18, 18))


# -- une seule echelle de texte : titres, onglets et listes un cran au-dessus de la police de QGIS ------------
LARGER = 2.0  # titres et listes
TEXT = 1.0  # informations : plus grandes que les boutons, qui ne doivent pas les effacer


def font(bold: bool = False, extra: float = LARGER) -> QFont:
    out = QFont(QApplication.font())
    out.setPointSizeF(out.pointSizeF() + extra)
    out.setBold(bold)
    return out


def heading(label) -> None:
    """Titre d'une partie : meme taille, meme graisse, meme bleu partout."""
    label.setFont(font(bold=True))
    label.setStyleSheet("color: %s;" % NIGHT)


def section(box: QGroupBox) -> None:
    """Titre d'un bloc ou d'une section a fleche ; son contenu garde la police de QGIS."""
    box.setFont(font(bold=True))
    for child in box.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
        child.setFont(font(extra=TEXT))


def _bold(button) -> None:
    button.setFont(font(bold=True, extra=0.0))


def main(button: QPushButton) -> None:
    """Bleu plein des le depart, pour un bouton dont le libelle n'est connu que plus tard."""
    button.setStyleSheet(_CSS["main"])
    _bold(button)


# marque du plugin : un carre aux bleus de Panoramax, une rue en perspective et un objectif
_MARK = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">'
         '<rect width="48" height="48" rx="10" fill="%s"/>'
         '<path d="M6 44L20 24h8l14 20z" fill="%s"/><path d="M24 29v4M24 37v6" stroke="%s" stroke-width="2.500"/>'
         '<circle cx="24" cy="15" r="9" fill="%s" stroke="#ffffff" stroke-width="3"/>'
         '<circle cx="24" cy="15" r="3" fill="#ffffff"/></svg>')


def brand(name: str) -> QWidget:
    """En-tete facon site Panoramax : la marque carree, puis le nom en tres gras, bleu nuit."""
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 2)
    lay.setSpacing(8)
    title = QLabel(name)
    face = font(bold=True, extra=5.0)
    face.setWeight(QFont.Weight.ExtraBold)
    title.setFont(face)
    title.setStyleSheet("color: %s;" % NIGHT)
    size = title.fontMetrics().height() + 8
    renderer = QSvgRenderer(QByteArray((_MARK % (NIGHT, BLUE, PALE, BLUE)).encode("utf-8")))
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    mark = QLabel()
    mark.setPixmap(pixmap)
    lay.addWidget(mark)
    lay.addWidget(title, 1)
    return row


class Label(QLabel):
    """Un texte d'information n'est jamais ecrase par ses voisins : sur plusieurs lignes, sa hauteur
    minimale suit son contenu (le panneau defile plutot que de couper)."""

    _fitting = False

    def setText(self, text: str) -> None:
        super().setText(text)
        self._fit()

    def setWordWrap(self, on: bool) -> None:
        super().setWordWrap(on)
        self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()

    def _fit(self) -> None:
        if self._fitting or not self.wordWrap() or self.width() <= 0:
            return
        self._fitting = True
        self.setMinimumHeight(0)  # sinon heightForWidth ne redescend jamais
        self.setMinimumHeight(max(0, self.heightForWidth(self.width())))
        self._fitting = False


def dress(widget) -> None:
    """Habille le texte, les titres, les listes et les boutons d'un panneau."""
    widget.setFont(font(extra=TEXT))
    for box in widget.findChildren(QGroupBox):
        section(box)
    for combo in widget.findChildren(QComboBox):
        combo.setFont(font())
        combo.view().setFont(font())
    for button in widget.findChildren(QPushButton):
        if button.text():
            style(button)


def tile(text: str, name: str, tip: str) -> QToolButton:
    """Grand bouton carre, icone au-dessus du libelle : les gestes d'un bloc, cote a cote."""
    button = QToolButton()
    button.setText(text)
    button.setToolTip(tip)
    button.setIcon(icon(name))
    button.setIconSize(QSize(32, 32))
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
    button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    button.setStyleSheet(_CSS["main"])
    _bold(button)
    return button


# (points ajoutes a la police de QGIS, marge laterale) : du plus confortable au plus serre
_TAB_SIZES = ((1.5, 12), (1.0, 9), (0.5, 7), (0.0, 5), (-0.5, 3))


class _TabFit(QObject):
    """Des onglets en gras, aux couleurs des boutons, a la plus grande taille qui montre tous les noms."""

    def __init__(self, tabs):
        super().__init__(tabs)
        self.tabs = tabs
        tabs.installEventFilter(self)
        tabs.tabBar().setElideMode(Qt.TextElideMode.ElideNone)
        self.fit()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.fit()
        return False

    def fit(self):
        bar, base = self.tabs.tabBar(), QApplication.font()
        for extra, margin in _TAB_SIZES:
            font = QFont(base)
            font.setBold(True)
            font.setPointSizeF(max(7.0, base.pointSizeF() + extra))
            bar.setFont(font)  # la police sur la barre elle-meme : les largeurs calculees sont justes
            bar.setStyleSheet(
                "QTabBar::tab { background: white; color: %s; border: 1px solid %s; border-top-left-radius: 4px; "
                "border-top-right-radius: 4px; padding: 6px %dpx; margin-right: 2px; } "
                "QTabBar::tab:selected { background: %s; color: white; } "
                "QTabBar::tab:hover:!selected { background: #d7dffc; }" % (BLUE, BLUE, margin, BLUE))
            if bar.sizeHint().width() <= self.tabs.width():
                break  # sinon on essaie plus serre ; au dernier, Qt fait defiler


def fit_tabs(tabs) -> None:
    fitter = getattr(tabs, "_fitter", None)
    if fitter is None:
        tabs._fitter = _TabFit(tabs)
    else:
        fitter.fit()
