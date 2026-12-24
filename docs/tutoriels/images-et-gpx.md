# Tutoriel : des photos d'un autre appareil

Appareil photo ou téléphone sans géolocalisation : une trace GPX enregistrée en même temps suffit à positionner les
images. L'outil d'extraction vidéo n'est pas nécessaire.

## Préparer la prise de vue

- Démarrez l'enregistrement de la trace sur le téléphone **avant** la première photo.
- Au début de la sortie, **photographiez l'heure** affichée par le téléphone : l'écart avec l'heure du fichier donne
  le décalage d'horloge de l'appareil.
- Gardez les photos originales, avec leur heure de prise de vue.

## Positionner les images

1. Onglet **2. Photos** : choisir le dossier des photos.
2. Déplier **Photos sans position : les caler sur un GPX**.
3. Indiquer la trace GPX.
4. Régler le fuseau de l'heure des images (France : +1 h en hiver, +2 h en été) et l'avance de l'horloge de l'appareil.
5. **Positionner les images (crée une copie)**.

![Positionnement avec un GPX](../images/images.png)

Le résultat est écrit dans `<dossier>_geotagues`. Les originaux ne sont pas modifiés et les images ne sont pas
recompressées. Le dossier contient aussi `images.geojson` et `track.geojson`.

## Contrôler

Le message final indique le nombre d'images positionnées et le nombre d'images hors de la trace.

| Constat sur la carte | Correction |
|---|---|
| Aucune image positionnée | le fuseau est probablement faux |
| Images décalées vers l'avant ou l'arrière du trajet | **Recaler la trace** sous une photo, puis relancer le positionnement |
| Quelques images hors trace au début ou à la fin | prises avant le démarrage ou après l'arrêt de la trace |

Cliquez ensuite sur **Écarter les images floues**, puis passez à [l'envoi](../guide/assistant.md#envoi).

![Après le tri des images floues](../images/images-floues.png)
