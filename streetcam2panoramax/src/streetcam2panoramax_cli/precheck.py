"""Avant l'envoi : ecarter les photos que le serveur refuserait (deja envoyees, ou trop proches de la precedente)."""
from __future__ import annotations

import os
from typing import Collection, Dict, List, Optional, Tuple

from . import tags
from .history import UploadHistory, file_digest
from .panoramax_api import ApiError, PanoramaxClient
from .track import GpsPoint, haversine_m

SENT = "déjà envoyée"
CLOSE = "trop proche de la précédente"
DEFAULT_RULES = (1.0, 60.0)  # metres, degres : valeurs par defaut d'une instance GeoVisio
# Ecartement demande au serveur quand deux photos decrites sont proches. Pas 0 : une valeur « vide » risquerait
# d'etre remplacee par le defaut de l'instance.
KEEP_DISTANCE = 0.001


def server_rules(client: PanoramaxClient) -> Optional[Tuple[float, float]]:
    """(distance, rotation) sous lesquelles l'instance refuse un doublon ; None si elle ne les refuse pas."""
    try:
        defaults = client.configuration().get("defaults") or {}
    except (ApiError, OSError, ValueError, AttributeError):
        return DEFAULT_RULES
    distance = defaults.get("duplicate_distance", DEFAULT_RULES[0])
    rotation = defaults.get("duplicate_rotation", DEFAULT_RULES[1])
    if distance is None or float(distance) <= 0:
        return None
    return float(distance), float(rotation if rotation is not None else 180.0)


def _positions(files: List[str]) -> List[dict]:
    """[{name, time, lat, lon, heading}] des photos qui portent leur position, dans l'ordre de prise de vue."""
    try:
        from PIL import Image
    except ImportError:
        return []

    def degrees(dms, ref):
        value = float(dms[0]) + float(dms[1]) / 60 + float(dms[2]) / 3600
        return -value if str(ref).upper() in ("S", "W") else value

    rows = []
    for path in files:
        try:
            with Image.open(path) as im:
                ex = im.getexif()
                gps, sub = dict(ex.get_ifd(0x8825)), ex.get_ifd(0x8769)
                taken = str(sub.get(0x9003) or ex.get(0x0132) or "")
                taken += "." + str(sub.get(0x9291) or "0").strip()
            row = {"name": os.path.basename(path), "time": taken, "lat": degrees(gps[2], gps.get(1, "N")),
                   "lon": degrees(gps[4], gps.get(3, "E")), "heading": float(gps[17]) if 17 in gps else None}
        except (OSError, KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
            continue
        rows.append(row)
    return sorted(rows, key=lambda r: (r["time"], r["name"]))


def described(files: List[str]) -> set:
    """Noms des photos sur lesquelles des tags ou des cadres ont ete saisis."""
    out = set()
    for folder in {os.path.dirname(p) for p in files}:
        out.update(name for name, e in tags.load(folder).items() if e.get("semantics") or e.get("annotations"))
    return out & {os.path.basename(p) for p in files}


def _close(a: dict, b: dict, distance: float, rotation: float) -> bool:
    gap = haversine_m(GpsPoint(0.0, None, a["lat"], a["lon"]), GpsPoint(0.0, None, b["lat"], b["lon"]))
    turn = 0.0
    if a["heading"] is not None and b["heading"] is not None:
        turn = abs((b["heading"] - a["heading"] + 180.0) % 360.0 - 180.0)
    return gap <= distance and turn <= rotation


def too_close(files: List[str], distance: float, rotation: float, keep: Collection[str] = ()) -> List[str]:
    """Photos a `distance` metres au plus de la derniere gardee, et dans la meme direction a `rotation` pres.

    Les photos de `keep` (decrites par l'utilisateur) ne sont jamais ecartees : c'est leur voisine qui part.
    """
    out, kept = [], []
    for row in _positions(files):
        if row["name"] in keep:
            while kept and kept[-1]["name"] not in keep and _close(kept[-1], row, distance, rotation):
                out.append(kept.pop()["name"])
        elif kept and _close(kept[-1], row, distance, rotation):
            out.append(row["name"])
            continue
        kept.append(row)
    return sorted(out)


def close_described(files: List[str], distance: float, rotation: float) -> bool:
    """Vrai si la liste, deja debarrassee de ses doublons, garde des photos decrites que le serveur refuserait."""
    keep = described(files)
    if len(keep) < 2 or too_close(files, distance, rotation, keep):
        return False  # liste non filtree : les regles de l'instance doivent continuer a s'appliquer
    rows = _positions(files)
    return any(_close(a, b, distance, rotation) for a, b in zip(rows, rows[1:]))


def refused(files: List[str], api_url: str, rules: Optional[Tuple[float, float]] = DEFAULT_RULES,
            history: Optional[UploadHistory] = None, current_lot: str = "") -> Dict[str, str]:
    """{nom: motif} des photos a ne pas envoyer. `current_lot` : lot en cours de reprise, a ne pas compter."""
    history = history or UploadHistory()
    sent = history.sent(api_url, except_lot=current_lot)
    out = {os.path.basename(p): SENT for p in files if sent and file_digest(p) in sent}
    if rules:
        # sur tout le dossier, envoyees comprises : sinon une photo ecartee au premier envoi repartirait seule
        # au suivant, faute de voisine a qui la comparer
        for name in too_close(files, *rules, keep=described(files)):
            out.setdefault(name, CLOSE)
    return out


def describe(found: Dict[str, str]) -> str:
    """« 2 trop proches de la précédente, 1 déjà envoyée »."""
    count = lambda reason: sum(v == reason for v in found.values())  # noqa: E731
    parts = []
    if count(CLOSE):
        parts.append("%d %s" % (count(CLOSE), CLOSE.replace("proche", "proches" if count(CLOSE) > 1 else "proche")))
    if count(SENT):
        parts.append("%d %s%s" % (count(SENT), SENT, "s" if count(SENT) > 1 else ""))
    return ", ".join(parts)
