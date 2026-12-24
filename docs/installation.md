# Installation

## L'extension QGIS

Prérequis : QGIS 3.28 ou plus, y compris QGIS 4.

1. Télécharger `streetcam2panoramax.zip` depuis la
   [dernière release](https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases/latest).
2. Dans QGIS : *Extensions > Installer/Gérer les extensions > Installer depuis un ZIP*.
3. Activer « StreetCam2Panoramax ». L'extension étant expérimentale, cocher au besoin « Afficher aussi les extensions
   expérimentales » dans les paramètres du gestionnaire.

L'icône « StreetCam2Panoramax » apparaît dans la barre d'outils, et le fournisseur du même nom dans la boîte à outils
de traitements.

## L'outil d'extraction vidéo

!!! info "Seulement pour partir d'une vidéo"
    Avec des photos déjà prises, passez directement à la [connexion](#se-connecter-à-panoramax).

Une extension QGIS ne peut pas embarquer de décodeur vidéo. L'extraction est confiée à `streetcam2panoramax`, installé
une fois dans un Python du système (pas celui de QGIS) ; l'extension le lance ensuite en arrière-plan.

1. Installer [Python 3.10 ou plus](https://www.python.org/downloads/) en cochant « Add python.exe to PATH ».
2. Dans un terminal :

    ```powershell
    python -m pip install "streetcam2panoramax[extract] @ https://github.com/IGNF-Xavier/StreetCam2Panoramax/releases/download/v0.2.0/streetcam2panoramax-0.2.0-py3-none-any.whl"
    ```

3. Dans l'assistant, onglet *Configuration*, cliquer sur « Vérifier l'installation » : les trois lignes doivent être
   cochées. Pour chaque ligne manquante, un bouton copie la commande à lancer.

## Se connecter à Panoramax

1. Choisir l'instance en haut de la fenêtre : `ign`, `osm-fr` ou une adresse.
2. Onglet *Configuration*, « Se connecter » : le navigateur s'ouvre, validez avec votre compte.
3. Le jeton est rangé dans le gestionnaire d'authentification de QGIS, chiffré par votre mot de passe maître.

Vous pouvez aussi coller un jeton existant.

![Onglet Configuration, connecté et outil prêt](images/configuration-connecte.png)

## Mettre à jour

Installez le nouveau ZIP de la même façon, puis redémarrez QGIS. La
[liste des versions](journal.md) indique si l'outil d'extraction a changé aussi.
