# Développement

## Architecture

```
streetcam2panoramax/src (Python pur)  ->  algorithmes Processing  ->  panneau / boîte à outils / modeleur / qgis_process
                                  ->  ligne de commande
```

| Chemin | Contenu |
|---|---|
| `streetcam2panoramax/src/streetcam2panoramax_cli/` | cœur : télémétrie GPMF, trace, netteté, géopositionnement, client API, opérations partagées (`service.py`) ; `cli.py` et `frames.py` (PyAV) pour la ligne de commande |
| `qgis_streetcam2panoramax/streetcam2panoramax/algorithms.py`, `provider.py` | fournisseur Processing : adaptation du cœur à QGIS |
| `.../dialog.py` | panneau : lance les algorithmes (`QgsProcessingAlgRunnerTask`) |
| `.../qgis_io.py` | transport HTTP (`QgsNetworkAccessManager`) et jeton (`QgsAuthManager`) |
| `.../qt_sharpness.py` | netteté avec `QImage` et numpy, mêmes scores que la version Pillow |
| `.../external.py` | détection et lancement de l'outil d'extraction |

L'extension ne contient aucun binaire. Son dossier `core/` est une copie du cœur, générée et non versionnée.

## Construire

```
python sync_core.py        # copie le cœur dans l'extension (sans cli.py ni frames.py)
python build_plugin.py     # streetcam2panoramax.zip
python -m pip wheel --no-deps -w dist ./streetcam2panoramax
```

## Calculs communs avec Panoramax2Vector

Les modules de `streetcam2panoramax_cli/geometry/` (objectif, recalage, inclinaison, hauteur, lecture des tags) et les
cas de référence de `contrat/` viennent de [Panoramax2Vector](https://github.com/IGNF-Xavier/Panoramax2Vector). Ils ne
se modifient pas ici : ils se corrigent là-bas, puis se recopient depuis un clone de ce dépôt :

```
python sync_geometry.py <dossier du clone>
```

Les tests du cœur passent ces cas avec le code de cet outil.

## Tester

Cœur et ligne de commande (depuis `streetcam2panoramax/`, avec `src` dans `PYTHONPATH`, `av` et `Pillow` installés) :

```
python -m unittest discover -s tests
```

Extension, avec le Python de QGIS, contre un faux serveur local, après `python sync_core.py` :

```
"C:\Program Files\QGIS 3.44\bin\python-qgis-ltr.bat" qgis_streetcam2panoramax\tests\qgis_smoke.py
```

Lancez ce test avec le rendu Windows normal : avec `QT_QPA_PLATFORM=offscreen`, les polices de remplacement faussent
les contrôles de mise en page.

Variables facultatives pour les essais sur des données réelles : `PANO_TEST_VIDEO`, `PANO_TEST_GPX`,
`PANO_TEST_IMAGES`. L'extraction réelle demande l'outil installé dans le Python du système.

## Publier une version

L'extension (`metadata.txt`) et l'outil (`streetcam2panoramax/pyproject.toml` et `src/streetcam2panoramax_cli/__init__.py`) ont
chacun leur version. Mettre à jour `CHANGELOG.md`, puis joindre à la release `streetcam2panoramax.zip`. Si l'outil change, joindre aussi la
roue `streetcam2panoramax-<version>-py3-none-any.whl` à la release `v<version>` : l'extension construit l'adresse
d'installation à partir de la version de l'outil.

## Site de documentation

Le site est construit avec MkDocs Material à partir de `docs/` et `mkdocs.yml`, puis publié sur la branche `gh-pages`.

```
python -m pip install -r requirements-docs.txt
mkdocs serve          # aperçu local
mkdocs gh-deploy      # publication sur GitHub Pages
```
