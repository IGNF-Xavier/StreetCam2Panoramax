# Panoramax GoPro

**[Documentation en ligne](https://ignf-xavier.github.io/qgis_gopro_panoramax/)** : installation, tutoriels, guide et référence.

Extension QGIS et outil en ligne de commande pour passer **d'une vidéo GoPro à des images publiées sur
[Panoramax](https://panoramax.fr)** : lecture du GPS, extraction d'images géolocalisées, tri des images floues,
envoi, puis suivi de ses envois sur la carte.

> **Version expérimentale (0.1.2), projet personnel non officiel.** Pour un premier essai, envoyez un petit lot en
> visibilité « moi seul ».

![Onglet Configuration de l'assistant](docs/images/configuration.png)

## Fonctionnalités

| Étape | Ce que fait l'outil |
|---|---|
| Vidéo | lit la télémétrie GPS de la GoPro, bascule sur une trace GPX (téléphone) si le GPS caméra est mauvais, extrait une image tous les N mètres |
| Images | écarte les images floues (déplacées, jamais supprimées) ; positionne avec un GPX des images prises autrement |
| Envoi | connexion par le navigateur, envoi par l'API avec reprise, licence et visibilité affichées avant envoi |
| Suivi | liste des envois, changement de visibilité, suppression, affichage des séquences sur la carte |

Les vidéos 360° (`.360`, GoPro MAX) ne sont pas prises en charge.

Dans QGIS, tout est disponible de deux façons :

- un **assistant guidé** (icône dans la barre d'outils) ;
- un **fournisseur Processing « Panoramax GoPro »** (10 algorithmes) utilisable dans la boîte à outils, le modeleur
  graphique, le traitement par lots et `qgis_process`.

## Installation rapide

1. Télécharger `panoramax_gopro.zip` depuis la page [Releases](https://github.com/IGNF-Xavier/qgis_gopro_panoramax/releases).
2. Dans QGIS : *Extensions > Installer/Gérer les extensions > Installer depuis un ZIP*.
3. Activer « Panoramax GoPro » (cocher au besoin « Afficher aussi les extensions expérimentales »).
4. Pour extraire des images d'une vidéo, installer en plus l'outil externe (une fois, Python 3.10 ou plus) :

```
python -m pip install "gopro2panoramax[extract] @ https://github.com/IGNF-Xavier/qgis_gopro_panoramax/releases/download/v0.1.2/gopro2panoramax-0.1.2-py3-none-any.whl"
```

L'onglet *Configuration* de l'assistant vérifie cette installation étape par étape.

## Documentation

Site : <https://ignf-xavier.github.io/qgis_gopro_panoramax/> (sources dans [`docs/`](docs)).

- [Installation](https://ignf-xavier.github.io/qgis_gopro_panoramax/installation/)
- [Tutoriel : de la vidéo à Panoramax](https://ignf-xavier.github.io/qgis_gopro_panoramax/tutoriels/video-vers-panoramax/)
- [Algorithmes Processing](https://ignf-xavier.github.io/qgis_gopro_panoramax/algorithmes/)
- [Ligne de commande](https://ignf-xavier.github.io/qgis_gopro_panoramax/ligne-de-commande/)
- [Journal des modifications](CHANGELOG.md)

## Vie privée

Les images envoyées sont publiées sous la licence de l'instance (Licence Ouverte Etalab 2.0 pour l'instance IGN,
CC-BY-SA 4.0 pour OpenStreetMap France). Le floutage des visages et des plaques est fait par le serveur. Vérifiez vos
images avant de les rendre publiques, en particulier au départ et à l'arrivée de vos trajets.

## Licence

[GNU GPL version 2 ou ultérieure](LICENSE).
