# API Panoramax et restitution photogrammétrique

Cette page est commune à [StreetCam2Panoramax](https://ignf-xavier.github.io/StreetCam2Panoramax/), qui publie les
photos, et à [Panoramax2Vector](https://ignf-xavier.github.io/Panoramax2Vector/), qui en tire des données vecteur.
Elle dit ce que l'API de Panoramax permet, ce qu'elle ne permet pas, fait le point sur les enrichissements qui
ne demandent aucun écran nouveau, donne le modèle de tags complet et suggère, au chapitre 5, des évolutions à l'équipe de
l'API Panoramax.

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

## 3. Enrichissements sans écran nouveau : état

Ils s'enregistrent ou se calculent à la préparation, à l'envoi ou à la lecture. SC désigne StreetCam2Panoramax,
P2V Panoramax2Vector. « Fait » veut dire développé : la version diffusée des extensions peut être en retard.

| N° | Point | État | Ce qui est fait, ou manque |
|---|---|---|---|
| 1 | Précision GPS réelle | fait (SC) | `Exif.GPSInfo.GPSDOP` écrit dans chaque photo, d'où le serveur tire une précision |
| 2 | Photos qui voient le même point | fait (P2V) | recherche `place_position` sur un point visé |
| 3 | Détections de l'instance | fait (P2V) | panneaux et passages piétons lus dans les annotations |
| 4 | Exposition | fait (SC et P2V) | temps de pose et sensibilité écrits, photos probablement floues signalées |
| 5 | Réglages de la vidéo | fait (SC et P2V) | tag `camera:video`, comparé au modèle d'objectif |
| 6 | Qualité de position | fait (SC et P2V) | tag `position:accuracy`, mis à jour après un recalage |
| 7 | Retour à la vidéo | fait (SC) | tag `capture:frame` |
| 8 | Identifiants choisis à l'envoi | fait (SC et P2V) | `picture_id`, puis `picture` dans les tags de repère |
| 9 | Repères visibles sur la photo | fait (SC et P2V) | annotation au pixel pointé |
| 10 | Publication des corrections | fait (P2V) | tags, tangage et roulis des photos du compte connecté, à la demande |
| 11 | Flou par le mouvement de la caméra | fait (SC et P2V) | tag `camera:motion`, tiré du gyroscope |
| 12 | Cap tiré de l'orientation de la caméra (`CORI`) | à venir | à confirmer sur des points connus ; `camera:heading` l'annoncera |

## 4. Modèle de tags

Chaque valeur est un objet JSON compact avec `v` égal à 1, de 2048 caractères au plus.

### Au contrat d'échange (version 2)

| Tag | Porté par | Champs |
|---|---|---|
| `camera:distortion` | chaque photo | modèle OpenSfM : `projection_type`, `width`, `height`, `focal` ou `focal_x` et `focal_y`, `c_x`, `c_y`, `k1` à `k4`, `p1`, `p2` ; description : `make`, `camera_model`, `name`, `source` |
| `camera:warp` | chaque photo, à la place du précédent | `polynomial` (termes en x et y) et `camera` (modèle OpenSfM) |
| `camera:attitude` | chaque photo | `tangage`, `roulis` (degrés), `source` (`gopro`, `image`, `saisie`, `exif`), `incertitude` |
| `pers:pitch`, `pers:roll` | propriétés de la photo | mêmes angles, pour la visionneuse |
| `camera:height` | chaque photo | `m`, `methode` (`ruban`, `bande_pietonne`, `objet_connu`, `saisie`), `statut`, `mesures`, `ecart` |
| `position:shift` | chaque photo recalée | `e`, `n` (mètres), `ref`, `origine` (`repere`, `interpole`), `jeu` |
| `position:landmark` | photo recalée, un tag par repère | `id`, `photo`, `heure`, `calcule`, `vrai`, `ref`, `jeu`, `pixel`, `picture` (identifiant Panoramax de la photo pointée) |
| `position:skipped` | photo d'un jalon sans repère | `photo`, `heure`, `picture` |
| `position:accuracy` | chaque photo | `h_m` (précision horizontale en mètres), `origine` (`gps`, `recalage`), `dop`, `fixe` (0, 2 ou 3), `residu_m` après recalage |
| `camera:video` | chaque photo | `largeur`, `hauteur` (pixels de la vidéo), `ips`, `champ` (réglage de la caméra), `stabilisation` (`non` si coupée), `lecture_ms` |
| `capture:frame` | chaque photo | `video` (nom du fichier), `t` (secondes depuis le début) |
| `camera:motion` | chaque photo | `rotation_dps` (rotation pendant la pose), `flou_px` (déplacement correspondant) |
| `camera:heading` | chaque photo au cap établi avant l'envoi (pas encore publié) | `source` ; le cap reste dans la photo |

Les règles de validité, de priorité et les cas d'erreur sont dans le
[contrat d'échange](https://ignf-xavier.github.io/Panoramax2Vector/contrat.html), qui fait référence.

| Annotation | Forme | Tags |
|---|---|---|
| Repère de recalage | petit carré autour du pixel pointé | `photogrammetry:role=landmark`, `photogrammetry:landmark=r1` |
| Mesure de hauteur | cadre autour de la bande ou de l'objet mesuré | `photogrammetry:role=height_reference` |

### Modèle complet d'une photo

| Famille | Où | Contenu |
|---|---|---|
| Quand et où | EXIF | heure à la milliseconde, position, altitude, cap, vitesse, DOP |
| Appareil | EXIF | marque, modèle, temps de pose, sensibilité |
| Objectif et image | tags | `camera:distortion` ou `camera:warp`, `camera:video` |
| Orientation et hauteur | tags, `pers:` | `camera:attitude`, `pers:pitch`, `pers:roll`, `camera:height` |
| Recalage et qualité | tags | `position:shift`, `position:landmark`, `position:skipped`, `position:accuracy` |
| Mouvement et cap | tags | `camera:motion` ; `camera:heading` (lu, pas encore publié) |
| Origine | tag, API | `capture:frame`, `picture_id` |
| Sur l'image | annotations | repères de recalage, mesures de hauteur (`photogrammetry:role`), objets encadrés, détections de l'instance |

## 5. Suggestions à l'équipe de l'API Panoramax

Ces évolutions portent sur l'API et les données, sans interface. Elles visent la restitution photogrammétrique :
garder ce que les caméras et les campagnes savent, et le rendre lisible par tous les outils, pas seulement par
les deux extensions. Elles s'appuient sur le relevé ci-dessus et sur
[l'extension STAC perspective-imagery](https://github.com/stac-extensions/perspective-imagery), que les photos
de Panoramax déclarent déjà.

### Décrire la prise de vue

| N° | Suggestion | Aujourd'hui | Gain |
|---|---|---|---|
| A1 | **Publier la calibration de l'objectif** : accepter à l'envoi un modèle au format OpenSfM et en remplir `pers:interior_orientation` (`principal_point_offset`, `radial_distortion`, `affine_distortion`, `pixel_spacing`, `calibration_date`, `camera_id`) | le format OpenSfM décrit la distorsion et le centre optique, et le standard prévoit ces champs ; l'API publie la marque, le modèle, la focale, le champ de vue et les dimensions | tout outil peut redresser une visée sans connaître un tag particulier |
| A2 | **Garder le modèle entier quand le standard ne suffit pas** : grand angle (`fisheye_opencv`, exprimé autrement que les quatre coefficients du standard) et images étirées, sur la base de `camera:distortion` et `camera:warp` | tags libres, que le serveur n'interprète pas | les caméras d'action, très déformantes, deviennent exploitables |
| A3 | **Compléter l'orientation** : proposer `pers:yaw`, `pers:pitch` et `pers:roll` à l'extension, ou publier aussi `pers:omega`, `pers:phi`, `pers:kappa` | Panoramax publie `pers:pitch` et `pers:roll`, absents de la version 1.0.0 de l'extension déclarée | des angles conformes au standard, lisibles par les logiciels de photogrammétrie |
| A4 | **Publier l'altitude** (`pers:perspective_center` et `pers:vertical_crs`), sans l'arrondir | l'altitude reste dans les EXIF ; le lecteur du serveur l'arrondit au mètre ; la géométrie est en deux dimensions | restitution en trois dimensions |
| A5 | **Ajouter la hauteur de la caméra au-dessus du sol** | aucune métadonnée ; tag `camera:height` | position d'un point au sol depuis une seule photo |
| A6 | **Publier une précision par grandeur** : verticale et orientation, en plus de l'horizontale | une seule précision horizontale | une incertitude calculable pour chaque objet relevé |

### Chercher et lire

| N° | Suggestion | Aujourd'hui | Gain |
|---|---|---|---|
| B1 | **Croiser plusieurs tags et comparer des nombres** dans `filter` | la spécification annonce un seul tag à la fois, en égalité ou `IN` | trouver les photos calibrées et assez précises en une requête |
| B2 | **Porter ce qui est commun au niveau de la séquence**, comme le standard le conseille | le modèle d'objectif est répété sur chaque photo | réponses plus légères, une seule valeur à corriger |

### Écrire et protéger

| N° | Suggestion | Aujourd'hui | Gain |
|---|---|---|---|
| C1 | **Modifier les tags de plusieurs photos en une requête**, avec un résultat par photo | un `PATCH` par photo : 353 requêtes pour une campagne | corrections plus rapides, sans campagne à moitié modifiée |
| C2 | **Laisser l'auteur réserver certains tags**, et publier qui a ajouté ou supprimé quoi | tout compte peut supprimer un tag ; la spécification n'expose pas d'historique | une calibration sur laquelle on peut compter |
| C3 | **Accepter des annotations ponctuelles**, en coordonnées décimales | cadre ou polygone, en pixels entiers | pointer une marque au sol ou un point d'appui sans l'entourer |
| C4 | **Relier les annotations d'un même objet d'une photo à l'autre** | chaque annotation est isolée | points homologues partagés, base d'un ajustement photogrammétrique |

### Priorité proposée

| Ordre | Suggestions | Pourquoi |
|---|---|---|
| 1 | A1, A4, A6 | champs standards ou données déjà présentes dans les fichiers |
| 2 | C2, C1 | fiabilité et coût de la publication des calibrations |
| 3 | A2, A3, A5, B1, B2, C3, C4 | demandent une convention avec la communauté ou avec le standard |

La [documentation des tags](https://docs.panoramax.fr/tags/syntax/) recommande de discuter avec la communauté
tout nouveau tag : le modèle du chapitre 4 peut servir de base à cet échange.
