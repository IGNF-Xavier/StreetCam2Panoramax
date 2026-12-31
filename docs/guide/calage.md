# Caler les photos : hauteur et recalage

Cette étape est facultative. Elle sert à mesurer des objets sur vos photos avec
[Panoramax2Vector](https://github.com/IGNF-Xavier/Panoramax2Vector) avec une meilleure précision. Les photos et leurs
coordonnées ne sont pas modifiées : les valeurs sont gardées dans `calibration.json`, à côté des images, et jointes à
l'envoi dans les [tags](tags.md).

L'onglet « 2. Photos » montre où en est le calage : la hauteur de la caméra et la longueur de parcours recalée. Son
bouton bleu (**Caler les photos**, puis **Continuer le recalage** ou **Revoir le calage**) ouvre le volet. Il se place
sous la carte : la photo à gauche, quatre onglets à droite. Sous la photo, saisissez un numéro pour aller à une photo.
La case **Suivre la photo choisie sur la carte** garde le volet sur la photo que vous regardez ailleurs.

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

La barre **Parcours recalé** et le tableau en dessous reprennent les jalons de la carte, avec les mêmes numéros. En
vert, le jalon est calé : un repère y est posé, ou les repères voisins le couvrent (rond blanc). En orange, il reste à
faire. En gris, il est accepté sans repère.

Pour revoir un repère, cliquez sa ligne dans le tableau, ou cliquez-le sur la carte : la photo où il a été pris
s'affiche avec la visée en violet. La carte montre le point pointé (croix), l'endroit où la photo le plaçait (petit
rond) et l'écart entre les deux. Un anneau violet entoure le choix. Glisser la carte la déplace toujours.

1. Cliquez un jalon, ou **Prochain à faire** : la photo et la carte s'y placent.
2. Cliquez dans la photo un élément au sol bien net (angle de marquage, tampon, pied de poteau).
3. La carte se cadre autour d'une croix jaune, là où la photo le place : cliquez sa vraie position. Près d'un sommet
   d'une couche vecteur de référence (PCRS) choisie dans la liste, le point s'y accroche.

La croix jaune tient compte du terrain : l'altimétrie de l'IGN est interrogée le long de la visée (LiDAR HD, sinon
RGE ALTI). Un autre raster d'altitudes peut être donné à l'algorithme *Situer un point du sol visé dans une photo*. La
visée doit être à au moins 2° sous l'horizon et toucher le sol à moins de 40 m.

Quand elle est refusée ou que l'altitude manque, visez **la même marque depuis une autre photo** : les deux visées sont
croisées, sans terrain ni hauteur. Elles doivent partir de points éloignés d'au moins 0,75 m et faire entre elles un
angle d'au moins 12°. Le repère est rattaché à la première photo.

Si rien n'est reconnaissable à un jalon, **Passer ce jalon** l'accepte sans repère ; **Reprendre ce jalon** annule.
Ses photos gardent le décalage des repères voisins quand ils sont assez proches, sinon elles restent non recalées.
**Retirer le repère** supprime celui du jalon choisi.

Posez un repère tous les 150 à 200 m. Chaque photo reçoit le décalage interpolé entre les repères qui l'entourent. Un
repère vaut au plus 200 m et 10 minutes autour de lui ; au-delà, la photo reste non recalée. Un écart de plus de 30 m
est refusé. Un repère qui contredit ses voisins est signalé **à vérifier** : retirez-le et repointez-le s'il est faux.

Avec des repères à trois endroits ou plus, l'écart entre eux se mesure : il devient la précision annoncée avec les
photos recalées (0,5 m au mieux). Sinon c'est celle du GPS qui part. Les onglets Recalage et Publier disent laquelle.

## 4 Publier

![Onglet Publier : ce qui partira avec les photos](../images/calage-publier.png)

La liste de ce qui partira avec les photos, et le parcours coloré sur la carte : vert entre deux repères, orange
prolongé d'un seul côté, rouge non recalé. Le bouton annonce les photos qui partiront, doublons écartés. Il lance l'envoi habituel, avec ses vérifications.
