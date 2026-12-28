# Le modèle de l'objectif

Une photo grand angle n'est pas l'image d'un sténopé : sans le modèle de l'objectif, une direction visée sur la
photo peut être fausse de plusieurs degrés. StreetCam2Panoramax joint ce modèle à chaque photo envoyée dont
l'objectif est connu, pour qui veut mesurer ou relever des objets sur les images.

Il n'y a rien à régler. La confirmation d'envoi indique l'objectif reconnu (ligne « Objectif »). Le traitement
`upload`, les modèles et la ligne de commande l'envoient de la même façon.

## D'où vient le modèle

| Source | Photos concernées |
|---|---|
| réglages écrits par la GoPro (HERO10 et suivantes) dans sa vidéo | images extraites de cette vidéo |
| base [Lensfun](https://lensfun.github.io), à défaut | photos GoPro HD2, HERO4, HERO5, HERO10 et GitUp Git2, en 4:3 |

À l'extraction, le modèle est noté dans le fichier `lens.json` du dossier d'images : gardez-le avec les images. Il
faut partir de la vidéo d'origine de la caméra, un logiciel de montage ne conserve pas ces réglages. Une photo dont
l'objectif est inconnu part sans modèle.

Un dossier extrait avec une version antérieure à 0.8.0 n'a pas ce fichier : extrayez à nouveau la vidéo.

## Ce qui est envoyé

Un tag `camera:distortion` sur chaque photo, au format `panoramax-lens` des modèles d'objectif de
[qgis_panoramax](https://github.com/IGNF-Xavier/qgis_panoramax#readme). Exemple pour une HERO11 Black, champ Large :

```json
{
  "format": "panoramax-lens",
  "version": 1,
  "name": "GoPro HERO11 Black, vidéo 1920x1080, champ Large",
  "match": {"camera_model": ["HERO11 Black"], "image_ratio": 1.7778},
  "model": "angle_polynomial",
  "coefficients": [0.0, 1.8151295, 0.1058947, -0.6546844, 0.3502334],
  "radius_scale": 0.6314453,
  "source": "Réglages écrits par la caméra dans sa vidéo"
}
```

Le serveur conserve ce texte et le restitue avec la photo, il ne corrige pas l'image. Il devient public en même
temps que la photo. Il ne contient ni position ni nom de fichier. Si vous saisissez vous-même un tag
`camera:distortion`, c'est le vôtre qui est envoyé.

Les autres tags sont décrits dans [Ce qui est inscrit dans les tags](tags.md).

## Lire le modèle

Le tag se trouve dans `properties.semantics` de chaque photo renvoyée par l'API.

Avec le modèle `angle_polynomial`, l'angle entre l'axe de la caméra et la direction vue par un pixel vaut, en
radians :

```
angle = c0 + c1·x + c2·x² + c3·x³ + ...      x = radius_scale · r / demi-diagonale
```

`r` est la distance du pixel au centre de l'image, dans la même unité que la demi-diagonale, et les `c` sont les
`coefficients`.

## Saisie photogrammétrique avec d'autres outils

Avec le modèle de l'objectif, chaque pixel donne une direction. En visant un même objet depuis deux photos dont la
position et le cap sont connus, on obtient sa position par intersection : c'est le principe de la saisie
photogrammétrique. [qgis_panoramax](https://github.com/IGNF-Xavier/qgis_panoramax#readme) permet de saisir des objets
depuis les photos Panoramax, et le tag est lisible par tout autre outil capable d'interroger l'API.

La plupart des logiciels de photogrammétrie et de vision (OpenCV, COLMAP...) n'attendent pas un polynôme d'angle mais
leur propre modèle. La conversion vers le modèle *fisheye* d'OpenCV (`OPENCV_FISHEYE` dans COLMAP) se fait par
ajustement. Pour l'exemple ci-dessus, avec des images de 1920x1080 :

```python
import math
import numpy as np

lens = {"coefficients": [0.0, 1.8151295, 0.1058947, -0.6546844, 0.3502334], "radius_scale": 0.6314453}
width, height = 1920, 1080

half_diagonal = math.hypot(width, height) / 2
r = np.linspace(1, half_diagonal, 500)                       # distance au centre, en pixels
x = lens["radius_scale"] * r / half_diagonal
angle = sum(c * x ** i for i, c in enumerate(lens["coefficients"]))
# modele fisheye d'OpenCV : r = f * angle * (1 + k1 angle^2 + ... + k4 angle^8)
terms = np.column_stack([angle ** p for p in (1, 3, 5, 7, 9)])
solution = np.linalg.lstsq(terms, r, rcond=None)[0]
f, k = solution[0], solution[1:] / solution[0]
print("fx = fy = %.2f, cx = %.1f, cy = %.1f" % (f, width / 2, height / 2))
print("k1..k4 =", ", ".join("%.6f" % v for v in k))
print("ecart maximal : %.3f pixel" % np.abs(terms @ solution - r).max())
```

Résultat :

```
fx = fy = 957.12, cx = 960.0, cy = 540.0
k1..k4 = 0.035305, 0.056374, -0.051197, 0.016152
ecart maximal : 0.149 pixel
```

L'écart indiqué est celui entre les deux écritures du modèle, pas la précision sur le terrain. Celle-ci dépend aussi :

- du modèle lui-même, fourni par le constructeur et non issu d'un étalonnage de votre appareil (le centre optique est
  supposé au milieu de l'image) ;
- de la position des photos, issue du GPS de la caméra ou d'une trace, précise à quelques mètres ;
- du cap, déduit du déplacement, et de l'inclinaison de la caméra, inconnue du modèle.

Pour des mesures métriques, il faut un étalonnage et un positionnement adaptés.

## Lensfun

Les coefficients de secours viennent de la base [Lensfun](https://github.com/lensfun/lensfun)
(`data/db/actioncams.xml`), diffusée sous licence
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/deed.fr). Ils sont convertis en polynôme d'angle, et
chaque modèle envoyé cite Lensfun dans son champ `source`. Ce sont des modèles approximatifs, surtout dans les coins.
