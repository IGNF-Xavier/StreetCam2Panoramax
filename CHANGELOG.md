# Journal des modifications

## 1.4.0 - 2026-12-31

- Chaque photo issue d'une vidéo emporte les réglages de la vidéo (`camera:video`), son instant (`capture:frame`), la
  précision de sa position (`position:accuracy`) et la rotation de la caméra pendant la pose (`camera:motion`, HERO11
  Black)
- Après recalage, la précision annoncée est l'écart mesuré entre repères (0,5 m au moins), dit sur les onglets
  Recalage et Publier et dans le journal d'envoi ; avec moins de trois arrêts de repère, celle du GPS est gardée
- L'identifiant de chaque photo est choisi à l'envoi : les repères et les jalons passés désignent leur photo
- Les repères et les mesures de hauteur sont encadrés sur les photos (annotations, jamais comptées comme objets)
- Les jalons acceptés sans repère partent avec les photos (`position:skipped`), et les repères avec leur pixel
- Modifier une campagne accepte les tags corrigés depuis Panoramax2Vector
- Le point visé pour un repère suit le terrain (raster choisi dans l'algorithme, sinon altimétrie de l'IGN) au lieu
  d'un sol plat ; visée refusée à moins de 2° sous l'horizon
- Une même marque visée depuis deux photos se place au croisement, sans terrain ni hauteur
- Pendant la visée la carte se cadre à 12 m, le pointage s'accroche aux sommets d'une référence vecteur (PCRS), les
  repères douteux sont signalés « à vérifier » ; la hauteur d'après un objet tient compte du dénivelé
- Nouvel algorithme « Situer un point du sol visé dans une photo »
- Les images extraites d'une vidéo GoPro portent la précision GPS du moment (`GPSDOP`, absente sans fixe), le temps de
  pose et la sensibilité (`ExposureTime`, `ISOSpeedRatings`)
- Le numéro de série du boîtier n'est jamais écrit ; le géotaguage et l'envoi le retirent des photos qui le portaient
  (EXIF, bloc GoPro, XMP), sans toucher aux originaux
- Documentation : page « API Panoramax et restitution photogrammétrique »

## 1.3.0 - 2026-12-31

- Présentation aux couleurs de Panoramax : en-tête, onglets, titres et boutons à icônes, bleu pour avancer, contour
  rouge pour retirer
- Aide « Comment faire ? » sur chaque écran, que l'on masque et rouvre à tout moment
- Informations en plus grand et en texte foncé, jamais écrasées par les boutons
- Corrigé : « publier » n'est plus proposé pour un lot ou des photos déjà publics
- Corrigé : le suivi de la sortie reste affiché après un redémarrage et suit le lot choisi
- Compléter ou corriger les tags d'une campagne déjà envoyée, même sans l'extension : déplacement, météo,
  objectif, hauteur de caméra, calage, tags de photo ; traitement `edit_tags`, avec simulation avant écriture
- Les campagnes envoyées autrement apparaissent dans le Suivi
- Le tableau de bord et la vue Photos suivent la dernière campagne choisie, dossier ou ligne du Suivi ; pour une
  campagne publiée, son bouton montre les photos
- Onglet Objets : un bandeau replié dit ce que deviennent les descriptions, avec le renvoi vers Panoramax2Vector pour la saisie
  géolocalisée
- Recalage : mêmes jalons que Panoramax2Vector, dont ceux conseillés après un virage ; les distances ignorent le
  bruit du GPS à l'arrêt et les trous de la trace
- « Se déconnecter » révoque le jeton sur le serveur, au lieu de seulement l'oublier
- Documentation : page « Cas d'usage », contrat d'échange avec Panoramax2Vector, captures refaites
- Suivi de la sortie en tableau de bord ; fond de carte chargé à l'ouverture du recalage
- Corrigé : les photos trop proches, écartées à un premier envoi, n'étaient plus reconnues au suivant
- Corrigé : clic sur un repère ou un jalon de la carte, compteurs de l'onglet Photos
- Onglet Photos en trois blocs (vérifier, caler, décrire), avec l'état du calage et le nombre de photos à envoyer
- Volet Calage : aller à une photo par son numéro, suivre celle choisie sur la carte, barre du parcours avec ses jalons
- Jalons en vert (calé) ou orange (à faire), tableau par jalon, jalon acceptable sans repère
- Repère revu depuis le tableau ou la carte : photo avec la visée, point pointé et écart sur la carte
- Description des objets : les boutons restent en place, « Autres tags » se vide après chaque ajout
- Licence GNU GPL version 3 ou ultérieure
- Lecture des modèles d'objectif, inclinaison et tags : mêmes calculs que Panoramax2Vector, partagés dans
  `geometry/`, vérifiés sur les mêmes cas de référence (`contrat/`)
