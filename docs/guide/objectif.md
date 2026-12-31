# Le modèle de l'objectif

Une photo grand angle n'est pas l'image d'un sténopé : sans le modèle de l'objectif, une direction visée sur la
photo peut être fausse de plusieurs degrés. StreetCam2Panoramax joint ce modèle à chaque photo envoyée dont
l'objectif est connu, pour qui veut mesurer ou relever des objets sur les images.

## À l'envoi

![Onglet Envoi et sa ligne « Objectif »](../images/envoi.png)

L'étape **3. Envoi** indique l'objectif reconnu et sa provenance. La ligne « Objectif » propose :

- **Automatique** (par défaut) ;
- les objectifs en réserve : ceux que vous avez **importés**, la **GoPro HERO11 Black en 16:9 Large** (réglages de la
  caméra) et ceux tirés de **Lensfun**, en 4:3 et recadrés en 16:9. Un modèle ne s'applique qu'aux photos de mêmes
  proportions : ceux qui ne conviennent pas à vos images sont grisés ;
- **Importer vidéo ou fichier…** : une vidéo (ou photo) d'origine d'une GoPro HERO10 ou suivante, filmée avec les mêmes
  réglages de champ et de format que vos photos, ou un fichier `cameras.json`. L'objectif importé est **conservé pour les
  fois suivantes** ;
- **Retirer** : enlève de la réserve l'objectif importé sélectionné.

Les modèles 16:9 ne sont **jamais appliqués d'office** : sans les réglages de la vidéo, le champ de prise de vue d'une
photo est inconnu. À vous de les choisir s'ils correspondent. Les « recadrés » sont approximatifs.

Si des photos restent sans objectif connu au moment d'envoyer, l'outil propose d'en importer un, ou de les envoyer sans
modèle.

## Images étirées : le tag `camera:warp`

SuperView et HyperView étirent l'image, différemment en largeur et en hauteur. Aucun modèle d'objectif standard ne le
décrit. Ces photos ne portent donc **pas** de `camera:distortion`, mais un tag `camera:warp` : un polynôme qui défait
l'étirement, suivi du modèle standard de l'image non étirée. Le format ne dépend pas de l'appareil.

Exemple pour une GoPro en SuperView (les valeurs de la caméra interne sont illustratives) :

```json
{
  "type": "polynomial",
  "width": 1920,
  "height": 1080,
  "x": [[1, 0, 1.2100393], [3, 0, -1.2758402], [5, 0, 1.7751845]],
  "y": [[0, 1, 0.9364505], [0, 3, 0.4465308], [0, 5, -0.7683315],
        [2, 1, -0.3574087], [2, 3, 1.1584653], [4, 1, 0.3529348]],
  "camera": {
    "projection_type": "fisheye_opencv", "width": 1440, "height": 1080,
    "focal_x": 0.6, "focal_y": 0.6, "c_x": 0.0, "c_y": 0.0, "k1": 0.03, "k2": 0.05, "k3": -0.05, "k4": 0.01
  },
  "make": "GoPro",
  "camera_model": "HERO11 Black",
  "field": "SuperView"
}
```

Chaque terme de `x` et `y` est `[i, j, c]`, pour `c·xⁱ·yʲ`. Pour un pixel `(u, v)` compté depuis le coin haut gauche :

```python
x = u / warp["width"] - 0.5
y = v / warp["height"] - 0.5
x2 = sum(c * x**i * y**j for i, j, c in warp["x"])
y2 = sum(c * x**i * y**j for i, j, c in warp["y"])
camera = warp["camera"]
u2 = (x2 + 0.5) * camera["width"]     # pixel de l'image non étirée
v2 = (y2 + 0.5) * camera["height"]    # à corriger ensuite avec le modèle de `camera`
```

Pour une GoPro, l'extraction lit ces polynômes dans la vidéo et les note dans `warp.json`, à côté des images. Pour un
autre appareil, écrivez un fichier JSON de cette forme (`width`, `height`, `x`, `y`, `camera`) et importez-le à
l'étape **3. Envoi**.

Les versions 0.8.0 à 1.0.0 joignaient un `camera:distortion` faux en SuperView et HyperView : les photos déjà envoyées
le gardent. Un dossier extrait avec ces versions part sans modèle ; extrayez-le à nouveau, ou importez la vidéo.

## Un seul format : les caméras d'OpenSfM

