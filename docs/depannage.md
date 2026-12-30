# Dépannage

Commencez par ouvrir le **Journal** en bas du panneau ; les erreurs Python sont dans *Vue > Panneaux > Journal des
messages*.

## GPS

??? question "La caméra a enregistré le GPS mais n'a jamais obtenu de position valide"
    Filmez après l'acquisition GPS ([bien filmer](guide/filmer.md)), ou fournissez une trace GPX.

??? question "La télémétrie existe mais sans GPS"
    Le GPS était désactivé dans la caméra, ou la vidéo a été retraitée après la prise de vue.

??? question "La liste des envois indique que le serveur est indisponible"
    Le tableau **Suivi** ne montre alors que les envois connus de cet ordinateur. Avec une erreur 401, le jeton est
    refusé : reconnectez-vous dans l'onglet *Configuration*.

??? question "La trace GPX ne recouvre pas la vidéo"
    Vérifiez la date de la trace et l'horloge de la caméra.

??? question "Les images sont décalées le long du trajet"
    Réglez « Décalage trace/vidéo » (vidéo) ou l'avance de l'horloge (photos).

## Outil d'extraction

??? question "L'outil n'est pas détecté"
    Indiquez le chemin complet de Python dans *Configuration*, par exemple `C:\Python312\python.exe`, puis
    « Vérifier l'installation ».

??? question "« Mise à jour conseillée » de l'outil d'extraction"
    L'outil du Python système n'a pas la version de l'extension. Dans *Configuration*, « Copier la commande », puis
    collez-la dans un terminal. L'extraction reste possible en attendant.

??? question "PyAV ou Pillow manquants"
    Relancez la commande d'[installation](installation.md#loutil-dextraction-vidéo) : le bouton « Copier la commande »
    la donne pour votre Python.

## Images

??? question "Presque toutes les images sont écartées"
    La vidéo est probablement floue (faible lumière, vibrations). Le seuil se règle avec l'algorithme « Écarter les
    images floues » ; une simulation permet d'essayer sans rien déplacer.

??? question "Images « hors de la trace »"
    Vérifiez le fuseau et l'horloge de l'appareil.

## Connexion et envoi

??? question "« Non connecté » alors que je me suis connecté"
    Le jeton est propre à chaque instance : vérifiez celle qui est choisie en haut de la fenêtre.

??? question "QGIS demande un mot de passe maître"
    C'est celui du gestionnaire d'authentification de QGIS, qui chiffre le jeton.

??? question "L'envoi s'est arrêté"
    Relancez-le sur le même dossier.

## Signaler un problème

[Ouvrir un ticket sur GitHub](https://github.com/IGNF-Xavier/StreetCam2Panoramax/issues), avec la version de QGIS et
le contenu du Journal. Retirez-en tout jeton ou chemin personnel.