- Volet « Calage » sous la carte, en quatre onglets : caméra, hauteur, recalage, publication
- Hauteur mesurée sur une photo, d'après une bande de passage piéton ou un objet de taille connue
- Recalage des positions d'après des repères pointés sur une vue de dessus, joint aux photos dans les tags
  `position:shift` et `position:landmark`
- QGIS 3.44 au moins
- Hauteur de la caméra, mesurée au mètre : saisie dans l'onglet Envoi ou par l'algorithme « Noter la hauteur de la
  caméra », jointe aux photos dans le tag `camera:height`
- L'inclinaison est aussi inscrite dans le tag `camera:attitude`, avec sa provenance ; pour les photos d'autres
  caméras, les champs de tangage et de roulis qu'elles portent dans leur XMP sont repris
- Modèles d'objectif : une focale en pixels, une distorsion ou un étirement qui ne se relisent pas jusqu'aux coins ne
  sont plus envoyés ; la raison d'un refus est affichée (dossier, envoi, import)
- « Extraire les images » signale un outil d'extraction d'une autre version que l'extension
- `images.geojson` note l'instant et le rang de l'image écrite, et l'inclinaison est lue à cet instant

## 1.2.0 - 2026-12-30

- L'inclinaison de la caméra (tangage et roulis), lue dans les capteurs d'une HERO11 Black, est notée à l'extraction
  dans `attitude.json` et jointe à l'envoi de chaque photo (`pers:pitch`, `pers:roll`)

## 1.1.2 - 2026-12-30

- Envoi, publication, suppression et objectif non reconnu : la confirmation s'affiche dans le panneau ou la vue
  « Photos » au lieu d'une fenêtre bloquante ; changer un réglage retire la question
- L'extension signale quand l'outil d'extraction n'a pas sa version et donne la commande de mise à jour
- Vidéo sans position GPS : la demande d'une trace s'affiche dans l'onglet au lieu d'ouvrir une fenêtre bloquante
- Panneau et vue « Photos » : l'onglet Envoi et le volet de saisie ne sont plus coupés, les six onglets restent visibles
- Itinéraire : un nom de lieu ambigu est cherché d'abord près de la carte affichée ; le bouton est bloqué pendant la
  recherche
- Messages : ils nomment les champs du panneau et non les options de la ligne de commande, et n'affichent plus de trace
  Python ; un serveur indisponible ou un jeton refusé est signalé dans Suivi
- Netteté : un fichier illisible est signalé au lieu d'arrêter le contrôle
- Après un envoi, la couche précédente du même lot est retirée
- Corrections : plantage occasionnel pendant les échanges avec le serveur, et plantage possible à la désactivation de
  l'extension pendant un calcul
## 1.1.1 - 2026-12-29

- Envoi : une photo sur laquelle des objets ont été saisis n'est plus écartée comme « trop proche » ; c'est sa voisine
  qui n'est pas envoyée, et deux photos saisies très proches sont gardées toutes les deux
- Relecture après envoi : quand le lot contient des objets saisis, la vue s'ouvre sur « Tous les états » et ne les cache plus
- Libellés du volet : « Sans cadres (H) » et « Autres en points »

## 1.1.0 - 2026-12-29

- La vue « Photos » est ancrée dans un volet sous la carte au lieu de la recouvrir ; il se ferme, se détache et se
  déplace comme les volets de QGIS
- Nouveau bloc « Sortie » : où en est le dossier (extrait, vérifié, envoyé, publié), un bouton pour l'étape suivante et
  « Autre sortie » pour en reprendre une
- La lecture des photos avant l'envoi (doublons, objectif, météo) se fait en arrière-plan
- Deux nouveaux traitements : « Vérifier un dossier avant l'envoi » et « Avancement d'une sortie »

## 1.0.3 - 2026-12-29

- Envoi : les photos que le serveur refuserait (déjà envoyées, ou trop proches de la précédente) sont annoncées et
  écartées ; case « Écarter les doublons » (en ligne de commande : `--keep-duplicates` pour les envoyer)
- Netteté mesurée à l'ouverture de l'onglet Envoi pour un dossier jamais contrôlé ; les photos floues sont mises de
  côté à la demande
- Fenêtre « Photos » : les objets masqués par un filtre sont signalés, avec « Tout montrer »
- Les messages longs s'affichent en entier dans le panneau ; chaque refus du serveur dit quoi faire
- Correction : depuis l'onglet Photos, « Aide » ouvre la bonne section

## 1.0.2 - 2026-12-28

