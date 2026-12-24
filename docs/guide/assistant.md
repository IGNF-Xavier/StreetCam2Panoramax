# L'assistant, onglet par onglet

L'icône **StreetCam2Panoramax** ouvre l'assistant. En haut : l'instance, l'état de la connexion et le bouton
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
| Caméra tournée | corrige le cap si la caméra ne regarde pas vers l'avant | vers l'avant |
| Décalage trace/vidéo | positif = plus tard (options avancées) | 0 ms |
| Écarter les images floues | tri après extraction (options avancées) | coché |
| Vérifier le GPS | trace et compte rendu, sans l'outil externe | |
| Extraire les images | lance l'outil en arrière-plan | |

## Images

![Onglet Images](../images/images.png)

- **Voir sur la carte** : charge `track.geojson` et `images.geojson` du dossier.
- **Écarter les images floues** : déplace les images floues dans `_flous` ; `sharpness.csv` donne le score de chacune.
  Rien n'est supprimé.
- **Décrire les objets des photos...** : voir [Décrire les objets](#decrire-les-objets).
- **Images prises autrement** : voir le [tutoriel photos + GPX](../tutoriels/images-et-gpx.md).

## Voir les photos

Après « Voir sur la carte », une extraction, un positionnement par GPX ou « Voir la séquence dans QGIS », le panneau
**Photos Panoramax** s'ouvre à droite de la carte. Le bouton **Voir les photos** le rouvre.

- **Cliquez sur un point** de la carte pour voir sa photo ; les flèches et le curseur font défiler la séquence.
  Si un autre outil de la carte est actif, revenez avec **Choisir sur la carte**.
- **Cadres des objets** : affiche sur une séquence envoyée les objets connus du serveur.
- **Plan IGN** et **Ortho IGN** changent le fond de carte.

Une séquence envoyée est affichée telle qu'elle est sur le serveur, visages et plaques floutés. La liste au-dessus du curseur permet de basculer sur **votre fichier original** quand il est encore sur l'ordinateur. Avant l'envoi, l'image vient du dossier local. Le panneau se détache et s'agrandit en faisant
glisser son titre.

Si le projet ne contient aucun fond de plan, l'extension en ajoute un de l'IGN. La liste **Fond de plan si le projet
n'en a pas** permet de choisir le Plan IGN, les photographies aériennes, ou aucun.

## Envoi

![Onglet Envoi](../images/envoi.png)

Le résumé rappelle le nombre d'images, le dossier, l'instance et sa licence. La visibilité est réglée sur
**Moi seul** par défaut. Une confirmation est demandée avant l'envoi.

**Mode de déplacement** (à pied, à vélo, en voiture) et **Tags de la séquence** s'appliquent à toutes les images.

| Visibilité | Qui voit les images |
|---|---|
| Par défaut | le réglage du compte ou de l'instance |
| Moi seul | vous |
| Utilisateurs connectés | les personnes connectées à l'instance |
| Tout le monde | public |

## Décrire les objets

**Images → Décrire les objets des photos...** (avant l'envoi)

1. Choisissez une famille et un objet (banc, lampadaire, passage piéton, arbre, commerce...), puis renseignez ses
   champs : matériau, type, état... Les tags correspondants s'affichent sous le formulaire.
2. Tracez un **cadre** autour de l'objet sur la photo, ou **Ajouter à toute la photo**.
3. Pour un tronçon, sélectionnez ses points sur la carte puis **Ajouter aux points sélectionnés**.

**Autres tags** accepte toute saisie `clé=valeur` ([syntaxe](https://docs.panoramax.fr/tags/)). La saisie est gardée dans
`panoramax_tags.json`, à côté des images, et part avec elles.

Les panneaux de signalisation ne sont pas proposés à cette étape : le serveur les détecte lui-même, les saisir avant
l'envoi créerait des doublons. Ils se relisent après l'envoi.

### Modifier les listes

Le bouton **Modifier les listes...** ouvre un tableau : une ligne par champ, avec la famille, l'objet, son tag
OpenStreetMap, la clé du champ et les choix proposés (`libellé=valeur`, séparés par ` ; `).

![Listes de saisie](../images/listes.png)

L'enregistrement vérifie la syntaxe OSM (`clé=valeur`, clés en minuscules) et signale la ligne en cause. **Aide OSM**
ouvre la page du wiki de la clé choisie ; une syntaxe correcte ne garantit pas que le tag soit celui en usage.
**Exporter** et **Importer** servent à partager les listes, **Listes d'origine** à revenir à celles de l'extension.

## Relire les objets

**Mes envois → Relire les objets...** (après l'envoi)

La fenêtre affiche les objets enregistrés sur le serveur, détections automatiques (`auto`) et saisies (`saisie`).

| Bouton | Effet |
|---|---|
| Confirmer | note l'objet comme relu (sur votre poste) |
| Corriger | remplace sa description par celle du formulaire, sur le même cadre |
| Supprimer... | retire le cadre du serveur ; une nouvelle détection pourrait le recréer |
| Photo suivante à relire | saute à la prochaine photo qui a des objets non relus |
| Relire le serveur | actualise la liste |

Pour un objet oublié, tracez son cadre : s'il recouvre un cadre de même nature, celui-ci est complété au lieu d'en créer
un second. La détection a lieu après l'envoi et peut prendre plusieurs jours.

## Mes envois

![Onglet Mes envois](../images/mes-envois.png)

Voir [Gérer ses envois](envois.md).
