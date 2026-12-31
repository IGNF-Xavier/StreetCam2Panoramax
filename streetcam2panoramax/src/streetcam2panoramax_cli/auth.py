"""Authentification Panoramax integree : jeton obtenu via le navigateur, sans copier-coller.

Principe (identique au client officiel) :
  1. on demande un jeton non reclame a l'API ;
  2. on ouvre dans le navigateur la page qui le rattache au compte de l'utilisateur ;
  3. on attend que l'API accepte le jeton, puis on le range dans un `TokenStore`.

Le stockage est injectable : la CLI utilise un fichier ; le plugin QGIS fournira un
`TokenStore` base sur le gestionnaire d'authentification de QGIS (QgsAuthManager),
comme le plugin Geoplateforme.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import time
from typing import Callable, Dict, Optional

from .panoramax_api import ApiError, PanoramaxClient, normalize_url


class AuthError(Exception):
    pass


class TokenStore:
    """Interface de stockage des jetons, un par instance."""

    def load(self, api_url: str) -> Optional[str]:
        raise NotImplementedError

    def save(self, api_url: str, token: str, token_id: str = "", user: str = "") -> None:
        raise NotImplementedError

    def delete(self, api_url: str) -> None:
        raise NotImplementedError


def default_config_dir() -> str:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    path, old = os.path.join(base, "streetcam2panoramax"), os.path.join(base, "gopro2panoramax")
    if not os.path.exists(path) and os.path.isdir(old):  # ancien nom : connexion et journal des envois repris
        shutil.copytree(old, path)
    return path


class FileTokenStore(TokenStore):
    def __init__(self, path: Optional[str] = None):
        self.path = path or os.path.join(default_config_dir(), "credentials.json")

    def _read(self) -> Dict[str, dict]:
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def load(self, api_url):
        return (self._read().get(normalize_url(api_url)) or {}).get("token")

    def save(self, api_url, token, token_id="", user=""):
        data = self._read()
        data[normalize_url(api_url)] = {"token": token, "token_id": token_id, "user": user}
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def delete(self, api_url):
        data = self._read()
        if data.pop(normalize_url(api_url), None) is not None:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)


def token_id(jwt: str) -> str:
    """Numero du jeton, porte par le jeton lui-meme (champ `sub`) ; "" s'il ne se lit pas."""
    try:
        payload = jwt.split(".")[1]
        return str(json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))).get("sub") or "")
    except (AttributeError, IndexError, ValueError):
        return ""


def revoke(client: PanoramaxClient, token: str) -> bool:
    """Supprime le jeton sur le serveur. False si le serveur ne l'a pas fait."""
    ident = token_id(token)
    if not ident:
        return False
    holder = PanoramaxClient(client.base_url, token=token, transport=client.transport, timeout=client.timeout)
    try:
        holder.delete_token(ident)
    except (ApiError, OSError, RuntimeError):
        return False
    return True


def login(
    client: PanoramaxClient,
    store: TokenStore,
    open_browser: Callable[[str], object],
    description: str = "streetcam2panoramax",
    timeout: float = 300.0,
    poll: float = 2.0,
    on_wait: Optional[Callable[[float], None]] = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Parcours de connexion complet. Retourne les infos utilisateur (`/api/users/me`)."""
    info = client.generate_token(description)
    jwt = info.get("jwt_token")
    if not jwt:
        raise AuthError("Réponse inattendue de l'API : pas de jeton.")
    open_browser(client.claim_url(info))
    probe = PanoramaxClient(client.base_url, token=jwt, transport=client.transport, timeout=client.timeout)
    t0 = time.time()
    while True:
        try:
            user = probe.me()
            break
        except ApiError as e:
            if e.status not in (401, 403):
                raise
        elapsed = time.time() - t0
        if elapsed > timeout:
            raise AuthError("Connexion non validée dans le navigateur (délai de %d s dépassé)." % timeout)
        if on_wait:
            on_wait(elapsed)
        sleep(poll)
    store.save(client.base_url, jwt, token_id=info.get("id", ""), user=user.get("name", ""))
    client.token = jwt
    return user


def login_with_token(client: PanoramaxClient, store: TokenStore, token: str) -> dict:
    """Variante manuelle : jeton colle par l'utilisateur (verifie avant d'etre enregistre)."""
    probe = PanoramaxClient(client.base_url, token=token.strip(), transport=client.transport, timeout=client.timeout)
    try:
        user = probe.me()
    except ApiError as e:
        raise AuthError("Jeton refuse par le serveur (%s)." % e) from e
    store.save(client.base_url, token.strip(), user=user.get("name", ""))
    client.token = token.strip()
    return user
