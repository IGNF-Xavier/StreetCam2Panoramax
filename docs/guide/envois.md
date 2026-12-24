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

## Après l'envoi

Le serveur traite les images (dont le floutage des visages et des plaques) avant qu'elles soient consultables.
Actualisez la liste pour suivre l'état.

## Reprendre un envoi interrompu

Relancez l'envoi sur le **même dossier** : le lot en cours est repris.
