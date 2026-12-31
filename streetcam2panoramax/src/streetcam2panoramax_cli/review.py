"""Relecture des objets enregistres sur le serveur (detections automatiques et saisies), sans creer de doublons.

Regles : une correction modifie le cadre existant ; un ajout qui recouvre un cadre de meme nature le complete au lieu
d'en creer un second ; les tags qualifiant une valeur retiree (`detection_model[cle=valeur]`...) partent avec elle.
"""
from __future__ import annotations

from typing import Iterable, List, Optional, Sequence

from .geometry import calibration_tags
from .tags import format_tags

OVERLAP = 0.5  # part commune / reunion a partir de laquelle deux cadres designent le meme objet
_AUTO = ("detection_model[", "classification_model[")


def bbox(shape) -> list:
    """[minx, miny, maxx, maxy] ; le serveur rend un polygone GeoJSON."""
    if isinstance(shape, dict):
        xs, ys = zip(*shape["coordinates"][0])
        return [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))]
    return [int(v) for v in shape or []]


def is_qualifier(key: str) -> bool:
    return key.endswith("]") and ("_model[" in key or "_confidence[" in key)


def confidence(semantics) -> Optional[int]:
    """Confiance de la detection en pourcentage, None pour une saisie."""
    for t in semantics:
        if t["key"].startswith("detection_confidence["):
            try:
                return int(round(float(t["value"]) * 100))
            except ValueError:
                return None
    return None


def server_objects(items: dict, collection: str = "") -> List[dict]:
    """Un objet par cadre enregistre sur les photos d'une sequence."""
    out = []
    for feature in items.get("features", []):
        props = feature.get("properties", {})
        for annotation in props.get("annotations") or []:
            if calibration_tags.annotation_role(annotation):
                continue
            semantics = [{"key": t["key"], "value": t["value"]} for t in annotation.get("semantics") or []]
            box = bbox(annotation.get("shape"))
            out.append({
                "collection": collection or feature.get("collection", ""), "picture": feature.get("id", ""),
                "annotation": annotation.get("id", ""), "file": props.get("original_file:name") or "",
                "rank": props.get("geovisio:rank_in_collection") or 0,
                "tags": format_tags([t for t in semantics if not is_qualifier(t["key"])]),
                "source": "auto" if any(t["key"].startswith(_AUTO) for t in semantics) else "saisie",
                "box": box, "semantics": semantics, "confidence": confidence(semantics), "geometry": feature.get("geometry")})
    return out


def overlap(a: Sequence[int], b: Sequence[int]) -> float:
    """Part commune de deux rectangles rapportee a leur reunion (0 a 1)."""
    if len(a) != 4 or len(b) != 4:
        return 0.0
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = float(w * h)
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def same_object(objects: Sequence[dict], box: Sequence[int], new: Sequence[dict]) -> Optional[dict]:
    """Cadre existant qui recouvre `box` et porte au moins une cle commune avec la saisie."""
    keys = {t["key"] for t in new}
    found = [(overlap(o["box"], box), o) for o in objects]
    found = [(score, o) for score, o in found
             if score >= OVERLAP and keys & {t["key"] for t in o["semantics"]}]
    return max(found, key=lambda f: f[0])[1] if found else None


def correction(current: Sequence[dict], new: Sequence[dict], type_keys: Iterable[str] = ()) -> List[dict]:
    """Modifications (add / delete) pour que le cadre porte `new`. Les cles non saisies sont conservees.

    `type_keys` : cles qui disent ce qu'est l'objet (`barrier`, `natural`...). Si la saisie en porte une, les autres
    sont retirees : un objet corrige change de type au lieu d'en cumuler deux.
    """
    wanted = {}
    for t in new:
        wanted.setdefault(t["key"], set()).add(t["value"])
    removed = [t for t in current if t["key"] in wanted and t["value"] not in wanted[t["key"]]]
    types = set(type_keys)
    bare = lambda key: key.split("|", 1)[-1]  # noqa: E731
    if any(bare(k) in types for k in wanted):
        removed += [t for t in current if t["key"] not in wanted and not is_qualifier(t["key"])
                    and bare(t["key"]) in types]
    gone = tuple("[%s=%s]" % (t["key"], t["value"]) for t in removed)
    removed += [t for t in current if gone and is_qualifier(t["key"]) and t["key"].endswith(gone)]
    have = {(t["key"], t["value"]) for t in current}
    changes = [{"key": t["key"], "value": t["value"], "action": "delete"} for t in removed]
    changes += [{"key": t["key"], "value": t["value"], "action": "add"} for t in new
                if (t["key"], t["value"]) not in have]
    return changes
