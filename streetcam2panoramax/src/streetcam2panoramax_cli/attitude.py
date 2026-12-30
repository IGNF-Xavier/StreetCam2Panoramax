"""Inclinaison de chaque photo (tangage, roulis), lue dans les capteurs de la camera.

Elle est notee a l'extraction dans `attitude.json`, a cote des photos, puis jointe a l'envoi : le serveur
l'ecrit dans sa copie de la photo et la publie (`pers:pitch`, `pers:roll`). Les photos locales ne sont pas
modifiees. Mieux vaut pas de valeur qu'une valeur fausse : rien n'est note de nuit, pour une autre camera,
ou quand le tangage s'ecarte nettement du reste de la video.

Conventions : tangage positif quand la camera vise vers le haut, roulis positif quand son cote droit descend.
"""
from __future__ import annotations

import json
import math
import os
import statistics
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence, Tuple

from . import gpmf, lens

FILE = "attitude.json"
PITCH_FIELD = "override_Xmp.GPano.PosePitchDegrees"
ROLL_FIELD = "override_Xmp.GPano.PoseRollDegrees"
#: cameras dont le repere des capteurs a ete verifie sur les images
CAMERAS = ("HERO11 Black",)
MAX_ANGLE = 45.0  # au-dela, la camera n'est pas en prise de vue
MAX_DEPARTURE = 8.0  # ecart de tangage au reste de la video


def angles(grav: Sequence[float], iori: Sequence[float]) -> Tuple[float, float]:
    """(tangage, roulis) en degres. `grav` : vertical descendant ; `iori` : rotation (w, x, y, z) de l'image."""
    w, x, y, z = iori
    n = math.sqrt(w * w + x * x + y * y + z * z)
    w, x, y, z = w / n, x / n, y / n, z / n
    a, b, c = grav
    tx, ty, tz = 2 * (y * c - z * b), 2 * (z * a - x * c), 2 * (x * b - y * a)
    gx = a + w * tx + y * tz - z * ty  # droite
    gy = b + w * ty + z * tx - x * tz  # bas
    gz = c + w * tz + x * ty - y * tx  # avant
    norm = math.sqrt(gx * gx + gy * gy + gz * gz)
    return math.degrees(math.asin(max(-1.0, min(1.0, -gz / norm)))), math.degrees(math.atan2(gx, gy))


def sun_elevation(when: datetime, lat: float, lon: float) -> float:
    """Hauteur du soleil en degres, a un degre pres."""
    days = (when - datetime(2000, 1, 1, 12, tzinfo=timezone.utc)).total_seconds() / 86400.0
    anomaly = math.radians(357.529 + 0.98560028 * days)
    longitude = math.radians(280.459 + 0.98564736 * days + 1.915 * math.sin(anomaly) + 0.020 * math.sin(2 * anomaly))
    tilt = math.radians(23.439)
    ascension = math.atan2(math.cos(tilt) * math.sin(longitude), math.cos(longitude))
    declination = math.asin(math.sin(tilt) * math.sin(longitude))
    hour = math.radians((280.4606 + 360.98564737 * days + lon) % 360.0) - ascension
    phi = math.radians(lat)
    return math.degrees(math.asin(math.sin(phi) * math.sin(declination)
                                  + math.cos(phi) * math.cos(declination) * math.cos(hour)))


def supported(video: str) -> bool:
    """Camera verifiee, tenue a l'endroit."""
    settings = lens.read_settings(video)
    model = str(settings.get("MINF", "")).strip("\0 ")
    return model in CAMERAS and str(settings.get("OREN", "")).strip("\0 ") == "U"


def of_video(video: str, frames: Sequence[tuple]) -> Tuple[Dict[str, dict], int]:
    """Inclinaison des images tirees d'une video : `frames` = [(FramePlan, chemin)].

    Retourne ({nom: {"pitch", "roll", "octets"}}, nombre de photos laissees sans valeur).
    """
    if not frames or not supported(video):
        return {}, len(frames)
    samples = gpmf.read_orientation(video)
    if not samples:
        return {}, len(frames)
    times = [s[0] for s in samples]
    found = []
    for plan, path in frames:
        point = plan.point
        if sun_elevation(point.utc, point.lat, point.lon) <= 0:
            continue
        i = gpmf.nearest(times, plan.t)
        if abs(times[i] - plan.t) > 0.5:
            continue
        pitch, roll = angles(samples[i][1], samples[i][2])
        if abs(pitch) <= MAX_ANGLE and abs(roll) <= MAX_ANGLE:
            found.append((path, pitch, roll))
    if not found:
        return {}, len(frames)
    usual = statistics.median(p for _path, p, _roll in found)
    values = {os.path.basename(path): {"pitch": round(pitch, 1), "roll": round(roll, 1),
                                       "octets": os.path.getsize(path)}
              for path, pitch, roll in found if abs(pitch - usual) <= MAX_DEPARTURE}
    return values, len(frames) - len(values)


def _read(folder: str) -> Optional[dict]:
    """Le contenu d'attitude.json ; {} s'il n'existe pas, None s'il est illisible."""
    path = os.path.join(folder, FILE)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def remember(folder: str, values: Dict[str, dict], names: List[str]) -> None:
    """Note l'inclinaison des images `names` et oublie celle que ces noms portaient."""
    data = _read(folder)
    if data is None:
        return  # fichier illisible : ce n'est pas le notre, on le laisse
    for name in names:
        data.pop(name, None)
    data.update(values)
    path = os.path.join(folder, FILE)
    if data:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
    elif os.path.exists(path):
        os.remove(path)


def upload_fields(files: List[str]) -> Dict[str, Dict[str, str]]:
    """Les champs a joindre a l'envoi de chaque photo : {nom: {champ: valeur}}."""
    out: Dict[str, Dict[str, str]] = {}
    folders: Dict[str, dict] = {}
    for path in files:
        folder, name = os.path.split(path)
        if folder not in folders:
            folders[folder] = _read(folder) or {}
        entry = folders[folder].get(name)
        try:
            if entry and entry["octets"] == os.path.getsize(path):  # la photo notee, pas une homonyme
                out[name] = {PITCH_FIELD: "%.1f" % float(entry["pitch"]), ROLL_FIELD: "%.1f" % float(entry["roll"])}
        except (KeyError, TypeError, ValueError, OSError):
            continue
    return out
