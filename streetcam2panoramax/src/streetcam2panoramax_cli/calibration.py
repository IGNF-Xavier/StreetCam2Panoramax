"""Calibrations d'une sortie, gardees dans le dossier des photos entre l'extraction et l'envoi.

`calibration.json` note, photo par photo, le contenu des tags a joindre a l'envoi. Les photos, leurs
coordonnees et `images.geojson` ne sont pas modifies. Une valeur ne suit une photo que tant qu'elle garde
la meme taille : apres une nouvelle extraction dans le dossier, les anciennes valeurs sont sans effet.
"""
from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

from .geometry import calibration_tags

FILE = "calibration.json"
HEIGHT = calibration_tags.HEIGHT
KEYS = (HEIGHT,)
HEIGHT_RANGE = calibration_tags.HEIGHT_RANGE_M  # metres, du centre optique au sol


def _read(folder: str) -> dict:
    """{nom: {"octets": n, cle du tag: contenu}} ; ValueError si le fichier existe et ne se lit pas."""
    path = os.path.join(folder, FILE)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            photos = json.load(f)["photos"]
        if not all(isinstance(entry, dict) for entry in photos.values()):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("Fichier de calibration illisible : %s" % path)
    return photos


def _write(folder: str, photos: dict) -> None:
    path = os.path.join(folder, FILE)
    if not photos:
        if os.path.exists(path):
            os.remove(path)
        return
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"v": 1, "photos": photos}, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def of_files(files: List[str]) -> Dict[str, dict]:
    """{nom: {cle: contenu}} des valeurs qui portent bien sur ces photos."""
    out, folders = {}, {}
    for path in files:
        folder, name = os.path.split(path)
        if folder not in folders:
            folders[folder] = _read(folder)
        entry = folders[folder].get(name)
        if entry and os.path.isfile(path) and entry.get("octets") == os.path.getsize(path):
            out[name] = {key: entry[key] for key in KEYS if key in entry}
    return out


def _update(files: List[str], key: str, content: Optional[dict]) -> int:
    """Pose (ou retire, avec None) une valeur sur des photos d'un meme dossier."""
    if not files:
        return 0
    folder = os.path.dirname(files[0])
    photos, kept = _read(folder), of_files(files)
    for path in files:
        name = os.path.basename(path)
        values = dict(kept.get(name, {}))
        if content is None:
            values.pop(key, None)
        else:
            values[key] = content
        if values:
            photos[name] = dict(values, octets=os.path.getsize(path))
        else:
            photos.pop(name, None)
    _write(folder, photos)
    return len(files)


def set_height(files: List[str], meters: float) -> int:
    """Hauteur mesuree au metre ; vaut pour ces photos, donc pour un seul montage."""
    if not HEIGHT_RANGE[0] <= meters <= HEIGHT_RANGE[1]:
        raise ValueError("La hauteur de la caméra doit être comprise entre %g et %g m." % HEIGHT_RANGE)
    return _update(files, HEIGHT, {"v": 1, "m": round(float(meters), 2), "methode": "ruban", "statut": "saisie"})


def remove_height(files: List[str]) -> int:
    return _update(files, HEIGHT, None)


def height(files: List[str]) -> tuple:
    """(hauteur en metres ou None si les photos n'en ont pas ou en ont plusieurs, photos qui en ont une)."""
    found = [v[HEIGHT].get("m") for v in of_files(files).values() if HEIGHT in v]
    return (found[0] if len(set(found)) == 1 else None), len(found)


def tags(files: List[str]) -> Dict[str, list]:
    """{nom: tags a joindre}."""
    return {name: [{"key": key, "value": json.dumps(content, ensure_ascii=False, separators=(",", ":"))}
                   for key, content in values.items()]
            for name, values in of_files(files).items() if values}


def carry(src: str, dst: str, names: List[str]) -> None:
    """Suit les photos copiees dans un autre dossier (geotaguage)."""
    values = of_files([os.path.join(src, n) for n in names])
    if not values:
        return
    photos = _read(dst)
    for name, entry in values.items():
        copy = os.path.join(dst, name)
        if entry and os.path.isfile(copy):
            photos[name] = dict(entry, octets=os.path.getsize(copy))
    _write(dst, photos)
