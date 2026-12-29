"""Journal local des envois (complete la liste du serveur, sert aussi de memoire des dossiers sources)."""
from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set

from .auth import default_config_dir
from .panoramax_api import normalize_url


def file_digest(path: str) -> str:
    """Empreinte d'un fichier : le serveur refuse deux fois le meme contenu."""
    stat = os.stat(path)
    return _digest(os.path.abspath(path), stat.st_size, stat.st_mtime_ns)


@lru_cache(maxsize=20000)
def _digest(path: str, size: int, modified: int) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class UploadHistory:
    def __init__(self, path: Optional[str] = None):
        self.path = path or os.path.join(default_config_dir(), "uploads.json")

    def all(self, api_url: Optional[str] = None) -> List[dict]:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return []
        if api_url:
            api_url = normalize_url(api_url)
            data = [e for e in data if e.get("api_url") == api_url]
        return data

    def _write(self, entries: List[dict]) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(entries, f, indent=2, ensure_ascii=False)

    def add(self, api_url: str, upload_set_id: str, title: str, folder: str, nb_files: int) -> None:
        entries = [e for e in self.all() if not (e.get("api_url") == normalize_url(api_url)
                                                  and e.get("upload_set_id") == upload_set_id)]
        entries.append({
            "api_url": normalize_url(api_url), "upload_set_id": upload_set_id, "title": title,
            "folder": os.path.abspath(folder), "nb_files": nb_files, "status": "envoi en cours",
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
        self._write(entries)

    def update(self, api_url: str, upload_set_id: str, **fields) -> Optional[dict]:
        entries = self.all()
        hit = None
        for e in entries:
            if e.get("api_url") == normalize_url(api_url) and e.get("upload_set_id") == upload_set_id:
                e.update(fields)
                hit = e
        if hit:
            self._write(entries)
        return hit

    def find(self, api_url: str, upload_set_id: str) -> Optional[dict]:
        for e in self.all(api_url):
            if e.get("upload_set_id") == upload_set_id:
                return e
        return None

    # -- fichiers envoyes -------------------------------------------------------
    def _sent_path(self) -> str:
        return os.path.join(os.path.dirname(self.path), "sent_files.json")

    def _sent(self) -> Dict[str, Dict[str, str]]:
        """{instance: {empreinte: lot}}"""
        try:
            with open(self._sent_path(), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _write_sent(self, data: Dict[str, Dict[str, str]]) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self._sent_path(), "w", encoding="utf-8") as f:
            json.dump(data, f)

    def add_sent(self, api_url: str, upload_set_id: str, digests: List[str]) -> None:
        data = self._sent()
        data.setdefault(normalize_url(api_url), {}).update((d, upload_set_id) for d in digests)
        self._write_sent(data)

    def sent(self, api_url: str, except_lot: str = "") -> Set[str]:
        return {d for d, lot in self._sent().get(normalize_url(api_url), {}).items() if lot != except_lot}

    def forget_sent(self, api_url: str, upload_set_id: str) -> None:
        """Lot supprime : ses fichiers peuvent etre renvoyes."""
        data = self._sent()
        files = data.get(normalize_url(api_url))
        if files:
            data[normalize_url(api_url)] = {d: lot for d, lot in files.items() if lot != upload_set_id}
            self._write_sent(data)
