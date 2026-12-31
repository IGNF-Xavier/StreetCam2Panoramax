# Cas de référence du contrat d'interface (version 2)

Ces fichiers disent ce que Panoramax2Vector et StreetCam2Panoramax doivent lire et calculer de la
même façon. Les deux dépôts exécutent les mêmes cas, sans réseau ni interface.

`generer.py` écrit tous les fichiers et `MANIFESTE.json`. Il n'importe rien des extensions : les
valeurs attendues viennent du contrat et des formules qu'il contient. Pour changer un cas, on modifie
ce script, on le relance, puis on passe les tests des deux côtés.

| Dossier | Contenu |
|---|---|
| `tags/` | propriétés d'une photo (comme dans l'API) et ce qu'il faut en tirer |
| `annotations/cas.json` | rôle d'une annotation de mesure, ou objet ; carré d'un repère, au pixel près |
| `recalage/rattachement.json` | dans quelle photo un repère a été pointé : identifiant, puis heure |
| `publication/cas.json` | tags d'une photo et valeurs voulues, ce qu'une correction envoie |
| `gardes/cas.json` | tags portés et tags gardés avec la campagne : ce qui est repris, ce qui reste gardé (Panoramax2Vector) |
| `optique/valides`, `optique/invalides` | caméras et étirements, avec le verdict dans `optique/verdicts.json` |
| `optique/directions.json` | pixel et direction attendue, à 0,05° près |
| `hauteur/cas.json` | visées et hauteur de caméra attendue, au millimètre |
| `recalage/precision.json` | précision des positions après un recalage (`fixed_accuracy`) |
| `recalage/cas.json` | repères et instants, décalage attendu, priorités, au centimètre |
| `route/cas.json` | photos d'un parcours (`[lon, lat, secondes]`), portions, jalons à 5 m près, état de chaque photo, jalons acceptés sans repère, repères à vérifier |
| `sol/cas.json` | hauteur, site et terrain (pente, marche), distance attendue au millimètre près ou refus ; croisements de deux visées, à 5 cm près |
| `ecrans/ecrans.json` | libellés, couleurs et gestes des écrans communs |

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
- `passe` : présent, et vrai, seulement quand la photo porte `position:skipped` ;
- `visees_reperes` : `{id: [x, y]}`, présent seulement quand un repère porte un `pixel` utilisable ;
- `photos_reperes` : `{id: identifiant}`, présent seulement quand un repère porte un `picture` utilisable ;
- `photos_passees` : les `picture` des tags `position:skipped`, présent seulement quand il y en a ;
- `video`, `precision`, `image_video` : présents seulement quand `camera:video`, `position:accuracy`,
  `capture:frame` sont lus ; un champ facultatif absent vaut vide ou `null` ;
- `ignores` : `[clé, raison]`, avec `too_long`, `unreadable`, `unknown_version`, `missing`,
  `out_of_range` ou `conflict`.

Précisions apportées au contrat, à reprendre des deux côtés :

- un angle au-delà de 45° n'est pas une inclinaison plausible ; les angles publiés entre 0 et 360°
  sont ramenés autour de zéro (348,5 vaut −11,5) ;
- une clé à valeur unique (`camera:attitude`, `camera:height`, `position:shift`) portée deux fois avec
  des valeurs différentes est ignorée (`conflict`) ; `position:landmark` et `position:skipped` admettent
  plusieurs valeurs ;
- une hauteur dont le statut n'est ni `etalonnee` ni `saisie` est appliquée mais signalée à vérifier ;
- une position RTK fixée n'est pas décalée ;
- des repères posés dans Panoramax2Vector remplacent les tags pour toute la campagne, y compris là où
  ils ne portent pas.
