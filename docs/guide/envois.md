# Gérer ses envois

Onglet **4. Mes envois**. La liste réunit les lots connus du serveur et le journal local de l'extension (qui retient
le dossier d'origine).

![Liste des envois](../images/mes-envois.png)

Sélectionnez une ligne, puis :

| Bouton | Effet |
|---|---|
| Actualiser | relit toute la liste (inutile pour suivre un envoi : la liste se met à jour seule) |
| Voir la séquence dans QGIS | charge les images telles qu'elles sont sur le serveur (1000 premières) |
| Relire les objets... | confirmer, corriger ou supprimer les objets détectés ou saisis ([détail](assistant.md#relire-les-objets)) |
| Changer la visibilité... | moi seul, connectés ou tout le monde ; rendre public demande une confirmation |
| Supprimer le lot... | supprime le lot, ses images et ses séquences sur le serveur |

!!! danger "Suppression définitive"
    La suppression sur le serveur est irréversible. Vos fichiers locaux ne sont pas touchés.

## Vérifier avant de rendre public

1. Envoyez le lot en visibilité « moi seul ».
2. Sélectionnez-le, puis **Voir la séquence dans QGIS**, et faites défiler les photos : ce sont les images du serveur,
   telles que le public les verrait. Contrôlez en particulier le floutage.
3. Dans le panneau des photos, **Rendre public...**, puis confirmez (ou **Changer la visibilité...** dans « Mes envois »).

### Une photo, une sélection ou tout le lot

Sous la photo, choisissez la portée puis **Rendre public...** ou **Retirer du public...** :

| Portée | Effet de « Rendre public » |
|---|---|
| Cette photo | publie la photo affichée |
| Les photos sélectionnées | publie les points sélectionnés (case « Sélectionner cette photo », ou outils de sélection de QGIS) |
| Tout le lot | publie toutes les photos, y compris celles qui étaient masquées |

Quand le lot n'est pas encore public, publier une partie de ses photos **masque d'abord les autres** (visibles de
vous seul), puis publie le lot. Si ce masquage échoue, rien n'est publié.

## Images refusées

Quand l'état d'un lot indique des erreurs, sélectionnez sa ligne : le motif de chaque image refusée s'affiche sous la
liste, par exemple une image déjà envoyée dans un envoi précédent.

## Après l'envoi

Le serveur traite les images (dont le floutage des visages et des plaques) avant qu'elles soient consultables.
Actualisez la liste pour suivre l'état.

## Reprendre un envoi interrompu

Relancez l'envoi sur le **même dossier** : le lot en cours est repris.
