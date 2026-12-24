# Caméras

## Vidéos

L'extraction lit le GPS que les caméras GoPro enregistrent dans la vidéo. Essais faits sur des fichiers d'exemple :

| Caméra | Résultat |
|---|---|
| HERO11 | images géolocalisées |
| HERO5, HERO6, MAX (modes HERO et 360 assemblé) | images géolocalisées |
| Fusion | images géolocalisées en relevant la précision exigée (DOP 8) |
| Fichier brut `.360` (MAX) | refusé : exporter d'abord en vidéo 360 à plat avec GoPro Player |

Une vidéo lancée avant que le GPS soit verrouillé n'a pas de position : utilisez une trace GPX. Pour une autre
marque, il faut aussi une trace GPX (leur GPS embarqué n'est pas lu).

## Photos déjà géolocalisées

Onglet **2. Images** : choisissez le dossier, puis **Voir sur la carte**. La position et le cap sont lus dans les
images ; l'envoi se fait ensuite sans les modifier. Vérifié sur des photos 360 GoPro MAX et Fusion, Insta360 Titan,
Ricoh Theta V et Z1, Labpano Pilot, Samsung Gear 360 et Garmin VIRB 360.
