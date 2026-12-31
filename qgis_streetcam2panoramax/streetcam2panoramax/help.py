"""Aide dans le plugin : trois ou quatre gestes par ecran, sans quitter QGIS."""
from __future__ import annotations

from qgis.core import QgsSettings
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QFrame, QToolButton, QVBoxLayout

from . import ui

STEPS = {
    "reglages": ("Connectez-vous : le navigateur s'ouvre, validez. QGIS garde le jeton.",
                 "Navigateur déjà connecté : le jeton est rattaché sans confirmation. Sur un poste partagé, "
                 "vérifiez le nom affiché.",
                 "Pour partir d'une vidéo, vérifiez que l'outil d'extraction est prêt.",
                 "Passez ensuite à l'onglet 1. Vidéo."),
    "itineraire": ("Indiquez le départ et l'arrivée (adresse, ou bouton Carte).",
                   "Ajoutez des étapes si vous voulez passer par certaines rues.",
                   "Calculez : l'itinéraire préfère les rues sans photo ou anciennes.",
                   "Enregistrez le GPX pour le suivre avec le téléphone."),
    "video": ("Choisissez la vidéo et un dossier de sortie.",
              "Vérifiez le GPS. S'il n'est pas exploitable, ajoutez une trace GPX de secours.",
              "Extrayez les images. Le départ et l'arrivée sont coupés pour ne pas montrer chez vous."),
    "photos": ("Vérifiez : feuilletez, placez sur la carte, écartez les floues.",
               "Calez (facultatif) : les objets seront mieux positionnés.",
               "Décrivez les objets (facultatif).",
               "Préparez l'envoi."),
    "envoi": ("Lisez le récapitulatif en haut de l'onglet.",
              "Visibilité « Moi seul » : vous relisez avant que tout le monde voie.",
              "Envoyez. Le serveur floute visages et plaques. Un envoi interrompu reprend."),
    "suivi": ("Attendez l'état « Prêt » : la liste se met à jour seule.",
              "Ouvrez « Voir les photos » pour relire les images floutées.",
              "Lot encore privé : publiez-le quand tout est bon (« Visibilité du lot »).",
              "Ancienne campagne à compléter : « Compléter les tags de la campagne »."),
    "camera": ("L'objectif et le tangage sont lus automatiquement.",
               "Objectif non reconnu : « Choisir un autre objectif ».",
               "Passez à la hauteur."),
    "hauteur": ("Une mesure suffit.",
                "Bande piétonne : deux points sur un bord d'une bande, puis un point sur l'autre bord.",
                "Sans passage piéton : objet de hauteur connue, ou saisie au mètre."),
    "recalage": ("Choisissez un jalon dans la liste ou sur la carte. Vert : calé. Orange : à faire.",
                 "Cliquez un élément au sol dans la photo, puis le même sur la carte.",
                 "Rien de repérable : « Passer ce jalon »."),
    "publier": ("Vérifiez ce qui partira avec les photos.",
                "Les fichiers ne sont pas modifiés : les tags sont écrits à l'envoi."),
    "objets": ("Choisissez la famille et l'objet.",
               "Tracez son cadre sur la photo.",
               "Pour une description sans cadre, utilisez les boutons au bas de la colonne."),
}


class HelpBox(QFrame):
    """Encadre « Comment faire ? » : ouvert a la premiere visite, le choix de le replier est retenu."""

    def __init__(self, key: str):
        super().__init__()
        self.setting = "streetcam2panoramax/aide/%s" % key
        self.setObjectName("help")
        self.setStyleSheet("#help { background: %s; border-left: 4px solid %s; }" % (ui.PALE, ui.BLUE))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(2)
        self.toggle = QToolButton()
        self.toggle.setCheckable(True)
        self.toggle.setIcon(ui.icon("help", ui.BLUE))
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setFont(ui.font(bold=True, extra=0.0))
        self.toggle.setStyleSheet("QToolButton { border: none; color: %s; }" % ui.NIGHT)
        lay.addWidget(self.toggle)
        self.body = ui.Label("<ol style='margin-left:-22px'>%s</ol>"
                           % "".join("<li>%s</li>" % step for step in STEPS[key]))
        self.body.setTextFormat(Qt.TextFormat.RichText)
        self.body.setWordWrap(True)
        self.body.setFont(ui.font(extra=-0.5))
        self.body.setStyleSheet("color: %s;" % ui.NIGHT)
        lay.addWidget(self.body)
        self.toggle.setChecked(QgsSettings().value(self.setting, True, type=bool))
        self._show(self.toggle.isChecked())
        self.toggle.toggled.connect(self._set_open)

    def _show(self, shown: bool) -> None:
        self.body.setVisible(shown)
        self.toggle.setText("Comment faire ?  %s" % ("\u25be" if shown else "\u25b8"))
        self.toggle.setToolTip("Masquer les étapes" if shown else "Afficher les étapes")

    def _set_open(self, shown: bool) -> None:
        self._show(shown)
        QgsSettings().setValue(self.setting, shown)


class Notice(QFrame):
    """Bandeau d'avertissement sans gravité : replié tant qu'on ne l'ouvre pas, le choix est retenu."""

    def __init__(self, key: str, title: str, text: str):
        super().__init__()
        self.setting, self.title = "streetcam2panoramax/bandeau/%s" % key, title
        self.setObjectName("notice")
        self.setStyleSheet("#notice { background: #fff4e0; border-left: 4px solid #e8a33d; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(2)
        self.toggle = QToolButton()
        self.toggle.setCheckable(True)
        self.toggle.setFont(ui.font(bold=True, extra=0.0))
        self.toggle.setStyleSheet("QToolButton { border: none; color: #6b4300; }")
        lay.addWidget(self.toggle)
        self.body = ui.Label(text)
        self.body.setTextFormat(Qt.TextFormat.RichText)
        self.body.setWordWrap(True)
        self.body.setOpenExternalLinks(True)
        self.body.setStyleSheet("color: #3d2a00;")
        lay.addWidget(self.body)
        self.toggle.setChecked(QgsSettings().value(self.setting, False, type=bool))
        self._show(self.toggle.isChecked())
        self.toggle.toggled.connect(self._set_open)

    def _show(self, shown: bool) -> None:
        self.body.setVisible(shown)
        self.toggle.setText("\u26a0  %s  %s" % (self.title, "\u25be" if shown else "\u25b8"))
        self.toggle.setToolTip("Replier" if shown else "Lire la suite")

    def _set_open(self, shown: bool) -> None:
        self._show(shown)
        QgsSettings().setValue(self.setting, shown)
