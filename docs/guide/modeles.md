# Les quatre modèles

Quatre chaînes prêtes à l'emploi, construites avec le modeleur de QGIS à partir des [traitements](../algorithmes.md) de
l'extension. Elles apparaissent dans la boîte à outils, groupe **Chaînes complètes**.

| Modèle | Pour partir de | Fichier |
|---|---|---|
| [`itineraire_de_collecte`](#itineraire) | un départ et une arrivée, avant de sortir | [télécharger][itineraire] |
| [`video_vers_panoramax`](#video) | une vidéo | [télécharger][video] |
| [`photos_gpx_vers_panoramax`](#photos-gpx) | des photos sans position et une trace | [télécharger][gpx] |
| [`dossier_vers_panoramax`](#dossier) | des photos déjà géolocalisées | [télécharger][dossier] |

[itineraire]: https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases/download/v1.1.2/itineraire_de_collecte.model3
[video]: https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases/download/v1.1.2/video_vers_panoramax.model3
[gpx]: https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases/download/v1.1.2/photos_gpx_vers_panoramax.model3
[dossier]: https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases/download/v1.1.2/dossier_vers_panoramax.model3

!!! warning "Avant de lancer"
    Installez l'extension et connectez-vous à l'instance Panoramax : les modèles utilisent ses traitements et votre
    connexion (l'itinéraire n'en demande pas). L'envoi se fait en « Moi seul » par défaut et aucun modèle ne publie.

Réglages communs aux trois modèles d'envoi : **Titre de la séquence** (facultatif), **Visibilité** (« Moi seul » par défaut),
**Mode de déplacement**, **Instance Panoramax** (`ign` par défaut, `osm-fr` ou une adresse), **Ajouter la météo** ([détail](assistant.md#meteo), non cochée par défaut).

## Itinéraire de collecte { #itineraire }

![Schéma du modèle d'itinéraire](../images/modele-itineraire_de_collecte.png)

Un seul lancement calcule le trajet à vélo qui passe par les rues jamais ou anciennement photographiées, l'affiche avec
la carte CyclOSM et les traces Panoramax, et enregistre le GPX. Le calcul est le même que dans
l'[onglet Itinéraire](itineraire.md) ; le résultat peut d'ailleurs y être repris pour ajouter des étapes.

| Paramètre | Valeur par défaut |
|---|---|
| Départ, arrivée : adresse, lieu ou commune, **ou** point sur la carte | à indiquer |
| Étapes, séparées par des points-virgules | aucune |
| Détour maximal (%) | 30 |
| Refaire les prises de vue de plus de (années) | 2 |
| Instances Panoramax à consulter | `ign,osm-fr` |

Sorties : la couche de l'itinéraire et la trace GPX (à choisir si vous voulez le fichier). Rien n'est envoyé à
Panoramax.

## Vidéo vers Panoramax { #video }

![Schéma du modèle vidéo](../images/modele-video_vers_panoramax.png)

1. **Extraire les images** géolocalisées (les floues sont écartées).
2. **Envoyer sur Panoramax**.
3. **Attendre le serveur**.
4. **Charger la séquence** dans le projet.

| Paramètre | Valeur par défaut |
|---|---|
| Vidéo | à choisir |
| Trace (GPX ou FIT), si la vidéo n'a pas de GPS | aucune |
| Une image tous les (m) | 5 |
| Ne rien extraire sur les premiers, les derniers mètres | 0 (utile pour ne pas montrer son domicile) |

Sorties : le dossier des images et la séquence. L'extraction demande l'[outil externe](../installation.md).

## Photos et trace GPX vers Panoramax { #photos-gpx }

![Schéma du modèle photos et trace](../images/modele-photos_gpx_vers_panoramax.png)

1. **Positionner les photos** avec la trace, sur des copies : vos fichiers ne sont pas modifiés.
2. **Écarter les floues** parmi les copies.
3. **Envoyer**, **attendre le serveur**, **charger la séquence**.

| Paramètre | Valeur par défaut |
|---|---|
| Dossier des photos | à choisir |
| Trace (GPX ou FIT) | à choisir |
| Fuseau de l'heure des photos par rapport à UTC (h) | 1 (heure d'hiver en France ; 2 en été) |

Sorties : le dossier des copies et la séquence.

## Dossier de photos géolocalisées vers Panoramax { #dossier }

![Schéma du modèle dossier](../images/modele-dossier_vers_panoramax.png)

1. **Écarter les floues** : elles sont déplacées dans le sous-dossier `_flous`, pas supprimées.
2. **Envoyer**, **attendre le serveur**, **charger la séquence**.

| Paramètre | Valeur par défaut |
|---|---|
| Dossier des photos | à choisir |

Sortie : la séquence.

## Utiliser un modèle

- **Lancer** : double-clic dans la boîte à outils.
- **En série** : clic droit, *Exécuter comme processus de lot* (une ligne par vidéo, dossier ou trajet).
- **Adapter** : ouvrez le fichier `.model3` dans *Traitement → Modeleur graphique*, modifiez-le, enregistrez-le sous un
  autre nom.
- **Fichier téléchargé seul** : boîte à outils → icône des modèles → *Ajouter un modèle à la boîte à outils*.