- Objectifs en 16:9 dans la réserve : HERO11 Black (Large) et modèles Lensfun recadrés, à choisir
- Les objectifs aux proportions différentes de vos images sont grisés, avec leurs noms raccourcis ; « Retirer » ne
  s'affiche que pour un objectif importé
- Objectif non reconnu : le message renvoie à la vidéo d'origine
- Le tableau des envois tient dans le panneau, les onglets Vidéo et Configuration sont moins hauts

## 1.0.1 - 2026-12-28

- Correction : en SuperView et HyperView, un `camera:distortion` faux était joint aux photos
- Nouveau tag `camera:warp` pour les images étirées, quel que soit l'appareil : polynôme de l'étirement et modèle de
  l'image non étirée. Lu dans les vidéos GoPro, ou importé

## 1.0.0 - 2026-12-28

- Envoi : l'onglet indique l'objectif reconnu ; liste des objectifs en réserve (importés et Lensfun)
- Import d'un objectif depuis un `cameras.json` ou une vidéo GoPro, conservé pour les fois suivantes
- Réglages de l'objectif lus aussi dans les photos GoPro qui les contiennent
- Proposition d'importer un objectif quand des photos n'en ont pas
- « Positionner avec un GPX » reporte le `cameras.json` avec les copies

## 0.9.0 - 2026-12-28

