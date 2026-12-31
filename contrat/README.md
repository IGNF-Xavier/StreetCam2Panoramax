# Cas de référence du contrat d'interface (version 2)

Ces fichiers disent ce que Panoramax2Vector et StreetCam2Panoramax doivent lire et calculer de la
même façon. Les deux dépôts exécutent les mêmes cas, sans réseau ni interface.

`generer.py` écrit tous les fichiers et `MANIFESTE.json`. Il n'importe rien des extensions : les
valeurs attendues viennent du contrat et des formules qu'il contient. Pour changer un cas, on modifie
ce script, on le relance, puis on passe les tests des deux côtés.

| Dossier | Contenu |
|---|---|
| `tags/` | propriétés d'une photo (comme dans l'API) et ce qu'il faut en tirer |
| `optique/valides`, `optique/invalides` | caméras et étirements, avec le verdict dans `optique/verdicts.json` |
| `optique/directions.json` | pixel et direction attendue, à 0,05° près |
| `hauteur/cas.json` | visées et hauteur de caméra attendue, au millimètre |
| `recalage/cas.json` | repères et instants, décalage attendu, priorités, au centimètre |
| `route/cas.json` | photos d'un parcours (`[lon, lat, secondes]`), portions, jalons à 5 m près, état de chaque photo, repères à vérifier |

## Lecture des tags

`attendu` contient :

- `attitude` : `tangage`, `roulis`, `origine` (`camera:attitude`, `pers`, ou la clé EXIF/XMP du
  tangage, à défaut du roulis), puis `source` et `incertitude` du tag (vide et `null` sinon). Une
  seule source, jamais de cumul : le tag, sinon `pers:`, sinon les champs EXIF/XMP. Pour ceux-ci,
  comme le serveur Panoramax, chaque angle est pris séparément, dans `Xmp.Camera` puis
  `Xmp.GPano` ;
- `hauteur` : `m` et `verifiee` (statut `etalonnee` ou `saisie`) ;
- `recalage` : `[e, n]` en mètres ;
- `reperes` : identifiants des repères lus ;
- `ignores` : `[clé, raison]`, avec `too_long`, `unreadable`, `unknown_version`, `missing`,
  `out_of_range` ou `conflict`.

Précisions apportées au contrat, à reprendre des deux côtés :

- un angle au-delà de 45° n'est pas une inclinaison plausible ; les angles publiés entre 0 et 360°
  sont ramenés autour de zéro (348,5 vaut −11,5) ;
- une clé à valeur unique (`camera:attitude`, `camera:height`, `position:shift`) portée deux fois avec
  des valeurs différentes est ignorée (`conflict`) ; `position:landmark` admet plusieurs valeurs ;
- une hauteur dont le statut n'est ni `etalonnee` ni `saisie` est appliquée mais signalée à vérifier ;
- une position RTK fixée n'est pas décalée ;
- des repères posés dans Panoramax2Vector remplacent les tags pour toute la campagne, y compris là où
  ils ne portent pas.
