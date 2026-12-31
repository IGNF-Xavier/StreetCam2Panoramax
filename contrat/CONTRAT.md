# Contrat d'échange entre StreetCam2Panoramax et Panoramax2Vector (version 2)

[StreetCam2Panoramax](https://ignf-xavier.github.io/StreetCam2Panoramax/) prépare et publie les photos,
[Panoramax2Vector](https://ignf-xavier.github.io/Panoramax2Vector/) en tire des données vecteur. Les deux
extensions ne s'appellent jamais : tout ce que la première établit voyage avec les photos, sur l'instance
Panoramax, et la seconde le lit ; elle peut publier ses corrections (§ 4.1). Quand une information manque, parce que les photos viennent d'ailleurs,
Panoramax2Vector permet de la saisir ou de la mesurer.

Ce texte est la référence commune. Il se corrige dans le dépôt Panoramax2Vector (`contrat/CONTRAT.md`),
puis se recopie dans StreetCam2Panoramax avec les cas de référence qui l'accompagnent.

## 1. Ce qui s'échange

| Canal | Contenu | Publie | Lit |
|---|---|---|---|
| Tags `camera:distortion`, `camera:warp` | modèle de l'objectif | StreetCam2Panoramax ; corrections : Panoramax2Vector | Panoramax2Vector |
| Tags `camera:attitude`, `pers:pitch`, `pers:roll` | inclinaison de chaque photo | StreetCam2Panoramax ; corrections : Panoramax2Vector | les deux et la visionneuse Panoramax |
| Tag `camera:height` | hauteur de la caméra | StreetCam2Panoramax ; corrections : Panoramax2Vector | Panoramax2Vector |
| Tags `position:shift`, `position:landmark`, `position:skipped` | recalage des positions | StreetCam2Panoramax ; corrections : Panoramax2Vector | Panoramax2Vector |
| Tag `position:accuracy` | précision de chaque position | StreetCam2Panoramax ; après un recalage : Panoramax2Vector | Panoramax2Vector |
| Tags `camera:video`, `capture:frame` | réglages de la vidéo, instant de la photo dans la vidéo | StreetCam2Panoramax | Panoramax2Vector |
| Tag `camera:motion` | rotation de la caméra pendant la pose | StreetCam2Panoramax | Panoramax2Vector |
| Tag `camera:heading` | le cap publié a été établi avant l'envoi | StreetCam2Panoramax, pas encore | Panoramax2Vector |
| Métadonnées de l'instance | position, heure, cap, appareil | StreetCam2Panoramax | Panoramax2Vector |
| Annotations | cadres autour des objets | StreetCam2Panoramax | Panoramax2Vector |
| Dossier des objectifs, `cameras.json`, `warp.json` | modèles d'objectif | StreetCam2Panoramax | Panoramax2Vector, qui peut les importer |

Les fichiers des photos, leurs coordonnées et leurs métadonnées EXIF et XMP ne sont pas modifiés : les tags
ajoutent l'information à côté. Seuls le tangage et le roulis publiés d'une photo peuvent être corrigés (§ 4.1).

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
| `position:landmark` | toute photo qui porte `position:shift`, un tag par repère dont vient son décalage | `id`, `photo` (nom du fichier d'origine), `heure`, `calcule` [lon, lat], `vrai` [lon, lat], `ref`, `jeu`, et `pixel` [x, y], `picture` (facultatifs) |
| `position:skipped` | la photo d'un jalon accepté sans repère | `photo` (nom du fichier d'origine), `heure`, et `picture` (facultatif) |
| `position:accuracy` | chaque photo | `h_m` (précision horizontale en mètres, de 0,01 à 100), `origine` (`gps` ou `recalage`) ; facultatifs : `dop` (0 à 100), `fixe` (0, 2 ou 3), `residu_m` (écart restant après recalage, 0 à 30 m) |
| `camera:video` | chaque photo | `largeur`, `hauteur` (pixels de la vidéo, entiers de 16 à 16384), `ips` (images par seconde, de 1 à 1000) ; facultatifs : `champ` (réglage de la caméra), `stabilisation` (texte : `non` si l'image n'est pas stabilisée, vide si on ne sait pas, toute autre valeur dit qu'elle l'est), `lecture_ms` (temps de lecture du capteur, 0 à 200 ms) |
| `capture:frame` | chaque photo | `video` (nom du fichier), `t` (secondes depuis le début de la vidéo, de 0 à 86400) |
| `camera:heading` | chaque photo dont le cap a été établi autrement que par la direction du déplacement | `source` (texte obligatoire : ce qui l'a établi, par exemple `cori` ou `repere`) |
| `camera:motion` | chaque photo dont la vidéo a les flux gyroscope et temps de pose, pour une caméra dont les axes sont vérifiés (HERO11 Black) et un modèle d'objectif connu | `rotation_dps` (vitesse de rotation moyenne pendant la pose, de 0 à 2000 °/s), `flou_px` (déplacement dû à cette rotation, de 0 à 1000 pixels de la photo publiée) |

```json
camera:attitude    {"v":1,"tangage":6.2,"roulis":-0.8,"source":"gopro","incertitude":0.5}
camera:height      {"v":1,"m":1.20,"methode":"bande_pietonne","statut":"etalonnee","mesures":3,"ecart":0.03}
position:shift     {"v":1,"e":1.42,"n":-0.85,"ref":"PCRS","origine":"interpole","jeu":"a1f3"}
position:landmark  {"v":1,"id":"r1","photo":"img_000001.jpg","heure":"2026-12-07T09:15:02Z","calcule":[2.4272800,48.8478000],"vrai":[2.4272993,48.8477924],"ref":"PCRS","jeu":"a1f3","pixel":[0.5123,0.7312]}
position:skipped   {"v":1,"photo":"img_000115.jpg","heure":"2026-12-07T09:18:40Z"}
position:accuracy  {"v":1,"dop":1.1,"fixe":3,"h_m":3.3,"origine":"gps"}
camera:video       {"v":1,"largeur":1920,"hauteur":1080,"ips":30,"champ":"Large","stabilisation":"non"}
capture:frame      {"v":1,"video":"GX011654.MP4","t":12.4}
camera:motion      {"v":1,"rotation_dps":24.0,"flou_px":15.6}
camera:heading     {"v":1,"source":"cori"}
```

`position:shift` donne le décalage de chaque photo sans recalculer toute la séquence ;
`position:landmark` dit d'où il vient.

**La photo pointée.** StreetCam2Panoramax choisit l'identifiant Panoramax de chaque photo à l'envoi
(`picture_id`) et l'écrit dans `picture` (UUID). Il l'emporte sur le nom et l'heure : le repère se rattache à la
photo de la campagne qui a cet identifiant ; si aucune ne l'a (envoi refait, identifiant illisible ou absent), à
celle prise à l'heure `heure`, à moins d'une seconde. `heure` n'est donnée qu'à la seconde : les calculs
prennent l'heure de la photo retrouvée. `photo` reste le nom lisible. Dans `position:skipped`,
`picture` désigne de même la photo du jalon, quand elle est envoyée ; sinon la photo porteuse dit l'endroit.

`pixel` dit où la marque est vue dans cette photo, en fractions de sa largeur et de sa hauteur depuis le coin
haut gauche : la visée se redessine sur la photo.

`position:skipped` dit qu'à cet endroit rien n'était reconnaissable : le jalon n'est plus réclamé. Il ne donne
aucun décalage. Il est porté par la photo du jalon ou, si elle n'est pas envoyée, par la photo envoyée la plus
proche dans la même portion.

`flou_px` est une estimation : seule la rotation est comptée, pas l'avancée du véhicule.

**Stabilisation d'une HERO11 Black.** `non` quand la stabilisation électronique est coupée (`EISE=N`), sinon la
valeur de `HSGT`, sinon `oui` (`HSGT=OFF` avec `EISE=Y` : l'image est corrigée, le tag dit `oui`).

### Précision après un recalage

Qui écrit le recalage d'une campagne met à jour `position:accuracy` des photos qu'il décale :

| Arrêts de repère (`shift_math.stops`) | `position:accuracy` |
|---|---|
| 3 ou plus | `origine` `recalage` ; `residu_m` : la médiane des écarts de `shift_math.check` ; `h_m` : la plus grande de `residu_m` et 0,5 ; les deux au centimètre |
| 3 ou plus, médiane au-delà de 30 m | un tel écart ne dit rien d'une position : la précision du GPS est gardée (`origine` `gps`) |
| moins de 3, ou aucun écart mesurable | l'écart ne se mesure pas : la précision du GPS est gardée (`origine` `gps`) |

`shift_math.fixed_accuracy` fait ce calcul (cas de référence `recalage/precision.json`).

### Cap

Le cap d'une visée est celui de la photo publiée (`GPSImgDirection`). Quand StreetCam2Panoramax saura établir
un meilleur cap, confirmé sur des points connus, il l'écrira là, avant l'envoi, et le dira par `camera:heading`.
StreetCam2Panoramax ne le publie pas encore : Panoramax2Vector le lit déjà. Le tag ne porte pas le cap lui-même. Panoramax2Vector n'ajoute alors aucune correction de cap à ces photos, même
si une correction avait été réglée pour le même jour et la même caméra.

### Annotations de mesure

Une annotation qui porte `photogrammetry:role` encadre une mesure : ce n'est jamais un objet de la rue. Elle aide
à contrôler dans la visionneuse ; les valeurs, elles, viennent des tags.

| Annotation | Forme, en pixels de la photo | Tags |
|---|---|---|
| Repère de recalage | carré centré sur le pixel pointé, de côté 1 % de la largeur et 8 px au moins, tenu dans l'image | `photogrammetry:role=landmark`, `photogrammetry:landmark=r1` (l'`id` de `position:landmark`) |
| Mesure de hauteur | cadre autour de la bande ou de l'objet mesuré | `photogrammetry:role=height_reference` |

La forme s'envoie au choix comme cadre `[x1,y1,x2,y2]` ou comme contour fermé : l'API accepte les deux.
L'instance la rend toujours en contour fermé (GeoJSON `Polygon`) : la lecture attend cette forme.

Elle est posée à l'envoi, sur la photo pointée ou mesurée. Un rôle inconnu écarte aussi l'annotation des objets.

### Angles

Tangage positif quand la caméra regarde vers le haut, roulis positif quand son côté droit descend, comme
dans la visionneuse Panoramax. `pers:pitch` et `pers:roll` portent les mêmes valeurs que
`camera:attitude`. Des angles publiés entre 0 et 360 degrés sont ramenés autour de zéro (348,5 vaut
−11,5).

### Quand un tag ne peut pas être lu

| Cas | Effet |
|---|---|
| Illisible, trop long, version inconnue, champ manquant, valeur hors bornes | ignoré, avec le motif |
| Clé à valeur unique portée deux fois avec des valeurs différentes | ignorée (`position:landmark` et `position:skipped` admettent plusieurs valeurs) |
| Champ obligatoire absent ou d'un autre type ; texte obligatoire vide | tag ignoré, `missing` |
| Champ obligatoire hors bornes, nombre non entier là où un entier est attendu, `origine` inconnue | tag ignoré, `out_of_range` |
| Champ facultatif illisible ou hors bornes, `picture` qui n'est pas un UUID | le champ seul est tenu pour absent |
| Hauteur dont le `statut` n'est ni `etalonnee` ni `saisie` | appliquée et signalée à vérifier |

Mesurer une hauteur et recaler : [guide de StreetCam2Panoramax](https://ignf-xavier.github.io/StreetCam2Panoramax/guide/calage/).
L'usage qu'en fait la saisie : [inclinaison](https://ignf-xavier.github.io/Panoramax2Vector/methodes.html#inclinaison),
[étalonnage de la hauteur](https://ignf-xavier.github.io/Panoramax2Vector/methodes.html#etalonnage),
[recalage](https://ignf-xavier.github.io/Panoramax2Vector/methodes.html#recalage).

## 4. Qui l'emporte

StreetCam2Panoramax écrit les tags à l'envoi : les calibrations se font avant de publier. Une valeur
publiée se corrige dans Panoramax2Vector, qui peut ensuite publier la correction (§ 4.1).

| Valeur | Ordre de priorité, le premier trouvé l'emporte, jamais de cumul |
|---|---|
| Réglage en général | réglage de l'opérateur, tag, métadonnée de la photo, valeur par défaut |
| Inclinaison | mesure de l'opérateur, `camera:attitude`, `pers:`, champs EXIF et XMP |
| Hauteur de caméra | étalonnée ou saisie, puis vérifiée dans le GeoPackage, tag, métadonnée, valeur d'un autre jour, 2,00 m |
| Recalage | les repères posés dans Panoramax2Vector remplacent les tags pour toute la campagne ; une position RTK fixée n'est pas décalée |
| Précision d'une position | `position:accuracy`, sinon `quality:horizontal_accuracy`, sinon la valeur réglée. Une précision d'`origine` `recalage` ne vaut plus quand des repères posés dans Panoramax2Vector remplacent les tags |

Champs EXIF et XMP lus pour l'inclinaison, chaque angle séparément : `Xmp.Camera.Pitch` et `Roll`, puis
`Xmp.GPano.PosePitchDegrees` et `PoseRollDegrees`.

### 4.1 Publier des corrections

| Règle | Détail |
|---|---|
| Sur quelles photos | les seules photos du compte connecté |
| Quand | à la demande, jamais automatiquement. Avant l'envoi sont montrés ce qui sera ajouté, remplacé et supprimé, et le nombre de photos concernées |
| Quoi | `camera:height` ; `camera:distortion` ou `camera:warp` (publier l'un supprime l'autre) ; pour une inclinaison mesurée (`incertitude` 0,5° sur les verticales, 1° saisie), `camera:attitude` et le tangage et le roulis de la photo (`pitch`, `roll`) ; `position:shift`, `position:landmark`, `position:skipped`, et avec eux `position:accuracy` |
| Jamais | la latitude, la longitude, le cap, l'heure, les fichiers des photos |
| Remplacer | suppression puis ajout (`PATCH`, `semantics`, actions `delete` et `add`) dans la même requête. L'instance supprime d'abord et refuse d'ajouter une valeur déjà là : seul l'écart est envoyé |
| Déjà dit | une valeur qui dit la même chose est laissée telle qu'écrite : décalage et précision à 2 cm près, angles à 0,05°, hauteur à 5 mm avec le même statut, même optique sous un autre nom |
| Portée | une clé publiée est remplacée quel que soit son préfixe d'origine (`origine\|clé`) ; les autres clés ne sont pas touchées |
| Recalage | les repères publiés remplacent tous ceux de la photo ; une photo que plus aucun repère n'atteint perd `position:shift` |
| Précision | publier un recalage met aussi à jour `position:accuracy` (§ 3). Quand l'écart ne se mesure pas, une précision d'`origine` `recalage` est supprimée : celle de l'instance (`quality:horizontal_accuracy`) reprend |
| Après l'envoi | les photos sont relues. Celles où la correction manque sont nommées ; relancer n'envoie que ce qui manque |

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
| Jalon accepté sans repère | le jalon de la même portion le plus proche, le long du parcours, d'une photo qui porte `position:skipped` ; un jalon qui a son repère, ou que les repères voisins couvrent, reste calé |
| Repère à vérifier | écart de plus de 3 m avec ce que disent les autres, ou de plus de deux fois l'écart habituel quand il dépasse 1 m |

## 6. Ce que Panoramax2Vector garde avec les objets

Ces données restent dans le GeoPackage de l'utilisateur. Elles sont décrites ici pour qu'un autre outil
puisse les relire.

### Tags gardés avec la campagne

Tout compte connecté peut supprimer un tag sur l'instance. Panoramax2Vector garde donc, avec chaque campagne, la
valeur des tags de ce contrat lus sur ses photos (champ `tags_photos`, `{<id de photo>: [[clé, valeur], …]}`).
Quand une photo ne porte plus aucune valeur d'une clé, celle qui est gardée sert à sa place (cas de référence
`gardes/cas.json`) :

| Situation | Effet |
|---|---|
| La photo porte la clé | la valeur publiée sert, et remplace la valeur gardée |
| La photo porte `camera:distortion` ou `camera:warp` | ni l'une ni l'autre n'est reprise, et celle qui était gardée est oubliée : les deux disent l'objectif, et `camera:warp` l'emporterait à tort |
| Des valeurs gardées servent | c'est dit sous la photo, avec le nombre de photos concernées et les clés |
| « Suivre l'instance » | les valeurs gardées de la campagne sont oubliées : une suppression faite ailleurs (autre extension, site, autre GeoPackage) est alors suivie |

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

Le dossier `contrat/` contient des exemples de tags, d'annotations de mesure, de rattachement d'un repère à sa
photo, de corrections à publier, de modèles d'objectif, de hauteurs, de recalages, de
parcours (portions, jalons, couverture, repères à vérifier), de points visés au sol et de croisements, avec
le résultat attendu, ainsi que les libellés et les couleurs des écrans communs. Les deux extensions les
exécutent dans leurs tests : voir `contrat/README.md`.

## 8. Traitements communs

Les deux extensions calculent de la même façon, avec le même code quand c'est un calcul pur
(`ground_math.py`, `height_calibration.py`, `route.py`, `shift_math.py`).

### 8.1 Point du sol visé dans une photo

| Étape | Règle |
|---|---|
| Direction | pixel, puis objectif, puis tangage et roulis, puis cap de la photo et sa correction |
| Visée refusée | moins de 2° sous l'horizon |
| Hauteur de caméra | pour un repère, elle doit être connue : aucune valeur par défaut |
| Terrain | raster choisi par l'opérateur, sinon [altimétrie de la Géoplateforme](https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json) : `ign_lidar_hd_mnt_mono_wld`, puis `ign_rge_alti_wld` ; une valeur de −1000 ou moins veut dire « pas de donnée » |
| Distance | premier croisement du rayon avec le profil du terrain, pris tous les 0,5 m jusqu'à 40 m et interpolé entre deux pas |
| Sans altitude, ou sol non atteint | pas de sol plat à la place : viser la même marque depuis une autre photo |
| Position | prise de vue, déplacée de cette distance dans l'azimut visé, sur WGS 84 |

### 8.2 Croisement de deux photos

La même marque visée depuis une seconde photo se place au croisement des deux azimuts, sans terrain ni
hauteur. Refus : prises de vue à moins de 0,75 m l'une de l'autre, visées à moins de 12° l'une de l'autre, qui
s'écartent, ou qui se croisent à plus de 250 m. Quand le croisement est refusé, la dernière visée est prise
seule. Un repère obtenu par croisement est rattaché à la première photo : son nom, son heure, sa position et
son `pixel`.

### 8.3 Du point calculé au repère

Le décalage vaut `vrai − calcule`. Au-delà de 30 m, les deux points ne désignent sans doute pas la même chose :
le repère est refusé.

### 8.4 Hauteur de caméra

Trois façons de l'obtenir : une bande de passage piéton (deux points d'un bord, un point de l'autre), le pied et
le sommet d'un objet de hauteur connue, ou une saisie au mètre, qui remplace les mesures sur photo. La hauteur
retenue est la médiane des mesures. Pour un objet, quand le terrain est connu (§ 8.1), le dénivelé entre son
pied et celui de la caméra est pris en compte.

## 9. Écrans communs

La disposition reste libre dans chaque extension. Les libellés, les couleurs, ce qui se voit sur la photo et sur
la carte, et les gestes sont les mêmes (`contrat/ecrans/ecrans.json`).

### 9.1 Objectif

Deux lignes : **Objectif** (reconnu ou absent, avec le modèle ou le motif du refus) et **Tangage et roulis** (lus
ou absents, avec leur source).

### 9.2 Hauteur

Les trois façons sont proposées côte à côte : Bande piétonne (bande de 0,50 m), Objet connu (1,00 m proposé),
Saisie au mètre. Les mesures sont listées et se retirent une à une. La hauteur retenue est écrite en grand, avec
le nombre de mesures et leurs extrêmes. Un tangage inconnu est signalé.

### 9.3 Recalage

| Où | Ce qui se voit |
|---|---|
| Tableau et barre du parcours | les jalons numérotés, leur photo et leur état : « calé » (vert), « à faire » (orange), « accepté sans repère » (gris) ; « repère posé, décalage 3,1 m », « calé par les repères voisins », « conseillé après un virage », « à vérifier » ; la longueur recalée sur la longueur totale |
| Sur la photo | chaque repère enregistré : une mire violette avec son nom ; la visée en cours : une croix jaune « A » ; une loupe qui suit la souris |
| Sur la carte | le parcours coloré (vert encadré, orange prolongé, rouge non recalé), les jalons numérotés ; pour chaque repère, le point pointé (croix violette), celui où la photo le plaçait (point blanc) et l'écart en pointillés ; un anneau violet autour du choix ; pendant la visée, une croix jaune où la photo place le point |

| Geste | Effet |
|---|---|
| Clic sur une ligne, la barre, un repère ou un jalon de la carte | la photo et la carte y vont |
| Glisser la carte | la déplace, sans rien choisir |
| Visée d'un point | la carte se cadre à 12 m autour du point calculé, puis revient à son cadrage |
| Pointer près d'un sommet d'une référence vecteur (PCRS) | le point s'y accroche, à 12 pixels près |
| « Passer ce jalon », « Reprendre ce jalon » | accepte un jalon sans repère, ou revient dessus |
| « Retirer le repère » | le retire ; un repère faux se retire puis se repointe |
| « Prochain à faire : N » | va au jalon suivant sans repère |

Les repères publiés avec la campagne sont listés et dessinés comme les autres. Dans Panoramax2Vector, ils forment
la liste de départ : en ajouter ou en retirer un donne une nouvelle liste, qui remplace les tags (§ 4).
