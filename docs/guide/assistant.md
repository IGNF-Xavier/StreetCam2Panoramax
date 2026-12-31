# Le panneau, onglet par onglet

L'icône **StreetCam2Panoramax** ouvre le panneau à droite de la carte. En haut : l'instance, **Couverture**, **Aide**
et l'état de la connexion. Au milieu : les onglets. En dessous : la photo, dès que des photos sont chargées. En bas :
la progression et le **Journal** (replié), utile en cas d'erreur. Le panneau se déplace ou se détache en faisant
glisser son titre.

**Couverture** ajoute à la carte les séquences et photos publiques déjà présentes sur l'instance, pour voir ce qu'il
reste à photographier.

![Couverture Panoramax](../images/couverture.png)

## Configuration

![Onglet Configuration](../images/configuration.png)

| Élément | Rôle |
|---|---|
| Se connecter | ouvre le navigateur et enregistre le jeton |
| Coller un jeton... | utilise un jeton créé sur le site de l'instance |
| Se déconnecter | révoque le jeton sur le serveur, puis l'oublie sur ce poste |
| Vérifier l'installation | contrôle Python, l'outil et le décodeur vidéo |
| Python à utiliser | à renseigner si la détection automatique échoue |

!!! warning "Poste partagé"

    Si le navigateur est déjà connecté à l'instance, la page de rattachement associe le jeton aussitôt, au compte
    ouvert dans le navigateur. Vérifiez le nom affiché après la connexion, et utilisez « Se déconnecter » en partant.

## Vidéo

![Onglet Vidéo](../images/video.png)

| Élément | Rôle | Défaut |
|---|---|---|
| Vidéo(s) | un ou plusieurs `.MP4` | |
| Trace GPX de secours | utilisée si le GPS de la caméra est mauvais | facultative |
| Une image tous les | distance entre deux images | 5 m |
| Couper au départ, à l'arrivée | aucune image sur cette distance (domicile, lieu de travail) | 0 m |
| Caméra tournée | corrige le cap si la caméra ne regarde pas vers l'avant | vers l'avant |
| Décalage trace/vidéo | positif = plus tard (options avancées) | 0 ms |
| Écarter les images floues | tri après extraction (options avancées) | coché |
| Marque et modèle de la caméra | écrits dans les images ; reconnus seuls pour GoPro (options avancées) | vides |
| Vérifier le GPS | trace et compte rendu, sans l'outil externe | |
| Extraire les images | lance l'outil en arrière-plan | |

Si la vidéo n'a pas de position GPS exploitable, une demande apparaît dans l'onglet, sous les options : **Choisir une
trace et relancer** prend un GPX ou un FIT du même trajet. QGIS reste utilisable pendant ce temps.

## Photos

![Onglet Photos](../images/images.png)

- **Placer sur la carte** : charge `track.geojson` et `images.geojson` du dossier.
- **Écarter les floues** : déplace les images floues dans `_flous` ; `sharpness.csv` donne le score de chacune.
  Rien n'est supprimé. Un fichier qui ne peut pas être lu est signalé et reste en place (`illisible` dans le CSV).
