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
import re
import statistics
from datetime import datetime, timezone
from fractions import Fraction
from typing import Dict, List, Optional, Sequence, Tuple

from . import gpmf, lens

FILE = "attitude.json"
TAG = "camera:attitude"  # memes angles que pers:pitch / pers:roll, avec leur provenance
# Degres. Essai du 30/12/2026 sur 28 images de jour, comparees aux verticales des images : 68 % des ecarts
# sous 1,8 degre en tangage et 0,9 en roulis.
SENSOR_UNCERTAINTY = 2.0
# Champs des photos d'autres cameras, dans l'ordre ou le serveur Panoramax les lit (memes signes).
XMP_FIELDS = (("Camera:Pitch", "GPano:PosePitchDegrees"), ("Camera:Roll", "GPano:PoseRollDegrees"))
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
        t = plan.t if plan.shot is None else plan.shot  # l'image ecrite, pas l'instant demande
        i = gpmf.nearest(times, t)
        if abs(times[i] - t) > 0.5:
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


def _xmp_value(head: str, names: tuple) -> Optional[float]:
    """Premier champ lisible, en attribut ou en element ; nombre ou fraction."""
    for name in names:
        m = re.search(r"""\b%s(?:\s*=\s*["']|>)\s*([^"'<]+)""" % name, head)
        if m:
            try:
                return float(Fraction(m.group(1).strip()))
            except (ValueError, ZeroDivisionError):
                pass
    return None


def of_photo(path: str) -> Optional[tuple]:
    """(tangage, roulis) deja ecrits dans le XMP de la photo, ou None s'il en manque un ou s'il est invraisemblable."""
    try:
        with open(path, "rb") as f:
            head = f.read(1 << 18).decode("latin-1")
    except OSError:
        return None
    start = head.find("<x:xmpmeta")
    if start < 0:
        return None
    end = head.find("</x:xmpmeta>", start)
    head = head[start:end if end > 0 else len(head)]
    found = []
    for names in XMP_FIELDS:
        value = _xmp_value(head, names)
        if value is None or not math.isfinite(value):
            return None
        value = round((value + 180.0) % 360.0 - 180.0, 3)  # certaines cameras ecrivent 348,5 pour -11,5
        if abs(value) > MAX_ANGLE:
            return None
        found.append(value)
    return found[0], found[1]


def _noted(files: List[str]) -> Dict[str, dict]:
    """Valeurs des capteurs qui portent bien sur ces photos (meme taille qu'a l'extraction)."""
    out, by_folder = {}, {}
    for path in files:
        folder, name = os.path.split(path)
        if folder not in by_folder:
            by_folder[folder] = _read(folder) or {}
        entry = by_folder[folder].get(name)
        try:
            if entry and entry.get("octets") == os.path.getsize(path):
                out[name] = {"pitch": float(entry["pitch"]), "roll": float(entry["roll"])}
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


def upload_fields(files: List[str]) -> Dict[str, Dict[str, str]]:
    """{nom: champs a joindre a l'envoi} : le serveur en tire pers:pitch et pers:roll.

    Seulement pour les valeurs des capteurs : celles que la photo porte deja, le serveur les lit lui-meme.
    """
    return {name: {PITCH_FIELD: "%.1f" % v["pitch"], ROLL_FIELD: "%.1f" % v["roll"]}
            for name, v in _noted(files).items()}


def tags(files: List[str]) -> Dict[str, list]:
    """{nom: [tag camera:attitude]}, d'apres les capteurs ou, a defaut, les champs de la photo."""
    noted, out = _noted(files), {}
    for path in files:
        name = os.path.basename(path)
        if name in noted:
            angles_, source = (noted[name]["pitch"], noted[name]["roll"]), "gopro"
        else:
            angles_, source = of_photo(path), "exif"
        if angles_ is None:
            continue
        value = {"v": 1, "tangage": round(angles_[0], 1), "roulis": round(angles_[1], 1), "source": source}
        if source == "gopro":
            value["incertitude"] = SENSOR_UNCERTAINTY
        out[name] = [{"key": TAG, "value": json.dumps(value, separators=(",", ":"))}]
    return out


def carry(src: str, dst: str, names: List[str]) -> None:
    """Suit les photos copiees dans un autre dossier (geotaguage) : la taille notee est celle de la copie."""
    noted = _noted([os.path.join(src, n) for n in names])
    values = {n: dict(v, octets=os.path.getsize(os.path.join(dst, n))) for n, v in noted.items()
              if os.path.isfile(os.path.join(dst, n))}
    if values:
        remember(dst, values, names)
