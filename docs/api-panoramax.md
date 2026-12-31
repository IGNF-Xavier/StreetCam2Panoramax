# API Panoramax et restitution photogrammétrique

Cette page est commune à [StreetCam2Panoramax](https://ignf-xavier.github.io/StreetCam2Panoramax/), qui publie les
photos, et à [Panoramax2Vector](https://ignf-xavier.github.io/Panoramax2Vector/), qui en tire des données vecteur.
Elle dit ce que l'API de Panoramax permet, ce qu'elle ne permet pas, propose des enrichissements qui ne demandent
aucun écran nouveau, et donne le modèle de tags complet.

Relevé du 31 décembre 2026 sur [panoramax.ign.fr](https://panoramax.ign.fr/api/docs/swagger), API 2.17.1 : la
spécification OpenAPI, la [documentation](https://docs.panoramax.fr/), le
[lecteur de métadonnées du serveur](https://gitlab.com/panoramax/server/geo-picture-tag-reader) et la lecture des
353 photos de la campagne « Montreuil à vélo ». Une autre instance ou une autre version peut répondre autrement.

## 1. Ce que l'API permet

### Envoyer

| Possibilité | Détail |
|---|---|
| Regrouper un envoi | `POST /api/upload_sets` : titre, métadonnées libres (`metadata`), tags appliqués aux séquences, découpage en séquences (100 m ou 300 s par défaut), doublons (1 m et 60° par défaut), tri |
| Joindre à chaque photo | tags (`semantics`), annotations (un cadre ou un polygone en pixels), identifiant de la photo choisi à l'avance (`picture_id`) |
| Remplacer une métadonnée | `override_capture_time`, `override_latitude`, `override_longitude`, et `override_Exif.…` ou `override_Xmp.…` pour tout champ |
| Floutage | le serveur floute, sauf si la photo est déclarée déjà floutée (`isBlurred`) |

### Ce que le serveur tire du fichier

| Information | Champs lus |
|---|---|
| Position et heure | GPS EXIF ou XMP, `DateTimeOriginal`, `SubSecTimeOriginal` |
| Cap | `GPSImgDirection`, `GPSTrack` |
| Tangage et roulis | `Xmp.Camera.Pitch` et `Roll`, `Xmp.GPano.PosePitchDegrees` et `PoseRollDegrees` |
| Précision horizontale | `GPSHPositioningError` ; à défaut 3 × `GPSDOP` (1 × en différentiel) ; à défaut une valeur selon l'appareil |
| Champ de vue et capteur | marque et modèle, focale si elle est écrite, base d'appareils du serveur : `pers:interior_orientation` |
| Autres champs EXIF et XMP | conservés et rendus dans `properties.exif` |

### Lire

| Possibilité | Détail |
|---|---|
| Toute une campagne en une requête | `GET /api/search?collections=…&limit=10000` : 353 photos avec leurs tags, 2 Mo |
| Chercher par emprise | `bbox` |
| Chercher les photos qui regardent un point | `place_position`, `place_distance`, `place_fov_tolerance` |
| Chercher par tag | `filter="semantics.camera:height" IS NOT NULL`, égalité et `IN` |
| Suivre la séquence | photo précédente et suivante, rang dans la séquence |
| Détections de l'instance | panneaux et passages piétons en annotations, avec modèle et confiance : présentes sur 91 des 353 photos |

### Modifier après publication

| Possibilité | Qui |
|---|---|
| Ajouter ou supprimer un tag (`PATCH` d'une photo, d'une séquence ou d'une annotation) | tout compte connecté |
| Corriger position, cap, tangage, roulis, heure d'une photo | son auteur ; les autres comptes si les réglages de l'auteur ou de l'instance le permettent |
| Ajouter une annotation | compte connecté ; sa forme ne se modifie pas, elle se supprime et se recrée |

Les corrections de position et d'angle passées par `PATCH` ne sont pas réécrites dans les EXIF de la photo.

## 2. Ce que l'API ne permet pas

| Besoin | Constat | Réponse actuelle |
|---|---|---|
| Modèle d'objectif (distorsion, centre optique) | seuls la focale, le champ de vue et les dimensions | tags `camera:distortion` et `camera:warp` |
| Hauteur de caméra | aucune métadonnée | tag `camera:height` |
| Précision de l'orientation, précision en altitude | aucune métadonnée ; une seule précision horizontale | `incertitude` de `camera:attitude` |
| Calcul photogrammétrique (points homologues, ajustement, position d'un objet) | aucun point d'accès | calculs dans Panoramax2Vector |
| Protéger ses tags | tout compte peut les supprimer ; pas d'historique dans la spécification | garder les valeurs avec la campagne |
| Croiser plusieurs tags dans une recherche | annoncé non pris en charge par la spécification | chercher sur un tag, trier ensuite |
| Valeurs longues | 256 caractères par clé, 2048 par valeur | un tag par élément |

## 3. Propositions sans interface

Tout ce qui suit s'enregistre ou se calcule automatiquement, à la préparation, à l'envoi ou à la lecture. Ces
propositions ne font pas partie du [contrat d'échange](https://ignf-xavier.github.io/Panoramax2Vector/contrat.html)
tant qu'elles n'y sont pas inscrites.
Elles sont classées par priorité. SC désigne StreetCam2Panoramax, P2V Panoramax2Vector.


| N° | Proposition | Comment | Gain pour la restitution |
|---|---|---|---|
| 1 | **Précision GPS réelle** (SC) | écrire `Exif.GPSInfo.GPSDOP`, déjà lu dans la vidéo | le serveur calcule une précision par photo au lieu des 4 m par défaut ; les photos douteuses se repèrent |
| 2 | **Photos qui voient le même point** (P2V) | `place_position` sur un point visé | plus de visées, donc des croisements plus sûrs, y compris depuis d'autres campagnes et d'autres contributeurs |
| 3 | **Détections de l'instance** (P2V) | lire les annotations de panneaux (`traffic_sign`) et de passages piétons (`highway`) | objets déjà repérés dans l'image, à positionner par croisement ; les passages piétons signalent où étalonner la hauteur |
| 4 | **Exposition** (SC) | `Exif.Photo.ExposureTime` et `ISOSpeedRatings`, depuis les flux `SHUT` et `ISOE` de la GoPro | flou estimé (vitesse × temps de pose) : écarter les photos floues avant de pointer |
| 5 | **Réglages de la vidéo** (SC et P2V) | tag `camera:video` | un modèle d'objectif n'est juste que pour un format, un champ et une stabilisation donnés |
| 6 | **Qualité de position** (SC et P2V) | tag `position:accuracy` | type de fixe et DOP, puis écart restant après recalage : une précision à reporter sur les objets |
| 7 | **Retour à la vidéo** (SC) | tag `capture:frame` | retrouver les images voisines d'une photo pour en extraire d'autres ou densifier une zone |
| 8 | **Identifiants choisis à l'envoi** (SC et P2V) | `picture_id`, puis `picture` dans `position:landmark` et `position:skipped` | un repère désigne sa photo sans dépendre du nom ni de l'heure |
| 9 | **Repères visibles sur la photo** (SC et P2V) | annotation au pixel pointé, à l'envoi | le repère se contrôle dans la visionneuse et se retrouve par recherche |
| 10 | **Boîtier** (SC) | `Exif.Photo.BodySerialNumber` | distinguer deux caméras du même modèle qui n'ont pas la même hauteur ni le même objectif ; le numéro devient public |

Deux sujets demandent une décision avant tout développement.

| Sujet | Question |
|---|---|
| Publier les corrections de Panoramax2Vector | l'API le permet ; le contrat dit aujourd'hui que Panoramax2Vector n'écrit rien sur l'instance |
| Mouvement de la caméra | la vidéo contient accéléromètre (`ACCL`), gyroscope (`GYRO`) et rotation (`CORI`) ; leur intérêt (stabilité du cap, vibrations) reste à mesurer avant de définir un tag |

## 4. Modèle de tags

Chaque valeur est un objet JSON compact avec `v` égal à 1, de 2048 caractères au plus.

### En service (contrat d'échange, version 2)

| Tag | Porté par | Champs |
|---|---|---|
| `camera:distortion` | chaque photo | modèle OpenSfM : `projection_type`, `width`, `height`, `focal` ou `focal_x` et `focal_y`, `c_x`, `c_y`, `k1` à `k4`, `p1`, `p2` ; description : `make`, `camera_model`, `name`, `source` |
| `camera:warp` | chaque photo, à la place du précédent | `polynomial` (termes en x et y) et `camera` (modèle OpenSfM) |
| `camera:attitude` | chaque photo | `tangage`, `roulis` (degrés), `source` (`gopro`, `image`, `saisie`, `exif`), `incertitude` |
| `pers:pitch`, `pers:roll` | propriétés de la photo | mêmes angles, pour la visionneuse |
| `camera:height` | chaque photo | `m`, `methode` (`ruban`, `bande_pietonne`, `objet_connu`, `saisie`), `statut`, `mesures`, `ecart` |
| `position:shift` | chaque photo recalée | `e`, `n` (mètres), `ref`, `origine` (`repere`, `interpole`), `jeu` |
| `position:landmark` | photo recalée, un tag par repère | `id`, `photo`, `heure`, `calcule`, `vrai`, `ref`, `jeu`, `pixel` |
| `position:skipped` | photo d'un jalon sans repère | `photo`, `heure` |

Les règles de validité, de priorité et les cas d'erreur sont dans le
[contrat d'échange](https://ignf-xavier.github.io/Panoramax2Vector/contrat.html), qui fait référence.

### Proposés

| Tag | Porté par | Champs |
|---|---|---|
| `camera:video` | chaque photo | `largeur`, `hauteur` (pixels de la vidéo), `ips`, `champ` (réglage de la caméra), `stabilisation` (texte, `non` si coupée), `lecture_ms` (temps de lecture du capteur, s'il est connu) |
| `position:accuracy` | chaque photo | `dop`, `fixe` (0, 2 ou 3), `h_m` (précision horizontale en mètres), `origine` (`gps`, `recalage`), `residu_m` après recalage |
| `capture:frame` | chaque photo | `video` (nom du fichier), `t` (secondes depuis le début) |

```json
camera:video       {"v":1,"largeur":1920,"hauteur":1080,"ips":30,"champ":"Large","stabilisation":"non"}
position:accuracy  {"v":1,"dop":1.1,"fixe":3,"h_m":3.3,"origine":"gps"}
capture:frame      {"v":1,"video":"GX011654.MP4","t":12.4}
```

Deux champs s'ajoutent à des tags existants : `picture` (identifiant Panoramax de la photo pointée) dans
`position:landmark` et `position:skipped`.

| Annotation proposée | Forme | Tags |
|---|---|---|
| Repère de recalage | petit carré autour du pixel pointé | `photogrammetry:role=landmark`, `photogrammetry:landmark=r1` |
| Mesure de hauteur | cadre autour de la bande ou de l'objet mesuré | `photogrammetry:role=height_reference` |

### Modèle complet d'une photo

| Famille | Où | Contenu |
|---|---|---|
| Quand et où | EXIF | heure à la milliseconde, position, altitude, cap, vitesse, DOP |
| Appareil | EXIF | marque, modèle, numéro de boîtier, temps de pose, sensibilité |
| Objectif et image | tags | `camera:distortion` ou `camera:warp`, `camera:video` |
| Orientation et hauteur | tags, `pers:` | `camera:attitude`, `pers:pitch`, `pers:roll`, `camera:height` |
| Recalage et qualité | tags | `position:shift`, `position:landmark`, `position:skipped`, `position:accuracy` |
| Origine | tag, API | `capture:frame`, `picture_id` |