- **Décrire** (bloc « Décrire les objets ») : voir [Décrire les objets](#decrire-les-objets).
- **Retirer des photos de l'envoi** : voir [ci-dessous](#retirer-des-photos).
- **Photos sans position** : voir le [tutoriel photos + GPX](../tutoriels/images-et-gpx.md).

## Retirer des photos

- **Une par une** : affichez la photo puis **Retirer de l'envoi**.
- **Près du départ et de l'arrivée** : dépliez **Retirer des photos de l'envoi**, indiquez les distances, puis
  **Retirer ces photos**.

Les photos retirées sont déplacées dans le sous-dossier `_retirees` et disparaissent de la carte. Rien n'est supprimé :
**Remettre les photos retirées** les ramène.

## Caler une trace GPX

Quand les positions viennent d'une trace (GPX du téléphone, FIT), un écart d'horloge les décale le long du trajet.
Affichez une photo dont vous reconnaissez le lieu, cliquez sur **Recaler la trace sur cette photo**, puis sur la carte à l'endroit où
elle a été prise. Le décalage est calculé et reporté dans l'onglet ; pour une vidéo, l'extraction peut être refaite
aussitôt.

## Suivre la sortie { #sortie }

![Bloc Sortie](../images/sortie.png)

Dès qu'un dossier d'images est choisi, le bloc **Sortie**, en haut du panneau, montre où il en est : **extraite**,
**vérifiée** (netteté), **envoyée**, **publiée**. Le bouton mène à l'étape suivante. **Autre sortie** propose les
dossiers déjà envoyés depuis cet ordinateur, ou d'en choisir un autre. L'envoi et la publication sont connus d'après le
journal de cet ordinateur ; ouvrir **Suivi** les actualise depuis le serveur.

## La vue « Photos » { #photos-vue }

Après « Placer sur la carte », une extraction, un positionnement par GPX ou **Voir les photos et publier**, la vue
« Photos » s'ouvre dans un volet sous la carte, qu'elle ne recouvre pas ; le bouton **Feuilleter les photos** la rouvre. Comme
les autres volets de QGIS, il se redimensionne par son bord, se ferme, se déplace ou se détache par sa barre de titre,
par exemple sur un second écran. Elle sert à voir, trier, publier, décrire et relire.

| Vue (au centre) | Usage |
|---|---|
| Par photo | la photo, ses cadres ; **Précédente / Suivante**, la frise sous la photo, **L** pour la loupe, **H** pour voir la photo sans cadres |
| Par type d'objet | une vignette par objet d'un type, sur toutes les photos |
| Toutes les photos | les vignettes des photos ; cochez-en plusieurs pour les retirer ou les publier |

L'onglet **Tri et publication**, à droite :

- avant l'envoi, **Retirer de l'envoi** (la photo, ou les photos cochées), **Remettre les photos retirées** et, avec une
  trace, **Recaler la trace** ;
- après l'envoi, l'état de chaque photo, **Rendre public...** et **Retirer du public...**, et le choix entre l'image du
  serveur, floutée, et votre fichier ;
- **Choisir une photo sur la carte** : un clic sur un point affiche sa photo. Les points sélectionnés dans QGIS sont les
  photos cochées.

## Envoi

![Onglet Envoi](../images/envoi.png)

Le résumé rappelle le nombre d'images, le dossier, l'instance et sa licence. La visibilité est réglée sur
**Moi seul** par défaut. Une confirmation est demandée avant l'envoi, en haut du panneau : rien ne part tant que vous
n'avez pas cliqué sur **Envoyer**, et QGIS reste utilisable. La publication et la suppression se confirment de même.
Changer d'onglet ou de réglage retire la question.

**Écarter les doublons** (coché) : les photos que le serveur refuserait ne sont pas envoyées, et le résumé indique
combien. Il s'agit des photos déjà envoyées depuis cet ordinateur, et de celles prises trop près de la précédente dans
la même direction (à l'arrêt), selon la règle publiée par l'instance (1 m et 60° sur l'instance IGN). Elles restent dans
le dossier.

Une photo sur laquelle vous avez saisi des objets n'est pas écartée comme trop proche : c'est sa voisine qui n'est pas
envoyée. Deux photos saisies très proches sont envoyées toutes les deux.

Les photos sont lues en arrière-plan (doublons, objectif, puis météo à l'envoi) : le résumé se complète quand la
lecture est finie, quelques secondes pour quelques centaines de photos.

Pour un dossier dont la netteté n'a jamais été contrôlée, elle est mesurée à l'ouverture de l'onglet, sans rien
déplacer. S'il y a des photos floues, **Écarter les photos floues** les met dans `_flous`.

**Mode de déplacement** (à pied, à vélo, en voiture) et **Tags de la séquence** s'appliquent à toutes les images.
Tout ce qui est écrit est listé dans [Ce qui est inscrit dans les tags](tags.md).

| Visibilité | Qui voit les images |
|---|---|
| Par défaut | le réglage du compte ou de l'instance |
| Moi seul | vous |
| Utilisateurs connectés | les personnes connectées à l'instance |
| Tout le monde | public |

### Ajouter la météo { #meteo }

Cochez **Ajouter la météo** (décochée par défaut). Le temps au moment de chaque prise de vue
est demandé à [Open-Meteo](https://open-meteo.com) et résumé avant la confirmation, par exemple « 9 h à 11 h nuageux,
7 °C ; 12 h pluie, 6 °C ».

![Confirmation avec la météo](../images/envoi-meteo.png)

| Tag | Valeurs |
|---|---|
| `weather` | `sun`, `clouds`, `fog`, `rain` (dictionnaire Panoramax), `snow` pour la neige |
| `temperature` | degrés Celsius |
| `precipitation` | millimètres sur une heure |
| `source[weather=…]` | `Open-Meteo.com` |

- Une sortie longue est découpée par heure et par secteur d'environ 10 km. Une valeur identique partout devient un tag
  de la séquence ; sinon chaque photo reçoit la sienne.
- Pour corriger, saisissez par exemple `weather=fog` dans les tags de la séquence : votre saisie l'emporte. Un tag posé
  à la main sur une photo l'emporte aussi.
- La position (à environ 1 km près) et la date des photos sont envoyées au service. Celui-ci est gratuit pour un usage
  non commercial ; ses données sont sous licence CC BY 4.0.
- Ce sont des estimations d'un modèle météo, pas des mesures sur place.

### Le modèle de l'objectif { #objectif }

Les photos dont l'objectif est connu partent avec leur modèle de distorsion, et la confirmation indique lequel.
Voir [Le modèle de l'objectif](objectif.md).

## Décrire les objets { #decrire-les-objets }

**Photos → Décrire** (avant l'envoi)

La même vue sert avant et après l'envoi. Elle reste dans son volet, la carte reste utilisable.

![Fenêtre des objets](../images/objets.png)

- **À gauche**, les familles et les types, avec leur nombre d'objets. Cliquez un type pour le mettre en avant ; décochez une
  famille pour la laisser de côté ; cherchez un type par son nom.
- **Au centre**, la vue **Par photo** (les cadres du type choisi, les autres objets en points, **H** pour voir la photo sans cadres) ou
  **Par type d'objet** (une vignette par objet, sur toutes les photos).
- **À droite**, les actions et la description de l'objet.

Pour saisir : choisissez une famille et un objet, renseignez ses champs, puis tracez un **cadre** sur la photo, ou
**Cette photo** (sous « Décrire une photo entière »). Pour un tronçon, sélectionnez ses points sur la carte puis **Ajouter aux points
sélectionnés**. **Autres tags** accepte toute saisie `clé=valeur` ([syntaxe](https://docs.panoramax.fr/tags/)) ; le champ se vide
après chaque ajout, sauf si **Garder pour l'objet suivant** est coché. La saisie
est gardée dans `panoramax_tags.json`, à côté des images, et part avec elles.

**Loupe (L)** agrandit la zone sous la souris, ou l'objet choisi quand la souris est ailleurs.

### Avancement des photos

Au-dessus de la photo, son état ; dessous, le total du dossier.

| Suivi | États |
|---|---|
| Saisie | **saisie**, **pas saisie**, ou **rien à saisir** quand vous l'avez noté avec **Rien à saisir ici** |
| Détections (après envoi) | **à vérifier**, **vérifiée**, ou **aucune détection** |

La liste à droite de ces boutons limite **Précédente** et **Suivante** à un état, par exemple les photos à vérifier.
Ces notes restent sur votre poste, dans `panoramax_avancement.json`, à côté des images.

Les panneaux de signalisation ne sont pas proposés à cette étape : le serveur les détecte lui-même.

### Modifier les listes

Le bouton **Modifier les listes...** ouvre un tableau : une ligne par champ, avec la famille, l'objet, son tag
OpenStreetMap, la clé du champ et les choix proposés (`libellé=valeur`, séparés par ` ; `).

![Listes de saisie](../images/listes.png)

L'enregistrement vérifie la syntaxe OSM (`clé=valeur`, clés en minuscules) et signale la ligne en cause. **Aide OSM**
ouvre la page du wiki de la clé choisie ; une syntaxe correcte ne garantit pas que le tag soit celui en usage.
**Exporter** et **Importer** servent à partager les listes, **Listes d'origine** à revenir à celles de l'extension.

Les familles et les types de la fenêtre viennent de ces listes. Un tag contenant `*` (par exemple `traffic_sign=FR:B*`)
regroupe sous un même type plusieurs valeurs détectées. Un type tombé dans **Autres** se range aussi par un clic droit.

## Relire les objets

**Suivi → Relire les objets...** (après l'envoi)

![Relecture avec la loupe](../images/relecture.png)

La fenêtre affiche les objets enregistrés sur le serveur, détections automatiques et saisies. Le filtre montre d'abord
ceux **à relire**, et la frise sous la photo indique où il en reste.

| Action | Effet |
|---|---|
| Confirmer (Entrée) | note l'objet comme relu, sur votre poste ; **Annuler la dernière confirmation** revient en arrière |
| Corriger | remplace la description par celle du formulaire, sur le même cadre ; un nouveau type remplace l'ancien |
| Supprimer (Suppr) | retire le cadre du serveur ; une nouvelle détection pourrait le recréer |
| Objet suivant (N) | passe au suivant du même type, photo après photo |
| Photo vérifiée | confirme les détections restantes de la photo et la marque vérifiée |
| Relire le serveur | actualise la liste |

Dans la vue **Par type d'objet**, cochez plusieurs vignettes pour les confirmer, les corriger ou les supprimer en une fois.
Les modifications partent au serveur l'une après l'autre ; fermer la fenêtre arrête l'envoi des suivantes.

Quand un filtre ou une famille décochée masque des objets de la photo, leur nombre est indiqué, avec **Tout montrer**.

Pour un objet oublié, tracez son cadre : s'il recouvre un cadre de même nature, celui-ci est complété au lieu d'en créer
un second. La détection a lieu après l'envoi et peut prendre plusieurs jours.

## Suivi

![Onglet Suivi](../images/mes-envois.png)

Voir [Gérer ses envois](envois.md).

## Compléter les tags d'une campagne envoyée { #completer-les-tags }

![Compléter les tags d'une campagne](../images/tags-campagne.png)

Dans « 4. Suivi », choisissez une campagne puis **Compléter les tags de la campagne**. Cela vaut pour les campagnes
publiées ou non, y compris celles envoyées avant l'extension ou par un autre outil.

- **Campagne** : mode de déplacement, météo, autres tags `clé=valeur`.
- **Toutes les photos** : objectif et hauteur de caméra, utiles à la photogrammétrie, et tags à ajouter. Les objectifs
  proposés correspondent à la taille des photos, ceux de l'appareil indiqué par le serveur en premier.
- **Calage d'un dossier** : hauteur, inclinaison, objectif et recalage sont repris des fichiers de même nom.

**Vérifier les changements** annonce le nombre de photos touchées sans rien écrire ; l'envoi demande ensuite votre
accord. Une clé renseignée remplace sa valeur, les autres tags ne sont pas touchés.

Pour une seule photo ou une sélection, ouvrez **Voir les photos** : « Cette photo » et « Les photos sélectionnées sur
la carte » ajoutent le tag choisi, « Retirer ce tag de la photo » l'enlève.

## Ce que deviennent les descriptions d'objets { #descriptions }

Vos descriptions sont partagées avec Panoramax. Une fois la campagne publiée, elles sont visibles de tous : elles
aident à retrouver des photos, et les cadres peuvent servir à entraîner la reconnaissance automatique.

Un cadre désigne un objet **dans la photo**, pas sur la carte. Pour saisir des objets géolocalisés à partir de votre
campagne publiée, utilisez [Panoramax2Vector](https://github.com/IGNF-Xavier/Panoramax2Vector).

