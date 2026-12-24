# Tutoriel : avec les traitements QGIS

Chaque étape est un algorithme Processing : on peut les lancer seuls, les traiter par lots, les enchaîner dans un
modèle ou les appeler en Python.

## Dans la boîte à outils

*Traitement > Boîte à outils*, puis déplier **StreetCam2Panoramax**.

![Les algorithmes dans la boîte à outils](../images/boite-a-outils.png)

Chaque fenêtre décrit l'algorithme à droite. Exemple avec le positionnement par GPX :

![Algorithme de positionnement](../images/algo-geotag.png)

## Traiter plusieurs dossiers

Clic droit sur l'algorithme, **Exécuter comme processus de lot** : une ligne par dossier, avec sa trace GPX.

## Construire un modèle

Dans le *Modeleur graphique*, on peut enchaîner par exemple :

1. **Positionner des images avec une trace GPX** ;
2. **Écarter les images floues**, sur le dossier produit ;
3. **Envoyer des images sur Panoramax**.

!!! warning "Envoi dans un modèle"
    Gardez la visibilité « Moi seul » et publiez après contrôle.

![Fenêtre de l'envoi](../images/algo-envoi.png)

## En Python

```python
import processing

r = processing.run("streetcam2panoramax:geotag", {
    "FOLDER": "C:/photos", "GPX": "C:/photos/sortie.gpx", "TZ": 2.0, "CLOCK_OFFSET": 0.0,
    "OVERWRITE": False, "OUTPUT_FOLDER": "C:/photos_geotagues", "IMAGES": "TEMPORARY_OUTPUT",
})

processing.run("streetcam2panoramax:filter_blur", {
    "FOLDER": r["OUTPUT_FOLDER"], "MIN_SCORE": 80, "RATIO": 0.5, "DRY_RUN": False,
})
```

La liste des paramètres est dans la [référence des algorithmes](../algorithmes.md).
