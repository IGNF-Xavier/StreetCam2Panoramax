# L'assistant, onglet par onglet

L'icône **Panoramax GoPro** ouvre l'assistant. En haut : l'instance, l'état de la connexion et le bouton
**Documentation**. En bas : la progression et le **Journal** (replié), utile en cas d'erreur.

## Configuration

![Onglet Configuration](../images/configuration.png)

| Élément | Rôle |
|---|---|
| Se connecter | ouvre le navigateur et enregistre le jeton |
| Coller un jeton... | utilise un jeton créé sur le site de l'instance |
| Se déconnecter | supprime le jeton local (il reste valide côté serveur tant qu'il n'est pas révoqué) |
| Vérifier l'installation | contrôle Python, l'outil et le décodeur vidéo |
| Python à utiliser | à renseigner si la détection automatique échoue |

## Vidéo

![Onglet Vidéo](../images/video.png)

| Élément | Rôle | Défaut |
|---|---|---|
| Vidéo(s) | un ou plusieurs `.MP4` | |
| Trace GPX de secours | utilisée si le GPS de la caméra est mauvais | facultative |
| Une image tous les | distance entre deux images | 5 m |
| Décalage trace/vidéo | positif = plus tard (options avancées) | 0 ms |
| Écarter les images floues | tri après extraction (options avancées) | coché |
| Vérifier le GPS | trace et compte rendu, sans l'outil externe | |
| Extraire les images | lance l'outil en arrière-plan | |

## Images

![Onglet Images](../images/images.png)

- **Voir sur la carte** : charge `track.geojson` et `images.geojson` du dossier.
- **Écarter les images floues** : déplace les images floues dans `_flous` ; `sharpness.csv` donne le score de chacune.
  Rien n'est supprimé.
- **Images prises autrement** : voir le [tutoriel photos + GPX](../tutoriels/images-et-gpx.md).

## Envoi

![Onglet Envoi](../images/envoi.png)

Le résumé rappelle le nombre d'images, le dossier, l'instance et sa licence. La visibilité est réglée sur
**Moi seul** par défaut. Une confirmation est demandée avant l'envoi.

| Visibilité | Qui voit les images |
|---|---|
| Par défaut | le réglage du compte ou de l'instance |
| Moi seul | vous |
| Utilisateurs connectés | les personnes connectées à l'instance |
| Tout le monde | public |

## Mes envois

![Onglet Mes envois](../images/mes-envois.png)

Voir [Gérer ses envois](envois.md).
