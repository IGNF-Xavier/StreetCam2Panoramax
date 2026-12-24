"""Tags Panoramax (clé=valeur) : saisie, et stockage de ceux des photos a cote des images.

Trois niveaux : la sequence (envoyes avec le lot), la photo, et l'objet encadre dans la photo (annotation).
Ceux des photos et des objets sont gardes dans `panoramax_tags.json` du dossier, puis envoyes avec chaque image.
Syntaxe : https://docs.panoramax.fr/tags/syntax/
"""
from __future__ import annotations

import json
import os
from typing import Dict, List, Optional, Sequence

PICTURE_FILE = "panoramax_tags.json"
TRANSPORTS = ("walk", "bike", "car")  # valeurs de la page d'envoi de Panoramax
MAX_KEY, MAX_VALUE = 256, 2048

Tag = Dict[str, str]


def _split(line: str):
    """Coupe au premier « = » hors crochets : `detection_model[osm|traffic_sign=yes]=x` garde son qualificatif."""
    depth = 0
    for i, c in enumerate(line):
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        elif c == "=" and depth <= 0:
            return line[:i].strip(), line[i + 1:].strip()
    return line.strip(), ""


def parse_tags(text: str) -> List[Tag]:
    """Une etiquette `clé=valeur` par ligne (ou separees par « ; »). Leve ValueError si une ligne est invalide."""
    out: List[Tag] = []
    for line in (text or "").replace(";", "\n").splitlines():
        line = line.strip()
        if not line:
            continue
        key, value = _split(line)
        if not key or not value:
            raise ValueError("Tag invalide : « %s » (attendu : clé=valeur)." % line)
        if len(key) > MAX_KEY or len(value) > MAX_VALUE:
            raise ValueError("Tag trop long : « %s... »." % line[:60])
        tag = {"key": key, "value": value}
        if tag not in out:
            out.append(tag)
    return out


def format_tags(tags: Sequence[Tag], sep: str = " ; ") -> str:
    return sep.join("%s=%s" % (t["key"], t["value"]) for t in tags)


def sequence_tags(transport: str = "", text: str = "") -> List[Tag]:
    """Tags de la sequence : mode de deplacement choisi + saisie libre."""
    tags = parse_tags(text)
    if transport:
        tags = [t for t in tags if t["key"] != "transport"]
        tags.insert(0, {"key": "transport", "value": transport})
    return tags


# ------------------------------------------------------------- tags des photos --

def load(folder: str) -> Dict[str, dict]:
    """{nom du fichier: {"semantics": [...], "annotations": [{"shape": [...], "semantics": [...]}]}}"""
    path = os.path.join(folder, PICTURE_FILE)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:  # illisible : mieux vaut s'arreter qu'envoyer sans les tags
        return json.load(f)


def save(folder: str, data: Dict[str, dict]) -> None:
    data = {n: {k: v for k, v in e.items() if v} for n, e in data.items()}
    data = {n: e for n, e in data.items() if e}
    path = os.path.join(folder, PICTURE_FILE)
    if data:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    elif os.path.exists(path):
        os.remove(path)
    _update_geojson(folder, data)


def add_tags(folder: str, names: Sequence[str], tags: Sequence[Tag]) -> None:
    data = load(folder)
    for name in names:
        current = data.setdefault(name, {}).setdefault("semantics", [])
        current += [t for t in tags if t not in current]
    save(folder, data)


def clear(folder: str, names: Sequence[str]) -> None:
    """Retire tags et cadres des photos indiquees."""
    data = load(folder)
    for name in names:
        data.pop(name, None)
    save(folder, data)


def add_annotation(folder: str, name: str, shape: Sequence[int], tags: Sequence[Tag]) -> None:
    """`shape` = [minx, miny, maxx, maxy] en pixels de l'image, origine en haut a gauche."""
    if not tags:
        raise ValueError("Un cadre doit porter au moins un tag.")
    data = load(folder)
    data.setdefault(name, {}).setdefault("annotations", []).append(
        {"shape": [int(round(v)) for v in shape], "semantics": list(tags)})
    save(folder, data)


def remove_item(folder: str, name: str, index: Optional[int]) -> None:
    """Retire un cadre (`index`) ou les tags de la photo entiere (`index` a None)."""
    data = load(folder)
    entry = data.get(name, {})
    if index is None:
        entry.pop("semantics", None)
    else:
        del entry.get("annotations", [])[index]
    save(folder, data)


def summary(folder: str, names: Sequence[str]) -> tuple:
    """(photos taguees, cadres) parmi `names`."""
    data = load(folder)
    used = [data[n] for n in names if n in data]
    return len(used), sum(len(e.get("annotations") or []) for e in used)


def _update_geojson(folder: str, data: Dict[str, dict]) -> None:
    """Reporte les tags dans images.geojson (champ `tags`), pour les voir sur la carte."""
    path = os.path.join(folder, "images.geojson")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        gj = json.load(f)
    for feature in gj.get("features", []):
        entry = data.get(feature["properties"].get("file"), {})
        tags = list(entry.get("semantics") or [])
        for a in entry.get("annotations") or []:
            tags += a["semantics"]
        feature["properties"]["tags"] = format_tags(tags)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(gj, f)
