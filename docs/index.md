# StreetCam2Panoramax

**D'une caméra de rue (GoPro, 360, photos géolocalisées) à des images publiées sur [Panoramax](https://panoramax.fr), sans quitter QGIS.**

[Installer](installation.md){ .md-button .md-button--primary }
[Suivre le tutoriel](tutoriels/video-vers-panoramax.md){ .md-button }
[Voir sur GitHub](https://github.com/IGNF-Xavier/StreetCam2Panoramax){ .md-button }

!!! note "Version expérimentale"
    Projet personnel, non officiel. Pour un premier essai, envoyez un petit lot en visibilité « moi seul ».

![Trace et images positionnées dans QGIS](images/carte.png)
*La trace et les images, orientées selon la direction de prise de vue (données de démonstration).*

[Voir le parcours en vidéo](tutoriels/videos.md)

**Avant de sortir** : l'[itinéraire vélo de collecte](guide/itineraire.md) passe par les rues jamais ou anciennement
photographiées.

**Exploiter les images** : chaque photo part avec le [modèle de distorsion de l'objectif](guide/objectif.md) quand
il est connu : importé par vous (format OpenSfM / OpenDroneMap), lu dans la vidéo de la GoPro ou tiré de Lensfun.

## Le parcours

<div class="etapes" markdown>
<div markdown>
**1. Vidéo**

Lecture du GPS de la caméra ou d'une trace GPX, puis une image tous les N mètres.
</div>
<div markdown>
**2. Photos**

Contrôle sur la carte, retrait de photos, mise à l'écart des images floues, positionnement par GPX.
</div>
<div markdown>
**3. Envoi**

Connexion par le navigateur, licence et visibilité affichées, reprise en cas de coupure.
</div>
<div markdown>
**4. Suivi**

Liste des envois, visibilité, suppression, affichage des séquences.
</div>
</div>

## Trois façons de l'utiliser

| | Pour qui | Où |
|---|---|---|
| **Panneau** | suivre le parcours pas à pas | [icône de la barre d'outils](guide/assistant.md) |
| **Traitements** | enchaîner, modéliser, traiter par lots | [boîte à outils Processing](tutoriels/traitements.md) |
| **Ligne de commande** | sans QGIS | [`streetcam2panoramax`](ligne-de-commande.md) |

![Le panneau, onglet Vidéo](images/video.png)

## Ce dont vous avez besoin

- QGIS 3.28 ou plus, y compris QGIS 4 ;
- une vidéo GoPro (`.MP4`) **ou** un dossier de photos JPEG et, si elles ne sont pas positionnées, une trace GPX ;
- un compte sur une instance Panoramax (IGN ou OpenStreetMap France) ;
- pour les vidéos seulement : Python 3.10 ou plus, pour [l'outil d'extraction](installation.md#loutil-dextraction-vidéo).

Les vidéos brutes `.360` (GoPro MAX) sont à exporter en 360 à plat avant extraction ([caméras](guide/cameras.md)).

## Vie privée

Les images envoyées sont publiées sous la licence de l'instance (Licence Ouverte Etalab 2.0 pour l'instance IGN,
CC-BY-SA 4.0 pour OpenStreetMap France). Le floutage des visages et des plaques est fait par le serveur. Vérifiez vos
images avant de les rendre publiques, en particulier au départ et à l'arrivée de vos trajets.
