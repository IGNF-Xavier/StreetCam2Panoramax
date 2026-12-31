# Ce qui est inscrit dans les tags

Les [tags Panoramax](https://docs.panoramax.fr/tags/) sont des couples `clé=valeur`. Voici tous ceux que
StreetCam2Panoramax peut écrire. Ils sont visibles de ceux qui peuvent voir les images.

| Tag | Valeurs | Porté par | Quand |
|---|---|---|---|
| `transport` | `walk`, `bike`, `car` | la séquence | si vous choisissez un mode de déplacement |
| `weather` | `sun`, `clouds`, `fog`, `rain`, `snow` | la séquence, ou chaque photo si le temps change | avec « Ajouter la météo » |
| `source[weather=…]` | `Open-Meteo.com` | comme `weather` | avec `weather` ; indique son origine |
| `temperature` | degrés Celsius, nombre entier (`7`) | la séquence ou chaque photo | avec « Ajouter la météo » |
| `precipitation` | millimètres dans l'heure (`0`, `1.2`) | la séquence ou chaque photo | avec « Ajouter la météo » |
| `camera:distortion` | [modèle de l'objectif](objectif.md), JSON au format des caméras d'OpenSfM | chaque photo | dès que l'objectif est connu |
| `camera:warp` | [étirement et modèle de l'objectif](objectif.md#images-étirées--le-tag-camerawarp), JSON | chaque photo | à la place de `camera:distortion`, pour une image étirée (SuperView, HyperView) |
| `camera:attitude` | [inclinaison de la caméra](objectif.md#inclinaison-de-la-caméra), JSON | chaque photo | dès que l'inclinaison est connue |
| `camera:height` | hauteur de la caméra en mètres, JSON (`{"v":1,"m":1.2,"methode":"ruban","statut":"saisie"}`) | chaque photo | si vous l'avez saisie ou [mesurée](calage.md) |
| `position:shift` | décalage à appliquer à la position, en mètres vers l'est et le nord, JSON | chaque photo recalée | après un [recalage](calage.md) |
| `position:landmark` | repère dont vient le décalage (position calculée, position vraie, référence), JSON | chaque photo recalée, un tag par repère | après un [recalage](calage.md) |
| `position:skipped` | jalon accepté sans repère, JSON | la photo du jalon, ou la plus proche envoyée | si vous avez « passé » un jalon |
| `position:accuracy` | précision de la position en mètres : celle du GPS, ou l'écart mesuré entre repères, JSON | chaque photo | photos tirées d'une vidéo, ou recalées |
| `camera:video` | réglages de la vidéo : définition, images par seconde, champ, stabilisation, JSON | chaque photo | photos tirées d'une vidéo |
| `capture:frame` | vidéo et instant dont la photo est tirée, JSON | chaque photo | photos tirées d'une vidéo |
| `camera:motion` | rotation de la caméra et flou estimé pendant la pose, JSON | chaque photo | vidéo d'une HERO11 Black, objectif reconnu |
| `osm\|clé` | valeur OpenStreetMap, par exemple `osm\|amenity=bench` | une photo ou un cadre dans la photo | pour les objets que vous saisissez |
| vos tags | toute saisie `clé=valeur` | la séquence, une photo ou un cadre | quand vous les saisissez |

`weather=snow`, `temperature`, `precipitation`, `camera:distortion`, `camera:warp`, `camera:attitude`, `camera:height`, `position:shift`, `position:landmark`, `position:skipped`, `position:accuracy`, `camera:video`, `capture:frame` et `camera:motion` ne figurent pas parmi les valeurs habituelles
de Panoramax : ils sont propres à cet outil.

## Ce que vous saisissez l'emporte

Un tag que vous saisissez remplace celui que l'outil aurait ajouté avec la même clé.

## Exemple

Une photo d'une sortie à vélo par temps nuageux, avec un banc saisi dans un cadre :

```
séquence   transport=bike
           weather=clouds
           source[weather=clouds]=Open-Meteo.com
           temperature=7
           precipitation=0
photo      camera:distortion={"projection_type":"fisheye_opencv", ... }
cadre      osm|amenity=bench
```

## Ce qui n'est pas un tag

La position, la date et l'heure, le cap, la marque et le modèle de l'appareil sont inscrits dans les métadonnées
EXIF des images, que le serveur lit lui-même.

## Retrouver les tags

Dans l'API, ceux de la séquence sont dans les `semantics` de la collection, ceux des photos dans
`properties.semantics` de chaque photo et ceux des cadres dans `properties.annotations`. Les tags de photos et de
cadres que vous saisissez sont aussi gardés dans `panoramax_tags.json`, à côté des images.

Formats, unités, priorités et cas d'erreur : [contrat d'échange avec Panoramax2Vector](../contrat.md).
