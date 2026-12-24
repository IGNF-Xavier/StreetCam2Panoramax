# Tutoriel : de la vidéo à Panoramax

Vous partez d'une vidéo filmée à pied ou à vélo et vous arrivez à une séquence sur Panoramax.

**Avant de commencer** : extension et outil d'extraction [installés](../installation.md), compte connecté, et une
vidéo `.MP4` originale de la caméra (voir [bien filmer](../guide/filmer.md)).

!!! tip "Commencez petit"
    Pour ce premier essai, prenez une vidéo de quelques minutes : une cinquantaine d'images suffit.

## Étape 1 : vérifier le GPS

1. Ouvrir le panneau, onglet **1. Vidéo**.
2. Choisir la vidéo. Le dossier de sortie est proposé automatiquement.
3. Facultatif mais conseillé : ajouter la trace GPX enregistrée par votre téléphone pendant la sortie.
4. Cliquer sur **Vérifier le GPS**.

![Vérification du GPS](../images/video.png)

Le compte rendu indique la source de la trace (caméra ou GPX), le nombre de positions utilisables et la distance.
La trace est ajoutée à la carte : vérifiez qu'elle suit bien votre trajet.

??? question "Le GPS de la caméra est mauvais ?"
    S'il a moins de 80 % de points valides et qu'un GPX est fourni, la trace GPX est utilisée, calée sur l'horloge de
    la caméra (précision de l'ordre de 1 à 2 s). Si les points sont en avance ou en retard sur la carte, réglez
    « Décalage trace/vidéo » dans les options avancées, ou utilisez **Recaler la trace** sous une photo après
    l'extraction.

## Étape 2 : extraire les images

1. Garder « Une image tous les 5 m », ou espacer davantage sur route.
2. Indiquer une distance dans **Couper au départ** et **à l'arrivée** si le trajet part de chez vous.
3. Cliquer sur **Extraire les images**.

L'extraction tourne en arrière-plan : QGIS reste utilisable, le panneau peut être fermé sans rien interrompre et le bouton **Annuler** arrête le traitement. À la fin, les
images apparaissent sur la carte sous forme de flèches orientées selon la direction de prise de vue.

![Images sur la carte](../images/carte.png)

## Étape 3 : contrôler les images

Sur l'onglet **2. Photos** :

- parcourez la carte et le dossier ;
- les images floues ont été déplacées dans le sous-dossier `_flous` (option cochée par défaut). Remettez dans le
  dossier celles que vous voulez envoyer quand même ;
- affichez les photos et cliquez sur **Retirer de l'envoi** pour celles que vous ne voulez pas publier.

## Étape 4 : envoyer

1. Onglet **3. Envoi** : vérifiez le nombre d'images, l'instance et la licence.
2. Donnez un titre.
3. Laissez la visibilité sur **Moi seul**.
4. **Envoyer sur Panoramax**, puis confirmez.

![Résumé avant envoi](../images/envoi.png)

Si la connexion coupe, relancez sur le même dossier : l'envoi reprend où il s'était arrêté.

## Étape 5 : vérifier, puis publier

1. Onglet **4. Suivi** : la colonne **Avancement** suit le traitement par le serveur (dont le floutage) ; un message signale quand le lot est prêt.
2. **Voir les photos et publier** pour la comparer à votre trace, et contrôlez les images sur le site de l'instance.
3. Si tout est bon : **Rendre public...** sous la photo, ou **Visibilité du lot...**.

Voir [Gérer ses envois](../guide/envois.md).
