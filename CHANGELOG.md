# Journal des modifications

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
