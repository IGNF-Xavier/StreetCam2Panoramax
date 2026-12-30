"""Branchement du coeur sur QGIS : transport HTTP et stockage du jeton.

- `QgisTransport` passe par QgsNetworkAccessManager : proxy, certificats et authentification
  reseau de QGIS sont respectes (comme le plugin Geoplateforme).
- `QgisTokenStore` range le jeton dans le gestionnaire d'authentification de QGIS
  (configuration "APIHeader" chiffree par le mot de passe maitre), jamais en clair dans un fichier.
"""
from __future__ import annotations

import os
import shutil
from typing import Optional

from qgis.core import QgsApplication, QgsAuthMethodConfig, QgsNetworkAccessManager, QgsSettings
from qgis.PyQt.QtCore import QByteArray, QEventLoop, QTimer, QUrl
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest

from .core.auth import TokenStore
from .core.panoramax_api import Response, Transport, normalize_url

SETTINGS_PREFIX = "streetcam2panoramax/authcfg/"
OLD_NAME, NAME = "panoramax_gopro", "streetcam2panoramax"


def migrate_old_name() -> None:
    """L'extension s'appelait « Panoramax GoPro » : reprend une fois ses reglages (dont la connexion) et ses fichiers."""
    settings = QgsSettings()
    if settings.value(NAME + "/migrated"):
        return
    for key in settings.allKeys():
        if key.startswith(OLD_NAME + "/"):
            new = NAME + key[len(OLD_NAME):]
            if not settings.contains(new):
                settings.setValue(new, settings.value(key))
    old = os.path.join(QgsApplication.qgisSettingsDirPath(), OLD_NAME)
    new = os.path.join(QgsApplication.qgisSettingsDirPath(), NAME)
    if os.path.isdir(old):
        shutil.copytree(old, new, dirs_exist_ok=True)
    settings.setValue(NAME + "/migrated", True)


def _exec(loop):
    return loop.exec() if hasattr(loop, "exec") else loop.exec_()


class QgisTransport(Transport):
    """Requete HTTP bloquante (a appeler depuis une tache, pas depuis l'interface)."""

    def request(self, method, url, headers, body, timeout):
        nam = QgsNetworkAccessManager.instance()
        req = QNetworkRequest(QUrl(url))
        for k, v in headers.items():
            req.setRawHeader(k.encode("utf-8"), v.encode("utf-8"))
        try:
            req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
        except AttributeError:  # Qt6 : enumeration deplacee
            pass
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        reply = nam.sendCustomRequest(req, method.encode("ascii"), QByteArray(body or b""))
        got = {}

        def read():
            # tout est lu ici : en tache de fond, QGIS peut detruire la reponse des la fin du signal
            if got:  # deja lue : le signal peut arriver apres la lecture directe
                return
            try:
                status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
                got.update(status=status, error=reply.errorString(),
                           headers={bytes(k).decode("utf-8", "replace").lower(): bytes(v).decode("utf-8", "replace")
                                    for k, v in reply.rawHeaderPairs()},
                           body=bytes(reply.readAll()) if status is not None else b"")
            except RuntimeError:  # reponse detruite : une exception dans un signal Qt ferait tomber le processus
                pass
            finally:
                loop.quit()

        reply.finished.connect(read)
        timer.timeout.connect(loop.quit)
        timer.start(int(timeout * 1000))
        if reply.isFinished():
            read()
        else:
            _exec(loop)
        timer.stop()
        try:
            reply.finished.disconnect(read)  # sinon rappele plus tard sur une reponse detruite
        except (TypeError, RuntimeError):
            pass
        try:
            if not got:
                try:
                    reply.abort()
                except RuntimeError:
                    pass
                raise OSError("délai dépassé (%d s) : %s %s" % (timeout, method, url))
            if got["status"] is None:
                raise OSError("réseau : %s" % got["error"])
            return Response(int(got["status"]), got["headers"], got["body"])
        finally:
            try:
                reply.deleteLater()
            except RuntimeError:  # deja detruite par QGIS
                pass


class QgisTokenStore(TokenStore):
    """Un jeton par instance, dans le QgsAuthManager ; seul l'identifiant de la config va dans QgsSettings."""

    def _key(self, api_url: str) -> str:
        return SETTINGS_PREFIX + normalize_url(api_url).replace("/", "_").replace(":", "")

    def _auth_id(self, api_url: str) -> str:
        return QgsSettings().value(self._key(api_url), "") or ""

    def load(self, api_url: str) -> Optional[str]:
        auth_id = self._auth_id(api_url)
        if not auth_id:
            return None
        cfg = QgsAuthMethodConfig()
        if not QgsApplication.authManager().loadAuthenticationConfig(auth_id, cfg, True):
            return None
        value = cfg.configMap().get("Authorization", "")
        return value[7:] if value.startswith("Bearer ") else None

    def save(self, api_url: str, token: str, token_id: str = "", user: str = "") -> None:
        am = QgsApplication.authManager()
        if not am.setMasterPassword(True):
            raise RuntimeError("Mot de passe maître QGIS requis pour enregistrer le jeton.")
        cfg = QgsAuthMethodConfig("APIHeader")
        auth_id = self._auth_id(api_url)
        if auth_id:
            am.loadAuthenticationConfig(auth_id, cfg, True)
        cfg.setName("Panoramax %s" % normalize_url(api_url))
        cfg.setMethod("APIHeader")
        cfg.setConfigMap({"Authorization": "Bearer " + token})
        ok = am.updateAuthenticationConfig(cfg) if auth_id else am.storeAuthenticationConfig(cfg)
        if isinstance(ok, tuple):  # PyQGIS renvoie (bool, config) pour store
            ok = ok[0]
        if not ok:
            raise RuntimeError("Impossible d'enregistrer le jeton dans le gestionnaire d'authentification.")
        QgsSettings().setValue(self._key(api_url), cfg.id())

    def delete(self, api_url: str) -> None:
        auth_id = self._auth_id(api_url)
        if auth_id:
            QgsApplication.authManager().removeAuthenticationConfig(auth_id)
        QgsSettings().remove(self._key(api_url))


def history_path() -> str:
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "streetcam2panoramax", "uploads.json")


class ServiceKeys(QgisTokenStore):
    """Cles des services velo, rangees comme les jetons."""

    def _key(self, api_url: str) -> str:
        return SETTINGS_PREFIX + "cle_" + api_url.split("/")[-1].split(".")[0]

    def _url(self, service: str) -> str:
        return "https://%s.invalid" % service  # simple nom d'enregistrement, jamais appele

    def saved(self, service: str) -> bool:
        return bool(self._auth_id(self._url(service)))

    def key(self, service: str) -> str:
        return self.load(self._url(service)) or ""

    def save_key(self, service: str, value: str) -> None:
        self.save(self._url(service), value)

    def delete_key(self, service: str) -> None:
        self.delete(self._url(service))
        QgsSettings().remove(self._key(self._url(service)))
