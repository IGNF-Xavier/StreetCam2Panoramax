# StreetCam2Panoramax

**[Documentation en ligne](https://ignf-xavier.github.io/StreetCam2Panoramax/)** : installation, tutoriels, guide et référence.

Extension QGIS et outil en ligne de commande pour passer **d'une caméra de rue à des images publiées sur
[Panoramax](https://panoramax.fr)** : vidéos GoPro ou photos géolocalisées d'autres appareils (dont 360), extraction,
tri des images floues, envoi, contrôle sur la carte et publication.

Pour exploiter ensuite les images dans QGIS (saisie d'objets depuis les photos Panoramax), voir
**[Panoramax2Vector](https://github.com/IGNF-Xavier/Panoramax2Vector#readme)** : StreetCam2Panoramax lui fournit les photos et le
modèle de leur objectif.

> **Version expérimentale (1.3.0), projet personnel non officiel.** Pour un premier essai, envoyez un petit lot en
> visibilité « moi seul ».

![Onglet Configuration de l'assistant](docs/images/configuration.png)

## Fonctionnalités

| Étape | Ce que fait l'outil |
|---|---|
| Préparer | calcule un itinéraire vélo qui passe par les rues jamais ou anciennement photographiées (adresses ou clic sur la carte, étapes, export GPX) |
| Vidéo | lit le GPS de la vidéo (GoPro, piste `camm`, Insta360), accepte une trace GPX (téléphone) ou FIT (Garmin) quand il manque ou est mauvais, extrait une image tous les N mètres, en coupant au besoin le départ et l'arrivée |
| Photos | écarte les images floues et les photos que vous retirez (déplacées, jamais supprimées) ; positionne avec un GPX des images prises autrement ; cale la trace sur la carte |
| Envoi | connexion par le navigateur, envoi par l'API avec reprise, doublons écartés avant l'envoi, licence et visibilité affichées avant envoi ; [météo](https://ignf-xavier.github.io/StreetCam2Panoramax/guide/assistant/#meteo) des prises de vue en option ; modèle de distorsion de l'objectif joint aux photos ([détail](#modèle-de-distorsion-de-lobjectif)) |
| Sortie | où en est le dossier (extrait, vérifié, envoyé, publié) et bouton pour l'étape suivante |
| Suivi | liste des envois, motif des refus, vue « Photos » ancrée sous la carte (image du serveur ou fichier local, tri, objets), publication par lot, photo ou sélection, suppression |
| Carte | couverture Panoramax existante |
| Objets | saisie assistée selon des listes OpenStreetMap modifiables, relecture des détections du serveur |

Les vidéos brutes `.360` (GoPro MAX) sont à exporter en 360 à plat avant extraction. Détail par appareil :
[Caméras](https://ignf-xavier.github.io/StreetCam2Panoramax/guide/cameras/).

Anciennement « Panoramax GoPro » (`gopro2panoramax`).

Dans QGIS, tout est disponible de deux façons :

- un **panneau guidé** à côté de la carte (icône dans la barre d'outils) ;
- un **fournisseur Processing « StreetCam2Panoramax »** (28 algorithmes et 4 modèles prêts à l'emploi) utilisable dans la boîte à outils, le modeleur
  graphique, le traitement par lots et `qgis_process`.

## Ce qui est inscrit dans les tags

| Tag | Contenu |
|---|---|
| `transport` | mode de déplacement choisi |
| `weather`, `source[weather=…]` | temps au moment de la prise de vue et son origine (option) |
| `temperature`, `precipitation` | degrés Celsius et millimètres dans l'heure (option) |
| `camera:distortion` | modèle de distorsion de l'objectif, en JSON |
| `camera:warp` | à la place du précédent pour une image étirée (SuperView, HyperView), en JSON |
| `osm\|clé` | objets saisis sur les photos |
| vos tags | ce que vous saisissez, qui l'emporte |

Valeurs, niveaux (séquence, photo, cadre) et lecture : [documentation](https://ignf-xavier.github.io/StreetCam2Panoramax/guide/tags/).

## Inclinaison de la caméra

Avec une HERO11 Black, le tangage et le roulis de chaque photo sont lus dans les capteurs à l'extraction, puis
publiés avec la photo (`pers:pitch`, `pers:roll`) : les outils de saisie peuvent redresser les visées.
[Détails](https://ignf-xavier.github.io/StreetCam2Panoramax/guide/objectif/#inclinaison-de-la-caméra).

## Modèle de distorsion de l'objectif

Une photo grand angle déforme l'image : sans le modèle de l'objectif, une direction visée sur la photo peut être
fausse de plusieurs degrés. Chaque photo dont l'objectif est connu part avec ce modèle, dans le tag
`camera:distortion`, au format JSON `cameras.json` d'[OpenSfM](https://opensfm.org/docs/geometry.html) /
[OpenDroneMap](https://docs.opendronemap.org/). Dans cet ordre :

1. **l'objectif que vous choisissez** à l'envoi, parmi ceux en réserve ;
2. **GoPro HERO10 et suivantes** : les réglages que la caméra écrit dans ses vidéos (et ses photos) ;
3. **les objectifs que vous avez importés**, pour les photos du même appareil ;
4. **à défaut**, la base [Lensfun](https://lensfun.github.io)
   ([CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/deed.fr)) pour les photos 4:3 des GoPro HD2, HERO4,
   HERO5, HERO10 et de la GitUp Git2 ; modèles approximatifs, surtout dans les coins.

La liste de choix propose aussi le **16:9** : la HERO11 Black en champ Large (réglages de la caméra) et les modèles
Lensfun recadrés. Ceux-là ne sont jamais appliqués d'office.

**SuperView et HyperView** (ou tout autre étirement) n'entrent dans aucun modèle standard : ces photos portent à la
place le tag `camera:warp`, un polynôme qui défait l'étirement suivi du modèle de l'image non étirée
([format](https://ignf-xavier.github.io/StreetCam2Panoramax/guide/objectif/#images-étirées--le-tag-camerawarp)).

L'onglet Envoi indique l'objectif reconnu. S'il ne l'est pas, choisissez-en un ou **importez-le** (`cameras.json`, ou une
vidéo de la même caméra) : il est conservé pour les fois suivantes.

Ces informations permettent une **restitution photogrammétrique** (positionner un objet en le visant sur plusieurs photos),
avec [Panoramax2Vector](https://github.com/IGNF-Xavier/Panoramax2Vector#readme) ou d'autres outils (OpenSfM, OpenCV,
COLMAP). Ce n'est pas un étalonnage métrique.

Format, import, exemple et usage : [documentation](https://ignf-xavier.github.io/StreetCam2Panoramax/guide/objectif/).

## Installation rapide

1. Télécharger `streetcam2panoramax.zip` depuis la page [Releases](https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases).
2. Dans QGIS : *Extensions > Installer/Gérer les extensions > Installer depuis un ZIP*.
3. Activer « StreetCam2Panoramax » (cocher au besoin « Afficher aussi les extensions expérimentales »).
4. Pour extraire des images d'une vidéo, installer en plus l'outil externe (une fois, Python 3.10 ou plus) :

```
python -m pip install "streetcam2panoramax[extract] @ https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases/download/v1.3.0/streetcam2panoramax-1.3.0-py3-none-any.whl"
```

L'onglet *Configuration* de l'assistant vérifie cette installation étape par étape.

## Documentation

Site : <https://ignf-xavier.github.io/StreetCam2Panoramax/> (sources dans [`docs/`](docs)).

- [Installation](https://ignf-xavier.github.io/StreetCam2Panoramax/installation/)
- [Tutoriel : de la vidéo à Panoramax](https://ignf-xavier.github.io/StreetCam2Panoramax/tutoriels/video-vers-panoramax/)
- [Algorithmes Processing](https://ignf-xavier.github.io/StreetCam2Panoramax/algorithmes/)
- [Ligne de commande](https://ignf-xavier.github.io/StreetCam2Panoramax/ligne-de-commande/)
- [Le modèle de l'objectif](https://ignf-xavier.github.io/StreetCam2Panoramax/guide/objectif/)
- [Journal des modifications](CHANGELOG.md)

## Vie privée

Les images envoyées sont publiées sous la licence de l'instance (Licence Ouverte Etalab 2.0 pour l'instance IGN,
CC-BY-SA 4.0 pour OpenStreetMap France). Le floutage des visages et des plaques est fait par le serveur. Vérifiez vos
images avant de les rendre publiques, en particulier au départ et à l'arrivée de vos trajets.

## Licence

[GNU GPL version 3 ou ultérieure](LICENSE).
