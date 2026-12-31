# Cas d'usage (user stories)

Cette page part de ce que vous voulez faire. Chaque récit dit qui a le besoin, le chemin à suivre et à quoi l'on
reconnaît que c'est fait.

## Les profils

| Profil | Ce qu'il cherche |
|---|---|
| **Contributeur** | photographier des rues et les verser dans Panoramax |
| **Collectivité ou association** | couvrir un territoire, préparer les sorties, garder la maîtrise de la publication |
| **Contributeur de longue date** | enrichir des campagnes déjà en ligne |
| **Réutilisateur** | tirer des objets géolocalisés des photos publiées |

## Vue d'ensemble

| N° | Je veux | Je pars de |
|---|---|---|
| [1](#us1) | préparer une sortie | un départ et une arrivée |
| [2](#us2) | publier ma première campagne | une vidéo |
| [3](#us3) | publier des photos d'un autre appareil | des photos et une trace GPX |
| [4](#us4) | publier des photos déjà géolocalisées | un dossier de JPEG |
| [5](#us5) | reprendre un envoi interrompu | le même dossier |
| [6](#us6) | relire avant de rendre public | un lot envoyé en « Moi seul » |
| [7](#us7) | enrichir une ancienne campagne | une campagne déjà en ligne |
| [8](#us8) | reprendre le calage d'une ancienne sortie | la campagne et son dossier d'origine |
| [9](#us9) | améliorer la position des photos | une sortie pas encore envoyée |
| [10](#us10) | décrire les objets vus | des photos, avant ou après l'envoi |
| [11](#us11) | retirer des photos ou une campagne | un lot envoyé |
| [12](#us12) | traiter beaucoup de sorties | plusieurs vidéos ou dossiers |
| [13](#us13) | obtenir des données géographiques | une campagne publiée |

## Partir de zéro

### US 1 : préparer une sortie { #us1 }

**En tant que** collectivité ou association, **je veux** un trajet qui passe par les rues jamais ou anciennement
photographiées, **afin de** ne pas refaire ce qui existe.

1. Onglet Itinéraire : indiquer le départ, l'arrivée et au besoin des étapes.
2. Calculer, puis enregistrer le GPX et le suivre avec le téléphone.

**C'est fait quand** le GPX est sur le téléphone. [Itinéraire de collecte](guide/itineraire.md)

### US 2 : publier ma première campagne depuis une vidéo { #us2 }

**En tant que** contributeur, **je veux** transformer une vidéo en photos placées sur la carte, **afin de** les
publier sans manipuler de fichiers.

1. Se connecter à l'instance.
2. Onglet Vidéo : vérifier le GPS, couper le départ et l'arrivée, extraire les images.
3. Onglet Photos : feuilleter et écarter les floues.
4. Onglet Envoi : envoyer en « Moi seul », relire, puis publier.

**C'est fait quand** le suivi indique la campagne publiée.
[Tutoriel : de la vidéo à Panoramax](tutoriels/video-vers-panoramax.md)

### US 3 : publier des photos d'un autre appareil { #us3 }

**En tant que** contributeur équipé d'un appareil sans géolocalisation, **je veux** placer mes photos avec une trace
GPX, **afin de** les publier comme les autres.

1. Onglet Photos : choisir le dossier, indiquer la trace, le fuseau et l'avance d'horloge.
2. Créer la copie positionnée et contrôler sur la carte, puis envoyer.

**C'est fait quand** les points suivent le trajet. Les originaux ne sont pas modifiés.
[Tutoriel : des photos d'un autre appareil](tutoriels/images-et-gpx.md)

### US 4 : publier des photos déjà géolocalisées { #us4 }

**En tant que** contributeur, **je veux** envoyer un dossier de photos qui ont déjà leur position, **afin de** les
publier sans repasser par une extraction.

1. Onglet Photos : choisir le dossier, vérifier, écarter les floues.
2. Onglet Envoi : lire le récapitulatif, qui signale les photos que le serveur refuserait.

**C'est fait quand** la campagne est à l'état « Prêt ». [Le panneau, onglet par onglet](guide/assistant.md#envoi)

### US 5 : reprendre un envoi interrompu { #us5 }

**En tant que** contributeur avec une connexion instable, **je veux** reprendre là où l'envoi s'est arrêté, **afin de**
ne pas créer de doublons.

1. Relancer l'envoi sur le même dossier.

**C'est fait quand** le lot en cours est complet. [Gérer ses envois](guide/envois.md)

### US 6 : relire avant de rendre public { #us6 }

**En tant que** responsable de publication, **je veux** voir les images telles que le serveur les a traitées, **afin
de** contrôler le floutage avant que quiconque les voie.

1. Envoyer en « Moi seul ».
2. Onglet Suivi : « Voir les photos et publier », puis publier tout le lot, une sélection ou une photo.

**C'est fait quand** seules les photos voulues sont publiques. [Gérer ses envois](guide/envois.md)

## Reprendre l'existant

### US 7 : enrichir une ancienne campagne { #us7 }

**En tant que** contributeur de longue date, **je veux** compléter des campagnes déjà en ligne, y compris celles
envoyées avant cette extension ou avec un autre outil, **afin de** les rendre plus faciles à retrouver et à exploiter,
sans les renvoyer.

1. Se connecter avec le compte qui les a envoyées.
2. Onglet Suivi : choisir la campagne, puis « Compléter les tags de la campagne ».
3. Ajouter le mode de déplacement, la météo, l'objectif, la hauteur de caméra ou d'autres tags.
4. « Vérifier les changements » annonce ce qui sera touché sans rien écrire, puis confirmer.

**C'est fait quand** les tags sont sur l'instance. Les images ne sont ni renvoyées ni modifiées.
[Compléter les tags](guide/assistant.md#completer-les-tags)

### US 8 : reprendre le calage d'une ancienne sortie { #us8 }

**En tant que** contributeur qui a gardé le dossier d'une sortie déjà publiée, **je veux** y reporter la hauteur,
l'inclinaison, l'objectif et le recalage, **afin qu'**elle serve à la restitution photogrammétrique.

1. Caler le dossier d'origine (onglet Photos).
2. Onglet Suivi : « Compléter les tags de la campagne », section « Calage d'un dossier ».
3. Vérifier les changements, puis envoyer.

**C'est fait quand** les photos de même nom portent les tags. Sans le dossier d'origine, l'objectif et la hauteur
restent possibles (US 7). [Caler les photos](guide/calage.md)

## Améliorer la qualité

### US 9 : améliorer la position des photos { #us9 }

**En tant que** collectivité, **je veux** recaler le parcours sur une orthophoto ou un plan précis, **afin que** les
objets relevés ensuite soient bien placés.

1. Onglet Photos : « Caler », puis choisir les repères aux jalons conseillés.
2. Envoyer : les corrections partent avec les photos, sans modifier les fichiers.

**C'est fait quand** les jalons utiles sont verts. [Caler les photos](guide/calage.md)

### US 10 : décrire les objets vus { #us10 }

**En tant que** contributeur, **je veux** encadrer les objets sur les photos, **afin qu'**on retrouve les images et que
les cadres servent à la reconnaissance automatique.

1. Décrire avant l'envoi, ou relire après (« Relire les objets »).

**C'est fait quand** les descriptions figurent sur la campagne. Elles sont publiques avec elle.
[Ce que deviennent les descriptions](guide/assistant.md#descriptions)

### US 11 : retirer des photos ou une campagne { #us11 }

**En tant que** responsable de publication, **je veux** retirer du public une photo gênante, ou supprimer un lot,
**afin de** respecter les personnes et de corriger une erreur.

1. Onglet Suivi : « Voir les photos et publier », puis « Retirer du public » ; ou « Supprimer le lot ».

**C'est fait quand** la photo n'est plus visible du public. La suppression sur le serveur est définitive.
[Gérer ses envois](guide/envois.md)

## Passer à l'échelle

### US 12 : traiter beaucoup de sorties { #us12 }

**En tant que** collectivité, **je veux** enchaîner les étapes sur plusieurs vidéos ou dossiers, **afin de** ne pas
refaire les mêmes clics.

1. Choisir un des quatre modèles, puis « Exécuter comme processus de lot ».
2. Ou appeler les traitements depuis `qgis_process` ou la ligne de commande.

**C'est fait quand** chaque sortie est envoyée en « Moi seul » : aucun modèle ne publie.
[Les quatre modèles](guide/modeles.md), [algorithmes](algorithmes.md), [ligne de commande](ligne-de-commande.md)

### US 13 : obtenir des données géographiques { #us13 }

**En tant que** réutilisateur, **je veux** saisir des objets géolocalisés à partir des photos publiées, **afin de**
les intégrer dans mon SIG.

1. Installer Panoramax2Vector et ouvrir la campagne.
2. Viser chaque objet depuis deux photos.

**C'est fait quand** les objets sont dans votre GeoPackage. Les tags posés aux US 7 à 9 sont lus automatiquement.
[Contrat d'échange](contrat.md), [Panoramax2Vector](https://github.com/IGNF-Xavier/Panoramax2Vector)