Tous les modèles (ceux de l'outil, les vôtres et ce qui est envoyé) sont au format JSON `cameras.json`
d'[OpenSfM](https://opensfm.org/docs/geometry.html), aussi lu par
[OpenDroneMap](https://docs.opendronemap.org/). C'est un format répandu, pas une norme officielle.

## D'où vient le modèle

Dans cet ordre :

| Source | Photos concernées |
|---|---|
| objectif choisi à l'envoi | les photos aux mêmes proportions (et du même appareil si le fichier contient plusieurs caméras) |
| réglages écrits par la GoPro (HERO10 et suivantes) dans sa vidéo | images extraites de cette vidéo |
| les mêmes réglages enregistrés dans une photo GoPro | cette photo |
| objectif importé | photos du même appareil et aux mêmes proportions |
| base [Lensfun](https://lensfun.github.io), livrée dans `lensfun_cameras.json` | photos GoPro HD2, HERO4, HERO5, HERO10 et GitUp Git2, en 4:3 |

À l'extraction, la caméra est notée dans le fichier `cameras.json` du dossier d'images, avec la liste des images
(champ `images`) : gardez-le avec elles. Il faut partir de la vidéo d'origine de la caméra, un logiciel de montage ne
conserve pas ces réglages. Une photo dont l'objectif est inconnu part sans modèle. Un dossier extrait avec une
version antérieure à 0.9.0 n'a pas ce fichier :
importez la vidéo à l'envoi, ou extrayez à nouveau. L'étape « positionner avec un GPX » reporte le fichier avec les copies.

Les objectifs importés sont gardés dans le dossier `streetcam2panoramax/objectifs` de votre profil utilisateur
(`%APPDATA%` sous Windows, `~/.config` sinon).

## Importer un modèle

Si vous avez étalonné votre appareil (OpenDroneMap, OpenSfM, ou un autre outil dont vous reportez les valeurs) :

- dans le panneau, à l'étape **3. Envoi**, bouton « Importer… » ;
- dans le traitement `upload`, paramètre « Modèle d'objectif » ;
- en ligne de commande, `upload ... --lens cameras.json`.

```json
{
  "gopro hero11 black 5312 4648 brown": {
    "projection_type": "brown",
    "width": 5312,
    "height": 4648,
    "focal_x": 0.52,
    "focal_y": 0.52,
    "c_x": 0.0,
    "c_y": 0.0,
    "k1": -0.24,
    "k2": 0.07,
    "p1": 0.0,
    "p2": 0.0,
    "k3": -0.01
  }
}
```

(Les valeurs de cet exemple sont illustratives.)

| `projection_type` | Obligatoire | Facultatif |
|---|---|---|
| `perspective` | `focal` | `k1`, `k2` |
| `fisheye` | `focal` | `k1`, `k2` |
| `brown` | `focal_x`, `focal_y` | `c_x`, `c_y`, `k1`, `k2`, `p1`, `p2`, `k3` |
| `fisheye_opencv` | `focal_x`, `focal_y` | `c_x`, `c_y`, `k1`, `k2`, `k3`, `k4` |

`width` et `height` sont toujours requis. Les focales et le centre optique (`c_x`, `c_y`, compté depuis le milieu de
l'image) sont exprimés en fraction du plus grand côté de l'image.

Un modèle n'est joint aux photos que s'il est utilisable par ceux qui le liront, sinon la raison est affichée :

- focales comprises entre 0,05 et 20 (une focale en pixels est refusée) ;
- un pixel lu comme une direction doit revenir au même endroit, à 0,5 % près, à mi-distance et dans les coins ;
- pour un étirement : un polynôme de 40 termes au plus par axe, de puissances 0 à 9, qui se relit de la même façon ;
- 2048 caractères au plus, la limite d'un tag sur le serveur.

## Ce qui est envoyé

Un tag `camera:distortion` sur chaque photo : la caméra au format ci-dessus, à la taille de la photo. Exemple pour
une HERO11 Black, champ Large :

```json
{
  "projection_type": "fisheye_opencv",
  "width": 1920,
  "height": 1080,
  "focal_x": 0.49850033,
  "focal_y": 0.49850033,
  "c_x": 0.0,
  "c_y": 0.0,
  "k1": 0.03537151,
  "k2": 0.05612266,
  "k3": -0.05085111,
  "k4": 0.01599675,
  "make": "GoPro",
  "camera_model": "HERO11 Black",
  "source": "Réglages écrits par la caméra dans sa vidéo",
  "name": "GoPro HERO11 Black, vidéo 1920x1080, champ Large"
}
```

Le serveur conserve ce texte et le restitue avec la photo (`properties.semantics`), il ne corrige pas l'image. Il
devient public en même temps que la photo. Si vous saisissez vous-même un tag `camera:distortion`, c'est le vôtre qui
est envoyé. Les autres tags sont décrits dans [Ce qui est inscrit dans les tags](tags.md).

## Inclinaison de la caméra

Une caméra fixée sur un vélo n'est jamais tout à fait horizontale. À l'extraction d'une vidéo de HERO11 Black, le
tangage et le roulis de chaque photo sont lus dans les capteurs de la caméra et notés dans le fichier `attitude.json`
du dossier d'images. À l'envoi, ils sont joints à chaque photo : le serveur les inscrit dans sa copie
(`Xmp.GPano.PosePitchDegrees` et `PoseRollDegrees`) et les publie sous `pers:pitch` et `pers:roll`. Vos fichiers ne
sont pas modifiés.

Le tangage est positif quand la caméra vise vers le haut, le roulis quand son côté droit descend.

Le même couple est inscrit dans le tag `camera:attitude` de la photo, avec sa provenance (`gopro`) et une incertitude
en degrés :

```json
{"v":1,"tangage":4.1,"roulis":-0.8,"source":"gopro","incertitude":2.0}
```

Une photo d'une autre caméra qui porte déjà son tangage et son roulis dans ses champs XMP (`Camera:Pitch` et
`Camera:Roll`, ou `GPano:PosePitchDegrees` et `PoseRollDegrees`) reçoit le même tag, avec la provenance `exif` et sans
incertitude. Une inclinaison de plus de 45° est ignorée.

Aucune valeur n'est notée pour une photo prise de nuit, avec la caméra retournée, ou dont le tangage s'écarte de plus
de 8° de celui du reste de la vidéo. Pour envoyer des photos sans inclinaison, supprimez `attitude.json`.

## Hauteur de la caméra

La distance d'un objet au sol se calcule d'après la hauteur de la caméra. Mesurez-la au mètre, de l'objectif au sol,
caméra en place, et saisissez-la dans l'onglet Envoi (« Hauteur caméra », entre 0,5 et 5 m). Elle vaut pour toutes les
photos du dossier : si la caméra change de montage, mettez les photos dans un autre dossier. Elle est gardée dans
`calibration.json`, à côté des images, et jointe à chaque photo à l'envoi.

## Restitution photogrammétrique avec d'autres outils

Avec le modèle de l'objectif, chaque pixel donne une direction. En visant un même objet depuis deux photos dont la
position et le cap sont connus, on obtient sa position par intersection : c'est le principe de la restitution
photogrammétrique. [Panoramax2Vector](https://github.com/IGNF-Xavier/Panoramax2Vector#readme) permet de saisir des objets
depuis les photos Panoramax, et le tag est lisible par tout autre outil capable d'interroger l'API.

Le modèle `fisheye_opencv` est celui d'[OpenCV](https://docs.opencv.org/4.x/db/d58/group__calib3d__fisheye.html),
repris par COLMAP (`OPENCV_FISHEYE`). Pour passer aux pixels, multipliez par le plus grand côté de l'image :

```python
size = max(camera["width"], camera["height"])
fx, fy = camera["focal_x"] * size, camera["focal_y"] * size
cx = camera["width"] / 2 + camera["c_x"] * size
cy = camera["height"] / 2 + camera["c_y"] * size
k = [camera[n] for n in ("k1", "k2", "k3", "k4")]
```

La précision sur le terrain dépend :

- du modèle lui-même, fourni par le constructeur et non issu d'un étalonnage de votre appareil (le centre optique est
  supposé au milieu de l'image) ;
- de la position des photos, issue du GPS de la caméra ou d'une trace, précise à quelques mètres ;
- du cap, déduit du déplacement, et de l'[inclinaison de la caméra](#inclinaison-de-la-caméra), mesurée à quelques degrés près.

Pour des mesures métriques, il faut un étalonnage et un positionnement adaptés.

## Lensfun

Les modèles de secours sont tirés de la base [Lensfun](https://github.com/lensfun/lensfun)
(`data/db/actioncams.xml`), diffusée sous licence
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/deed.fr). Ils sont convertis au modèle
`fisheye_opencv` ; le fichier `lensfun_cameras.json` est diffusé sous la même licence et chaque modèle cite Lensfun
dans son champ `source`. Ce sont des modèles approximatifs, surtout dans les coins.
