# Itinéraire vélo de collecte

Avant de sortir, calculez un trajet de A à B qui fait un détour raisonnable par les rues **jamais photographiées** ou
dont la dernière prise de vue est **ancienne**.

Menu **Extensions → StreetCam2Panoramax → Itinéraire vélo de collecte...** (ou boîte à outils, groupe *Préparer une
sortie*).

<video controls preload="metadata" style="width:100%" src="../../videos/5-itineraire.mp4"></video>

![Trajet de collecte sur la carte CyclOSM](../images/itineraire.png)

| Couleur (cerné de noir) | Signification |
|---|---|
| magenta | rue jamais photographiée |
| jaune | dernière prise de vue plus ancienne que l'âge choisi |
| blanc | photographiée récemment |

## Réglages

![Fenêtre du traitement](../images/itineraire-traitement.png)

| Paramètre | Rôle | Par défaut |
|---|---|---|
| Départ, arrivée : adresse, lieu ou commune | suggestions pendant la frappe, les lieux proches de la carte affichée en premier | |
| ... ou point sur la carte | bouton **...** ; le texte saisi est prioritaire | |
| Étapes | adresses ou lieux séparés par `;`, ou couche de points suivie dans l'ordre | aucune |
| Détour maximal | longueur en plus acceptée, par rapport au trajet direct | 30 % |
| Refaire les prises de vue de plus de | âge à partir duquel une rue est à refaire | 2 ans |
| Instances Panoramax | couvertures consultées | `ign,osm-fr` |
| Calculateur d'itinéraire | calcul interne, Geovelo ou GraphHopper | interne |
| Carte vélo en fond | CyclOSM, OpenCycleMap ou rien | CyclOSM |
| Trace GPX | fichier à charger sur le téléphone | aucune |

## Désigner les lieux

![Suggestions pendant la frappe](../images/itineraire-suggestions.png)

La recherche utilise le géocodage de la **Géoplateforme** (adresses, lieux, communes). Choisissez une suggestion pour
être sûr du lieu retenu ; sinon le meilleur résultat est pris et son nom s'affiche dans le journal. Quand la
Géoplateforme ne trouve pas (hors de France par exemple), **Nominatim** (© OpenStreetMap contributors) est interrogé.

## Longs trajets et étapes

- 25 km au plus entre deux points successifs, 100 km au total.
- Au-delà, ajoutez des étapes : créez une couche de points, placez-les dans l'ordre du trajet et choisissez-la dans
  **Étapes**. Une étape sert aussi à imposer un passage (un pont, un quartier).
- Seul un couloir autour du trajet est téléchargé, morceau par morceau. À titre indicatif, un trajet d'environ 20 km
  avec une étape a demandé une à deux minutes.

## Calculateurs avec compte

Le calcul interne est gratuit et sans compte. Deux services peuvent le remplacer : l'extension choisit les rues à
collecter, puis leur demande de tracer le trajet qui passe par ces rues.

| Service | Compte | Points de passage |
|---|---|---|
| [Geovelo](https://developers.geovelo.app/api-itineraire/) | accès à demander, tarif sur proposition | 8 |
| [GraphHopper](https://graphhopper.com/dashboard/signup) | offre gratuite non commerciale, puis payante | 3 |

Saisissez la clé dans le menu **Clés des services vélo...** : elle est chiffrée par QGIS.

![Saisie des clés](../images/itineraire-cles.png)

Chaque calcul peut demander plusieurs trajets au service, décomptés de votre quota.

## Cartes vélo

| Carte | Clé |
|---|---|
| CyclOSM (OpenStreetMap France) | aucune |
| OpenCycleMap (Thunderforest) | clé personnelle, offre gratuite disponible |

Elles sont aussi proposées dans **Fond de plan si aucun**. La clé Thunderforest est écrite dans les projets QGIS qui
affichent OpenCycleMap : ne partagez pas ces projets tels quels.

## À savoir

- Regardez le trajet avant de partir : les règles cyclables du calcul interne sont simplifiées.
- Les lieux saisis sont envoyés à la Géoplateforme (et à Nominatim en secours).
- La zone du trajet est envoyée au service OpenStreetMap (Overpass), aux instances Panoramax et, si vous en
  choisissez un, au calculateur.
- Deux voies très proches et parallèles peuvent être confondues.
