# Algorithmes Processing

Fournisseur **StreetCam2Panoramax** (`streetcam2panoramax`). Les algorithmes sont disponibles dans la boîte à outils, le
modeleur graphique, le traitement par lots et `qgis_process`. L'assistant s'appuie sur eux.

Paramètres communs aux algorithmes qui parlent au serveur : `INSTANCE` (`ign`, `osm-fr` ou URL) et, en paramètre avancé,
`TOKEN` (sinon : le jeton enregistré dans QGIS).

| Identifiant | Rôle | Paramètres | Sorties |
|---|---|---|---|
| `plan_route` | itinéraire vélo de collecte ([guide](guide/itineraire.md)) | `START_TEXT` ou `START`, `END_TEXT` ou `END`, `STEPS_TEXT` ou `STEPS`, `DETOUR` (30), `YEARS` (2), `INSTANCES`, `ENGINE`, `BASEMAP` | `OUTPUT` (lignes), `GPX`, `LENGTH`, `DIRECT`, `NEW`, `OLD` |
| `login` | se connecter (ouvre le navigateur) | `INSTANCE` | `USER` |
| `inspect_video` | vérifier le GPS d'une vidéo | `VIDEO`, `GPX` (ou FIT), `OFFSET_MS`, `MAX_DOP`, `START` | `TRACK` (ligne), `REPORT`, `DISTANCE_M` |
| `extract_video` | extraire des images (outil externe) | `VIDEOS`, `GPX`, `EVERY` (5 m), `OFFSET_MS`, `HEADING_OFFSET`, `MAX_DOP`, `START`, `BLUR_FILTER`, `TRIM_START`, `TRIM_END`, `MAKE`, `MODEL`, `PYTHON`, `OUTPUT_FOLDER` | dossier, `IMAGES` (points), `COUNT` |
| `sync_offset` | caler une trace : où une image a-t-elle été prise ? | `GPX`, `TIME` (UTC), `POINT`, `OFFSET_MS` | `NEW_OFFSET_MS` |
| `remove_photos` | retirer des photos de l'envoi, ou les remettre | `FOLDER`, `FILES` (séparés par `;`), `START_M`, `END_M`, `RESTORE` | `COUNT`, `FILES_MOVED`, dossier |
| `add_coverage` | afficher la couverture Panoramax | `INSTANCE` | `URL` |
| `tag_pictures` | ajouter des tags à des photos | `FOLDER`, `FILES` (noms ou `*`), `TAGS`, `CLEAR` | `COUNT`, dossier |
| `filter_blur` | écarter les images floues | `FOLDER`, `MIN_SCORE` (80), `RATIO` (0,5), `DRY_RUN` | `TOTAL`, `REJECTED`, dossier |
| `camera_height` | noter la hauteur de la caméra | `FOLDER`, `HEIGHT` (m ; 0 : retirer) | `COUNT` |
| `calibration_status` | état du calage d'une sortie | `FOLDER`, `LENS` | `RESULT` |
| `measure_height` | mesurer la hauteur de la caméra sur une photo | `FOLDER`, `PHOTO`, `METHOD` (0 bande, 1 objet), `POINTS` (`u,v;u,v`), `SIZE` (m), `LENS` | `MEASURE`, `HEIGHT` |
| `locate_point` | situer au sol un pixel visé | `FOLDER`, `PHOTO`, `U`, `V`, `FIRST` (`nom,u,v` d'une visée à croiser), `LENS`, `TERRAIN` (raster) | `RESULT` (JSON) |
| `add_landmark` | ajouter un repère de recalage | `FOLDER`, `PHOTO`, `U`, `V`, `TRUE` (point), `REFERENCE`, `FIRST`, `LENS`, `TERRAIN` | `ID` |
| `remove_calibration` | retirer une mesure ou un repère | `FOLDER`, `KIND` (0 mesure, 1 repère), `NUMBER` | |
| `load_folder` | charger les photos géolocalisées d'un dossier | `FOLDER` | `IMAGES` (points), `TRACK` (ligne), `COUNT` |
| `geotag` | positionner des images avec un GPX | `FOLDER`, `GPX`, `TZ`, `CLOCK_OFFSET`, `OVERWRITE`, `OUTPUT_FOLDER` | dossier, `IMAGES` (points), `TAGGED`, `OUTSIDE` |
| `upload` | envoyer un dossier de JPEG | `FOLDER`, `TITLE`, `VISIBILITY` (0 défaut, 1 moi seul, 2 connectés, 3 public), `TRANSPORT`, `TAGS`, `LENS`, `WEATHER` ([météo](guide/assistant.md#meteo)) ; le [modèle de l'objectif](guide/objectif.md) est joint quand il est connu | `UPLOAD_SET` |
| `check_upload` | vérifier un dossier sans rien envoyer : photos refusées (déjà envoyées, trop proches), objectif reconnu, météo | `FOLDER`, `INSTANCE`, `SKIP_REFUSED`, `LENS`, `WEATHER` | `RESULT` |
| `wait_upload` | attendre la fin du traitement serveur | `UPLOAD_SET`, `TIMEOUT` (900 s) | `UPLOAD_SET`, `STATE`, `ERRORS` |
| `outing_status` | dire où en est un dossier : extrait, contrôlé, envoyé, publié | `FOLDER`, `INSTANCE` | `RESULT` |
| `list_uploads` | lister ses envois | | `OUTPUT` (table) |
| `list_objects` | lister les objets d'un envoi sur le serveur | `UPLOAD_SET` | `OUTPUT` (points), `COUNT` |
| `edit_object` | ajouter, corriger ou supprimer un objet | `ACTION`, `COLLECTION`, `PICTURE`, `ANNOTATION`, `SHAPE`, `TAGS`, `CONFIRM` | `MESSAGE` |
| `edit_tags` | compléter ou corriger les tags d'une campagne envoyée | `UPLOAD_SET`, `CAMPAIGN`, `CAMPAIGN_REMOVE`, `TAGS`, `REMOVE`, `PICTURES`, `LENS`, `HEIGHT`, `FOLDER`, `DRY_RUN` | `PHOTOS`, `CHANGES`, `INFO`, `MESSAGE` |
| `set_visibility` | changer la visibilité | `UPLOAD_SET`, `VISIBILITY` (0 moi seul, 1 connectés, 2 public), `CONFIRM` (exigé pour public) | `UPLOAD_SET` |
| `publish_pictures` | publier ou retirer des photos | `UPLOAD_SET`, `PICTURES` (vide = tout), `PUBLIC`, `CONFIRM` | `RESULT`, `UPLOAD_SET` |
| `delete_upload` | supprimer un envoi | `UPLOAD_SET`, `CONFIRM` (obligatoire) | |
| `load_sequence` | charger une séquence envoyée | `UPLOAD_SET` (lot ou séquence) | `OUTPUT` (points) |

## Modèles prêts à l'emploi

Quatre modèles apparaissent dans la boîte à outils, groupe *Chaînes complètes*. Les modèles d'envoi envoient en « moi seul » par
défaut et ne publient jamais : la publication reste une action séparée.

| Modèle | Enchaînement |
|---|---|
| `itineraire_de_collecte` | trajet de A à B, carte vélo, traces Panoramax et GPX |
| `video_vers_panoramax` | extraire (départ et arrivée coupés au choix), envoyer, attendre le serveur, charger la séquence |
| `photos_gpx_vers_panoramax` | positionner avec la trace, écarter les floues, envoyer, attendre, charger |
| `dossier_vers_panoramax` | photos déjà géolocalisées : écarter les floues, envoyer, attendre, charger |

Pour traiter plusieurs vidéos ou dossiers : clic droit sur le modèle, *Exécuter comme processus de lot*. Pour les
adapter, ouvrez le fichier `.model3` (dossier `models` de l'extension) dans le modeleur graphique et enregistrez-le
sous un autre nom. Connectez-vous une fois avant de lancer un envoi.

Les fichiers se téléchargent aussi séparément : [itineraire_de_collecte.model3](https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases/download/v1.3.0/itineraire_de_collecte.model3), [video_vers_panoramax.model3](https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases/download/v1.3.0/video_vers_panoramax.model3), [photos_gpx_vers_panoramax.model3](https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases/download/v1.3.0/photos_gpx_vers_panoramax.model3), [dossier_vers_panoramax.model3](https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases/download/v1.3.0/dossier_vers_panoramax.model3).

Schémas et paramètres : [les quatre modèles](guide/modeles.md).

## Exemple avec la console Python de QGIS

```python
import processing

r = processing.run("streetcam2panoramax:geotag", {
    "FOLDER": "C:/photos", "GPX": "C:/photos/sortie.gpx", "TZ": 1.0, "CLOCK_OFFSET": 0.0,
    "OVERWRITE": False, "OUTPUT_FOLDER": "C:/photos_geotagues", "IMAGES": "TEMPORARY_OUTPUT",
})
print(r["TAGGED"], "images positionnées")
```

## Critère de netteté

Variance d'un Laplacien sur la luminance, image ramenée à environ 960 px de large, 35 % du bas ignorés (guidon, capot).
Une image est écartée si son score est inférieur à `MIN_SCORE`, ou inférieur à `RATIO` fois la médiane de ses voisines.
Ordres de grandeur mesurés : image de jour nette autour de 1000, image très floue autour de 25. Une scène pauvre en
détails (ciel, route lisse) a naturellement un score bas.
