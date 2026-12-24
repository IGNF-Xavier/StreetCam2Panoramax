"""Choix de ce qui part : couper les extremites du trajet, retirer des photos, caler une trace.

Python pur (bibliotheque standard ; Pillow seulement pour lire la position de photos sans images.geojson).
Rien n'est supprime : les photos retirees vont dans le sous-dossier `_retirees`.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import List, Optional, Sequence

from .service import jpeg_files
from .track import GpsPoint, haversine_m

REMOVED_DIR = "_retirees"


def _cumulated(points: Sequence[GpsPoint]) -> List[float]:
    out, total = [], 0.0
    for i, p in enumerate(points):
        if i:
            total += haversine_m(points[i - 1], p)
        out.append(total)
    return out


def trim_ends(points: List[GpsPoint], start_m: float = 0.0, end_m: float = 0.0) -> List[GpsPoint]:
    """Retire les `start_m` premiers et `end_m` derniers metres du trajet (domicile, lieu de travail).

    La distance est aussi prise a vol d'oiseau autour du depart et de l'arrivee : un trajet qui repasse
    devant chez soi ne doit pas y laisser d'images.
    """
    if not points or (start_m <= 0 and end_m <= 0):
        return list(points)
    done = _cumulated(points)
    total, first, last = done[-1], points[0], points[-1]
    return [p for p, d in zip(points, done)
            if not (start_m > 0 and (d < start_m or haversine_m(first, p) < start_m))
            and not (end_m > 0 and (total - d < end_m or haversine_m(last, p) < end_m))]


def folder_positions(folder: str) -> List[dict]:
    """[{file, lat, lon, utc}] des photos presentes dans le dossier, dans l'ordre de prise de vue."""
    path = os.path.join(folder, "images.geojson")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    else:
        from .geotag import exif_geojson

        data = exif_geojson(folder)
    present = {os.path.basename(p) for p in jpeg_files(folder)}
    rows = []
    for feature in data.get("features", []):
        props = feature.get("properties") or {}
        coords = (feature.get("geometry") or {}).get("coordinates")
        if props.get("file") in present and coords:
            rows.append({"file": props["file"], "lon": coords[0], "lat": coords[1], "utc": str(props.get("utc") or "")})
    return sorted(rows, key=lambda r: (r["utc"], r["file"]))


def near_ends(folder: str, start_m: float, end_m: float) -> List[str]:
    """Noms des photos prises a moins de `start_m` du depart ou `end_m` de l'arrivee."""
    rows = folder_positions(folder)
    now = datetime.now(timezone.utc)
    points = [GpsPoint(t=i, utc=now, lat=r["lat"], lon=r["lon"]) for i, r in enumerate(rows)]
    kept = {int(p.t) for p in trim_ends(points, start_m, end_m)}
    return [r["file"] for i, r in enumerate(rows) if i not in kept]


def remove_photos(folder: str, names: Sequence[str]) -> List[str]:
    """Ecarte ces photos de l'envoi. Retourne les noms effectivement deplaces."""
    target = os.path.join(folder, REMOVED_DIR)
    moved = []
    for name in names:
        source = os.path.join(folder, os.path.basename(name))
        if os.path.isfile(source):
            os.makedirs(target, exist_ok=True)
            os.replace(source, os.path.join(target, os.path.basename(name)))
            moved.append(os.path.basename(name))
    return moved


def removed_photos(folder: str) -> List[str]:
    target = os.path.join(folder, REMOVED_DIR)
    return [os.path.basename(p) for p in jpeg_files(target)] if os.path.isdir(target) else []


def restore_photos(folder: str, names: Optional[Sequence[str]] = None) -> List[str]:
    """Remet des photos retirees (toutes par defaut)."""
    restored = []
    for name in removed_photos(folder) if names is None else names:
        source = os.path.join(folder, REMOVED_DIR, os.path.basename(name))
        destination = os.path.join(folder, os.path.basename(name))
        if os.path.isfile(source) and not os.path.exists(destination):
            os.replace(source, destination)
            restored.append(os.path.basename(name))
    return restored


def sync_offset(points: Sequence[GpsPoint], photo_utc: datetime, lat: float, lon: float,
                current_ms: float = 0.0, max_dist: float = 50.0) -> float:
    """Decalage (ms) qui place la photo horodatee `photo_utc` a l'endroit (lat, lon) de la trace.

    `photo_utc` est l'heure ecrite dans la photo (decalage deja applique : `current_ms` ne change pas le resultat
    recherche, il sert a departager un passage aller et un passage retour). Leve ValueError si le point est loin.
    """
    here = GpsPoint(t=0.0, utc=photo_utc, lat=lat, lon=lon)
    near = [(haversine_m(here, p), p) for p in points]
    best = min((d for d, _ in near), default=None)
    if best is None or best > max_dist:
        raise ValueError("Le point désigné est à plus de %g m de la trace." % max_dist)
    # Un passage = des points voisins qui se suivent dans le temps ; dans chacun, seul le plus proche compte
    passes = []
    for d, p in sorted((c for c in near if c[0] <= best + 10.0), key=lambda c: c[1].utc):
        if passes and (p.utc - passes[-1][-1][1].utc).total_seconds() <= 30.0:
            passes[-1].append((d, p))
        else:
            passes.append([(d, p)])
    offsets = [(photo_utc - min(group, key=lambda c: c[0])[1].utc).total_seconds() * 1000.0 for group in passes]
    return round(min(offsets, key=lambda o: abs(o - current_ms)))
