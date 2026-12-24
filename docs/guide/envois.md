# Gérer ses envois

Onglet **4. Suivi**. La liste réunit les lots connus du serveur et le journal local de l'extension (qui retient
le dossier d'origine).

![Onglet Suivi](../images/mes-envois.png)

Sélectionnez une ligne, puis :

| Bouton | Effet |
|---|---|
| Voir les photos et publier | charge les images telles qu'elles sont sur le serveur (1000 premières) et ouvre la fenêtre « Photos », d'où l'on publie |
| Relire les objets... | confirmer, corriger ou supprimer les objets détectés ou saisis ([détail](assistant.md#relire-les-objets)) |
| Visibilité du lot... | moi seul, connectés ou tout le monde ; rendre public demande une confirmation |
| Actualiser | relit toute la liste (inutile pour suivre un envoi : la liste se met à jour seule) |
| Supprimer le lot... | à l'écart des autres boutons : supprime le lot, ses images et ses séquences sur le serveur |

!!! danger "Suppression définitive"
    La suppression sur le serveur est irréversible. Vos fichiers locaux ne sont pas touchés.

## Vérifier avant de rendre public

1. Envoyez le lot en visibilité « moi seul ».
2. Sélectionnez-le, puis **Voir les photos et publier**, et faites défiler les photos : ce sont les images du serveur,
   telles que le public les verrait. Contrôlez en particulier le floutage.
3. Onglet **Tri et publication** de la fenêtre, **Rendre public...**, puis confirmez (ou **Visibilité du lot...** dans « Suivi »).

### Une photo, une sélection ou tout le lot

Dans l'onglet **Tri et publication**, choisissez la portée puis **Rendre public...** ou **Retirer du public...** :

| Portée | Effet de « Rendre public » |
|---|---|
| Cette photo | publie la photo affichée |
| Les photos sélectionnées | publie les points sélectionnés (case « Sélectionner cette photo », ou outils de sélection de QGIS) |
| Tout le lot | publie toutes les photos, y compris celles qui étaient masquées |

Quand le lot n'est pas encore public, publier une partie de ses photos **masque d'abord les autres** (visibles de
vous seul), puis publie le lot. Si ce masquage échoue, rien n'est publié.

## Images refusées

Les motifs de refus s'affichent sous la liste. Sélectionnez une ligne pour avoir le détail de chaque image, par exemple une image déjà envoyée dans un envoi précédent.

## Après l'envoi

Le serveur traite les images (dont le floutage des visages et des plaques) avant qu'elles soient consultables.
Actualisez la liste pour suivre l'état.

## Reprendre un envoi interrompu

Relancez l'envoi sur le **même dossier** : le lot en cours est repris.
