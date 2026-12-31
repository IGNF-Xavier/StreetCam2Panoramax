# Contrat d'échange entre StreetCam2Panoramax et Panoramax2Vector (version 2)

[StreetCam2Panoramax](https://ignf-xavier.github.io/StreetCam2Panoramax/) prépare et publie les photos,
[Panoramax2Vector](https://ignf-xavier.github.io/Panoramax2Vector/) en tire des données vecteur. Les deux
extensions ne s'appellent jamais : tout ce que la première établit voyage avec les photos, sur l'instance
Panoramax, et la seconde le lit. Quand une information manque, parce que les photos viennent d'ailleurs,
Panoramax2Vector permet de la saisir ou de la mesurer.

Ce texte est la référence commune. Il se corrige dans le dépôt Panoramax2Vector (`contrat/CONTRAT.md`),
puis se recopie dans StreetCam2Panoramax avec les cas de référence qui l'accompagnent.

## 1. Ce qui s'échange

| Canal | Contenu | Publie | Lit |
|---|---|---|---|
| Tags `camera:distortion`, `camera:warp` | modèle de l'objectif | StreetCam2Panoramax | Panoramax2Vector |
| Tags `camera:attitude`, `pers:pitch`, `pers:roll` | inclinaison de chaque photo | StreetCam2Panoramax | les deux et la visionneuse Panoramax |
| Tag `camera:height` | hauteur de la caméra | StreetCam2Panoramax | Panoramax2Vector |
| Tags `position:shift`, `position:landmark` | recalage des positions | StreetCam2Panoramax | Panoramax2Vector |
| Métadonnées de l'instance | position, heure, cap, appareil | StreetCam2Panoramax | Panoramax2Vector |
| Annotations | cadres autour des objets | StreetCam2Panoramax | Panoramax2Vector |
| Dossier des objectifs, `cameras.json`, `warp.json` | modèles d'objectif | StreetCam2Panoramax | Panoramax2Vector, qui peut les importer |

Les photos, leurs coordonnées et leurs métadonnées EXIF et XMP ne sont pas modifiées : les tags ajoutent
l'information à côté.

## 2. Objectif

### 2.1 Conventions

| Sujet | Convention |
|---|---|
| Image | pixels, origine en haut à gauche, x vers la droite, y vers le bas |
| Focale | fraction du plus grand côté, sans unité |
| `c_x`, `c_y` | écart au centre, fraction du plus grand côté, y vers le bas |
| `width`, `height` | seul leur rapport compte |
| Projections | `perspective` et `fisheye` (`focal`, `k1`, `k2`), `brown` (`focal_x`, `focal_y`, `c_x`, `c_y`, `k1`, `k2`, `p1`, `p2`, `k3`), `fisheye_opencv` (`focal_x`, `focal_y`, `c_x`, `c_y`, `k1` à `k4`) |
| Étirement (`camera:warp`) | `x = u/width − 0,5`, `y = v/height − 0,5`, `x' = Σ c·xⁱ·yʲ` (de même `y'`), puis le modèle `camera` au pixel `((x'+0,5)·camera.width, (y'+0,5)·camera.height)` |

Une photo porte `camera:distortion` ou `camera:warp`, jamais les deux.

### 2.2 Ce qu'un modèle doit respecter

À contrôler avant de publier ; un modèle qui n'y répond pas est refusé à la lecture.

| Règle | Seuil |
|---|---|
| Objet JSON, projection connue | |
| Champs obligatoires numériques et finis ; `width`, `height` et focales positifs | |
| Focales | entre 0,05 et 20 |
| Aller-retour pixel, rayon, pixel, à mi-distance et aux coins | écart d'au plus 0,5 % du plus grand côté |
| Étirement : `polynomial`, puissances entières | de 0 à 9, 40 termes au plus |
| Étirement : aller-retour à 50 % et 95 % | écart d'au plus 0,5 % |
| Valeur d'un tag | 2048 caractères au plus |
| Rapport largeur sur hauteur du modèle et de la photo | écart d'au plus 0,02 |

### 2.3 En cas d'écart

| Cas | À la publication | À la lecture |
|---|---|---|
| Modèle invalide dans un fichier choisi par l'utilisateur | envoi arrêté, avec la raison : rien ne part sans le tag voulu | tag ignoré, motif affiché et enregistré |
| Autre modèle invalide | message avec la raison, photos publiées sans ce tag | de même |
| Tag de plus de 2048 caractères | message | tag ignoré |
| Rapport différent de celui de la photo | modèle non appliqué | avertissement, sans refus : les photos sont déjà en ligne |
| Fichier à plusieurs caméras dont une invalide | fichier refusé, avec le nom de la caméra | de même |
| Entrée d'étirement sans réglages | laissée de côté, les autres entrées du fichier restent lues | de même |

Mesurer un objectif : [guide de StreetCam2Panoramax](https://ignf-xavier.github.io/StreetCam2Panoramax/guide/objectif/).
L'usage qu'en fait la saisie : [Méthodes, objectif](https://ignf-xavier.github.io/Panoramax2Vector/methodes.html#objectif)
et [images étirées](https://ignf-xavier.github.io/Panoramax2Vector/methodes.html#etirees).

## 3. Tags de calibration

Chaque valeur est un objet JSON compact de 2048 caractères au plus, avec un champ `v` obligatoire qui
vaut 1. Une autre version est ignorée, avec un message. Une clé peut être préfixée par son origine
(`origine|clé`).

| Tag | Porté par | Contenu |
|---|---|---|
| `camera:attitude` | chaque photo | `tangage`, `roulis` (degrés, 45 au plus), `source` (`gopro`, `image`, `saisie`, `exif`), `incertitude` (absente avec `exif`) |
| `camera:height` | chaque photo du montage | `m` (de 0,5 à 5,0), `methode` (`ruban`, `bande_pietonne`, `objet_connu`, `saisie`), `statut`, `mesures`, `ecart` |
| `position:shift` | chaque photo recalée | `e`, `n` (mètres, norme de 30 au plus), `ref`, `origine` (`repere` ou `interpole`), `jeu` (identifiant du recalage) |
| `position:landmark` | toute photo qui porte `position:shift`, un tag par repère dont vient son décalage | `id`, `photo` (nom du fichier d'origine), `heure`, `calcule` [lon, lat], `vrai` [lon, lat], `ref`, `jeu` |

```json
camera:attitude    {"v":1,"tangage":6.2,"roulis":-0.8,"source":"gopro","incertitude":0.5}
camera:height      {"v":1,"m":1.20,"methode":"bande_pietonne","statut":"etalonnee","mesures":3,"ecart":0.03}
position:shift     {"v":1,"e":1.42,"n":-0.85,"ref":"PCRS","origine":"interpole","jeu":"a1f3"}
position:landmark  {"v":1,"id":"r1","photo":"img_000001.jpg","heure":"2026-12-07T09:15:02Z","calcule":[2.4272800,48.8478000],"vrai":[2.4272993,48.8477924],"ref":"PCRS","jeu":"a1f3"}
```

`position:shift` donne le décalage de chaque photo sans recalculer toute la séquence ;
`position:landmark` dit d'où il vient. L'identifiant Panoramax n'existant pas encore à l'envoi, la photo
pointée est désignée par son nom et son heure.

### Angles

Tangage positif quand la caméra regarde vers le haut, roulis positif quand son côté droit descend, comme
dans la visionneuse Panoramax. `pers:pitch` et `pers:roll` portent les mêmes valeurs que
`camera:attitude`. Des angles publiés entre 0 et 360 degrés sont ramenés autour de zéro (348,5 vaut
−11,5).

### Quand un tag ne peut pas être lu

| Cas | Effet |
|---|---|
| Illisible, trop long, version inconnue, champ manquant, valeur hors bornes | ignoré, avec le motif |
| Clé à valeur unique portée deux fois avec des valeurs différentes | ignorée (`position:landmark` admet plusieurs valeurs) |
| Hauteur dont le `statut` n'est ni `etalonnee` ni `saisie` | appliquée et signalée à vérifier |

Mesurer une hauteur et recaler : [guide de StreetCam2Panoramax](https://ignf-xavier.github.io/StreetCam2Panoramax/guide/calage/).
L'usage qu'en fait la saisie : [inclinaison](https://ignf-xavier.github.io/Panoramax2Vector/methodes.html#inclinaison),
[étalonnage de la hauteur](https://ignf-xavier.github.io/Panoramax2Vector/methodes.html#etalonnage),
[recalage](https://ignf-xavier.github.io/Panoramax2Vector/methodes.html#recalage).

## 4. Qui l'emporte

StreetCam2Panoramax écrit les tags à l'envoi : les calibrations se font avant de publier. Une valeur
publiée se corrige dans Panoramax2Vector, qui n'écrit rien sur l'instance.

| Valeur | Ordre de priorité, le premier trouvé l'emporte, jamais de cumul |
|---|---|
| Réglage en général | réglage de l'opérateur, tag, métadonnée de la photo, valeur par défaut |
| Inclinaison | mesure de l'opérateur, `camera:attitude`, `pers:`, champs EXIF et XMP |
| Hauteur de caméra | étalonnée ou saisie, puis vérifiée dans le GeoPackage, tag, métadonnée, valeur d'un autre jour, 2,00 m |
| Recalage | les repères posés dans Panoramax2Vector remplacent les tags pour toute la campagne ; une position RTK fixée n'est pas décalée |

Champs EXIF et XMP lus pour l'inclinaison, chaque angle séparément : `Xmp.Camera.Pitch` et `Roll`, puis
`Xmp.GPano.PosePitchDegrees` et `PoseRollDegrees`.

## 5. Recalage : portions, jalons, repères

Les deux extensions placent les jalons et jugent chaque photo de la même façon (`route.py` et
`shift_math.py`, communs).

| Terme | Définition |
|---|---|
| Portion | suite de photos de la séquence sans saut de plus de 50 m ni silence de plus de 10 minutes |
| Distance le long du parcours | cumulée dans l'ordre de la séquence ; un déplacement de moins de 3 m est du bruit. Un aller-retour est une autre partie du parcours, même dans la même rue |
| Repère | une marque au sol vue dans une photo et retrouvée sur une orthophoto ou un plan : son décalage vaut `vrai − calcule` |
| Portée d'un repère | 200 m et 10 minutes autour de la photo qui a servi à le mesurer ; entre deux repères, le décalage va de l'un à l'autre au rythme de l'horloge |
| Jalon | endroit où un repère est attendu : aux deux bouts de chaque portion et tous les 175 m environ entre eux, plus une proposition après un virage de plus de 45° s'il n'y en a pas déjà un à moins de 60 m |
| Photo encadrée | un repère de chaque côté, à 200 m au plus l'un de l'autre le long du parcours, dans la même portion |
| Photo prolongée | décalée par un repère d'un seul côté |
| Photo non recalée | hors de portée de tout repère |
| Repère à vérifier | écart de plus de 3 m avec ce que disent les autres, ou de plus de deux fois l'écart habituel quand il dépasse 1 m |

## 6. Ce que Panoramax2Vector garde avec les objets

Ces données restent dans le GeoPackage de l'utilisateur. Elles sont décrites ici pour qu'un autre outil
puisse les relire.

### Champ `visees` (version 2)

```json
{"version": 2, "hauteur_camera_m": 1.2, "correction_cap_deg": 0.0,
 "modeles": {"<clé>": {"projection_type": "fisheye_opencv"}},
 "points": [{"position": [2.4272600, 48.8477800],
   "visees": [{"photo": "<id>", "lon": 2.4272536, "lat": 48.847772,
     "azimut": 93.214, "site": -11.402, "inclinaison_connue": true,
     "hauteur_m": 1.2, "correction_cap_deg": 0.0,
     "campagne": "20261207-1A2B", "appareil": "<appareil>", "objectif": "<objectif>",
     "pixel": {"x": 0.512340, "y": 0.731200},
     "image": {"largeur": 1920, "hauteur": 1080, "champ_deg": 102},
     "modele": "<clé ou null>", "cap_photo_deg": 93.0,
     "tangage": 0.0, "roulis": 0.0, "source_attitude": "aucune"}]}]}
```

| Clé | Convention |
|---|---|
| `position` | position du sommet `[lon, lat]`, pour reconnaître une géométrie retouchée à la main |
| `campagne` | code de la campagne de la photo : un objet peut être visé depuis plusieurs, chacune avec ses réglages |
| `pixel` | rapporté à la largeur et à la hauteur de la photo, de 0 à 1, origine en haut à gauche, avant toute correction |
| `modele` | renvoie à `modeles` ; `null` : sténopé sur `champ_deg`, ou équirectangulaire |
| `cap_photo_deg` | cap de la photo lu à la saisie |
| `decalage`, `decalage_tag`, `precision_m`, `heure`, `rtk` | présents quand ils sont connus |

Un recalcul part du pixel : modèle, puis tangage et roulis, puis cap et correction. Une visée sans pixel
garde son azimut et son site. Toute réécriture de `visees` conserve les clés qu'elle ne connaît pas.

### Champ `photos_sources`

Liste des photos visées : `photo`, `url`, `campagne`, `prise_de_vue`, `azimut`, `site`.

## 7. Cas de référence

Le dossier `contrat/` contient des exemples de tags, de modèles d'objectif, de hauteurs, de recalages et de
parcours (portions, jalons, couverture, repères à vérifier), avec le résultat attendu. Les deux extensions les exécutent dans leurs tests : voir
`contrat/README.md`.
