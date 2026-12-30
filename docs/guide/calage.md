# Caler les photos : hauteur et recalage

Cette étape est facultative. Elle sert à mesurer des objets sur vos photos avec
[Panoramax2Vector](https://github.com/IGNF-Xavier/Panoramax2Vector) avec une meilleure précision. Les photos et leurs
coordonnées ne sont pas modifiées : les valeurs sont gardées dans `calibration.json`, à côté des images, et jointes à
l'envoi dans les [tags](tags.md).

Ouvrez le volet depuis l'onglet « 2. Photos », bouton **Caler les photos : hauteur et recalage**. Il se place sous la
carte : la photo à gauche, quatre onglets à droite.

## 1 Caméra

Ce qui a été lu sans rien faire : le nombre de photos géolocalisées, le modèle de l'[objectif](objectif.md), le
tangage et le roulis. **Choisir un autre objectif** mène à l'onglet Envoi.

## 2 Hauteur

![Onglet Hauteur : mesure sur une bande de passage piéton](../images/calage-hauteur.png)

La hauteur va du centre de l'objectif au sol, entre 0,5 et 5 m. Trois façons de l'obtenir :

| Façon | Ce que vous faites |
|---|---|
| Bande piétonne | cliquer deux points d'un même bord d'une bande, puis un point de l'autre bord ; indiquer sa largeur (0,50 m) |
| Objet connu | cliquer le pied puis le sommet d'un objet vertical ; indiquer sa hauteur |
| Saisie au mètre | taper la hauteur mesurée caméra en place |

Une loupe suit la souris pour viser. Une mesure suffit. D'autres sont facultatives et confortent le résultat : la hauteur retenue est leur médiane, bandes et objets confondus. Visez un élément
proche : près de l'horizon, la mesure est refusée. Sans tangage connu, mesurez toujours à la même distance.

La hauteur ne vaut que pour un montage : si la caméra a bougé, mettez les photos suivantes dans un autre dossier.

## 3 Recalage

![Onglet Recalage : jalons et repères](../images/calage-recalage.png)

Le GPS d'un téléphone ou d'une caméra se trompe de quelques mètres. Vous indiquez l'écart à partir d'une vue de dessus
de référence, affichée dans la carte de QGIS (bouton **Orthophoto IGN**, ou toute couche déjà chargée). La hauteur doit
être renseignée.

1. Choisissez un jalon : la photo et la carte s'y placent.
2. Cliquez dans la photo un élément au sol bien net (angle de marquage, tampon, pied de poteau).
3. Une croix jaune montre sur la carte où la photo le place : cliquez sa vraie position.

Posez un repère tous les 150 à 200 m. Chaque photo reçoit le décalage interpolé entre les repères qui l'entourent. Un
repère vaut au plus 200 m et 10 minutes autour de lui ; au-delà, la photo reste non recalée. Un écart de plus de 30 m
est refusé.

## 4 Publier

![Onglet Publier : ce qui partira avec les photos](../images/calage-publier.png)

La liste de ce qui partira avec les photos, et le parcours coloré sur la carte : vert entre deux repères, orange
prolongé d'un seul côté, rouge non recalé. **Publier** lance l'envoi habituel, avec ses vérifications.