- Objectif : importez votre modèle (`cameras.json` d'OpenSfM / OpenDroneMap) à l'envoi
- Tous les modèles, et le tag `camera:distortion`, sont à ce format ; le fichier noté à l'extraction s'appelle
  `cameras.json`

## 0.8.0 - 2026-12-28

- Le modèle de distorsion de l'objectif part avec chaque photo (tag `camera:distortion`) : réglages écrits par
  la GoPro dans sa vidéo, à défaut base Lensfun (CC BY-SA 3.0)

## 0.7.0 - 2026-12-27

- Envoi : option « Ajouter la météo » (Open-Meteo.com), relevée par heure et par secteur pour les sorties longues,
  avec les tags `weather`, `temperature` et `precipitation`
- Les trois modèles d'envoi proposent le même réglage

## 0.6.2 - 2026-12-25

- Nouveau modèle `itineraire_de_collecte` : trajet, carte vélo, traces et GPX en un lancement
- Correction : les modèles livrés proposent bien leurs champs de sortie dès le démarrage de QGIS

## 0.6.1 - 2026-12-24

- Nouvel onglet « Itinéraire » dans le panneau : départ, arrivée et étapes par texte ou clic sur la carte,
  recalcul et enregistrement GPX
- Itinéraire : les traces Panoramax existantes s'affichent sur la carte, récentes et anciennes distinguées
- Suggestions de lieux aussi dans la fenêtre du traitement sous QGIS 4
- Nombres affichés sans décimales inutiles

## 0.6.0 - 2026-12-24

- Itinéraire vélo de collecte : détour par les rues jamais ou anciennement photographiées, étapes, export GPX
- Départ, arrivée et étapes par adresse, lieu ou commune (Géoplateforme, Nominatim en secours) ou sur la carte
- Connecteurs Geovelo et GraphHopper (clé personnelle)
- Cartes vélo CyclOSM et OpenCycleMap

## 0.5.0 - 2026-12-24

- Une seule fenêtre pour saisir et relire les objets : familles et types à gauche, vue par photo ou par type
- Validation, correction et suppression de plusieurs objets à la fois depuis la grille d'un type
- Loupe, et avancement photo par photo : détections à vérifier ou vérifiées, saisie faite, à faire ou sans objet
- « Corriger » remplace le type de l'objet au lieu d'en ajouter un second
- Familles et types tirés de vos listes, avec motifs (`*`) et classement par clic droit
- Le tri et la publication se font dans la même fenêtre : vue « Toutes les photos » et onglet « Tri et publication » ; l'ancien visualiseur disparaît
- Confirmation d'envoi rédigée en clair (visibilité, mode de déplacement)
- Documentation : le parcours en quatre vidéos, et une page avec le schéma et les paramètres de chaque modèle
- Modèles : les sorties ont un libellé (leurs noms changent : `sequence`, `dossier_des_images`, `dossier_des_copies`) ; les trois fichiers `.model3` sont aussi joints à la release

## 0.4.0 - 2026-12-24

- L'assistant devient un panneau ancré à côté de la carte, avec la photo dans le panneau
- Couper le début et la fin du trajet à l'extraction, pour ne pas montrer son domicile
- Retirer des photos avant l'envoi, une à une ou près du départ et de l'arrivée ; elles peuvent être remises
- Caler une trace GPX ou FIT en désignant sur la carte l'endroit où une photo a été prise
- Afficher la couverture Panoramax existante
- Marque et modèle de caméra pour les appareils autres que GoPro
- Trois nouveaux traitements (retirer des photos, caler une trace, couverture) ; le modèle vidéo sait couper les extrémités
- Publication accessible depuis « Suivi », suppression à l'écart, motifs de refus affichés sans survol
- Textes accentués ; heures correctement affichées sous les photos d'un dossier

## 0.3.0 - 2026-12-24

- GPS des vidéos hors GoPro : piste `camm`, bloc Insta360, fichier `.fit` Garmin ; GPX accepté pour toutes les caméras
- Sans trace dans la vidéo, l'assistant propose de choisir un GPX ou un FIT, et demande l'heure de début si besoin
- Fichiers bruts `.insv` refusés avec la marche à suivre
- Nouveaux traitements : attendre le traitement serveur, charger les photos d'un dossier
- Trois modèles `.model3` prêts à l'emploi, utilisables en lot (QGIS 3.44 et 4.4)

## 0.2.0 - 2026-12-24

- L'outil d'extraction `gopro2panoramax` devient `streetcam2panoramax` (à réinstaller) et le dépôt devient `StreetCam2Panoramax`
- L'extension « Panoramax GoPro » devient **StreetCam2Panoramax** ; réglages, connexion et journal des envois sont repris. Les identifiants des traitements Processing passent de `panoramax_gopro:` à `streetcam2panoramax:`
- Publication par lot, photo par photo ou pour une sélection, et retrait du public
- Photos déjà positionnées (autres caméras, 360) affichées sur la carte sans trace GPX
- Images extraites d'une vidéo 360 déclarées comme telles ; fichiers bruts `.360` refusés avec la marche à suivre
- Précision GPS exigée (DOP) réglable, et message clair quand la position est trop imprécise

- Visualiseur de photos dans QGIS : clic sur un point de la carte, défilement, cadres des objets
- Bascule entre l'image du serveur et le fichier local, et publication d'un lot depuis le visualiseur
- Fond de plan IGN ajouté quand le projet n'en a aucun (Plan IGN ou photographies aériennes, au choix)
- Listes de saisie modifiables, contrôlées selon la syntaxe OpenStreetMap, avec import et export
- « Mes envois » indique pourquoi le serveur refuse une image
- La relecture affiche le score de confiance des détections automatiques

## 0.1.3 - 2026-12-24

- Saisie assistée des objets : formulaire par type (mobilier, éclairage, voirie, végétation, commerces) et cadres sur la photo
- Relecture après envoi des objets du serveur : confirmer, corriger, supprimer ou ajouter un oubli, sans doublon avec la détection automatique
- Tags Panoramax : mode de déplacement et tags libres sur la séquence, tags sur les photos, cadres autour d'objets
- Réglage de l'orientation de la caméra (avant, droite, arrière, gauche) pour le cap des images
- Compatibilité QGIS 4 (Qt6) : réseau, fenêtre et chargement des couches
- La fenêtre reste utilisable pendant les traitements : on change d'onglet, on consulte ses envois, on peut la fermer sans rien interrompre
- Barre d'avancement et bouton « Annuler » visibles depuis tous les onglets
- « Mes envois » suit seul le traitement par le serveur (colonne « Avancement ») et signale quand un lot est prêt

## 0.1.2 - 2026-12-23

- Le bouton « Documentation », le menu et les liens d'aide ouvrent le [site de documentation](https://ignf-xavier.github.io/qgis_gopro_panoramax/)
- Windows : l'outil d'extraction est lancé avec le Python du système, et non plus avec celui de QGIS
- Message GPS corrigé : une vidéo lancée sans position peut en obtenir une en cours d'enregistrement
- Extension et outil `gopro2panoramax` passent tous deux en 0.1.2

## 0.1.1 - 2026-12-15

Extension QGIS seule (l'outil `gopro2panoramax` reste en 0.1.0).

- Documentation accessible depuis QGIS : bouton « Documentation » de l'assistant (ouvre la page de l'onglet affiché), entrée de menu, lien d'aide de chaque algorithme Processing

## 0.1.0 - 2026-12-08

Première version, expérimentale.

- Lecture du GPS des vidéos GoPro (GPS9 / GPS5), trace GPX de secours calée sur l'horloge de la caméra
- Extraction d'images géolocalisées tous les N mètres (cap, date UTC)
- Tri des images floues
- Géopositionnement par GPX d'images prises autrement, sans modifier les originaux
- Panoramax : connexion par le navigateur, envoi avec reprise, liste, visibilité, suppression, chargement d'une séquence
- Extension QGIS : fournisseur Processing (10 algorithmes) et assistant guidé
- Ligne de commande `gopro2panoramax`
