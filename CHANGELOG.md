# Journal des modifications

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
