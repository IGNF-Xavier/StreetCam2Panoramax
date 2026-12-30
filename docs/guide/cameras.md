# Caméras

## Où est le GPS d'une vidéo ?

| Source | Caméras | Lecture |
|---|---|---|
| Télémétrie GoPro (GPMF) | GoPro HERO, MAX, Fusion | automatique |
| Piste `camm` (format Google Street View) | appareils et logiciels qui l'écrivent (certaines caméras 360) | automatique |
| Bloc GPS en fin de fichier | Insta360, quand le GPS vient d'une télécommande ou du téléphone | automatique |
| Fichier `.fit` à côté de la vidéo | Garmin VIRB | à choisir à la place du GPX |
| Trace `.gpx` (téléphone, montre) | toutes les caméras | à choisir |

Quand la vidéo n'a pas de trace exploitable, le panneau propose de choisir un fichier GPX ou FIT. La trace est calée
sur l'horloge de la caméra : vérifiez la position des premières images et corrigez au besoin le décalage. Si la vidéo
ne donne pas son heure de début, elle vous est demandée (en UTC).

Une position « fixe » (une seule pour toute la vidéo, fréquente sur les caméras 360) ne suffit pas : il faut la trace.

## Essais sur des vidéos

| Caméra | Résultat |
|---|---|
| HERO11 | images géolocalisées avec le GPS de la caméra |
| HERO5, HERO6, MAX (modes HERO et 360 assemblé) | images géolocalisées avec le GPS de la caméra |
| Fusion | idem en relevant la précision exigée (DOP 8) |
| Ricoh Theta X, Theta S, Garmin VIRB 360 | images extraites avec une trace GPX |
| Fichiers bruts `.360` (GoPro MAX) et `.insv` (Insta360) | refusés : exporter d'abord en vidéo 360 à plat avec le logiciel de la caméra |

## Photos déjà géolocalisées

Onglet **2. Photos** : choisissez le dossier, puis **Placer sur la carte**. La position et le cap sont lus dans les
images ; l'envoi se fait ensuite sans les modifier. Vérifié sur des photos 360 GoPro MAX et Fusion, Insta360 Titan,
Ricoh Theta V et Z1, Labpano Pilot, Samsung Gear 360 et Garmin VIRB 360.
