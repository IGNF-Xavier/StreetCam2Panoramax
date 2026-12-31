"""Ce que la video dit de chaque photo : reglages, instant, precision de la position, rotation de la camera.

Note a l'extraction dans `capture.json`, a cote des photos, puis joint a l'envoi (tags `camera:video`,
`capture:frame`, `position:accuracy`, `camera:motion` du contrat). Une valeur inconnue n'est pas ecrite.
"""
from __future__ import annotations

import json
import math
import os
import struct
from typing import Dict, List, Optional, Sequence, Tuple

from . import attitude, calibration, gpmf, lens
from .geometry import calibration_tags

FILE = "capture.json"
KEYS = (calibration_tags.VIDEO, calibration_tags.FRAME, calibration_tags.ACCURACY, calibration_tags.MOTION)
#: le serveur en deduit la precision d'une position : 3 fois le DOP
ERROR_PER_DOP = 3.0
#: du repere brut du gyroscope (HERO11) a celui de la camera : droite, bas, avant (l'axe optique est le dernier)
ROLL_AXIS = 2
#: une rotation autour de l'axe optique deplace les pixels a la distance du centre : prise au quart de la largeur
ROLL_RADIUS = 0.26
MIN_WINDOW_S = 0.01  # quelques mesures du gyroscope, meme quand la pose est tres courte


def video_settings(video: str, info: dict) -> Optional[dict]:
    """Le contenu de camera:video ; None si la video ne dit ni ses dimensions ni sa cadence."""
    width, height, fps = info.get("width"), info.get("height"), info.get("fps")
    if not (width and height and fps):
        return None
    found = {"v": 1, "largeur": int(width), "hauteur": int(height), "ips": round(float(fps), 3)}
    settings = lens.read_settings(video)
    field = lens.FIELDS.get(str(settings.get("VFOV", "")).strip("\0 "))
    if field:
        found["champ"] = field
    electronic, smooth = (str(settings.get(k, "")).strip("\0 ") for k in ("EISE", "HSGT"))
    if electronic == "N":
        found["stabilisation"] = "non"
    elif smooth and smooth.upper() != "OFF":
        found["stabilisation"] = smooth
    else:
        found["stabilisation"] = "oui" if electronic == "Y" else ""
    readout = settings.get("SROT")
    if isinstance(readout, tuple) and readout and 0.0 < readout[0] <= 200.0:
        found["lecture_ms"] = round(float(readout[0]), 3)
    return found


def accuracy(dop: Optional[float], fix: Optional[int] = None) -> Optional[dict]:
    """Le contenu de position:accuracy d'apres le GPS ; None sans fixe ou sans DOP."""
    if not dop or (fix is not None and fix < 2):
        return None
    meters = round(ERROR_PER_DOP * dop, 2)
    if not (0.01 <= meters <= 100.0 and dop <= 100.0):
        return None
    found = {"v": 1, "dop": round(float(dop), 2), "h_m": meters, "origine": "gps"}
    if fix in calibration_tags.FIXES:
        found["fixe"] = int(fix)
    return found


def rotation(times: Sequence[float], rates: Sequence[Sequence[float]], t: float, exposure: float,
             focal_px: float, width: int) -> Optional[dict]:
    """Le contenu de camera:motion a l'instant `t` : rotation pendant la pose et deplacement qu'elle cause."""
    half = max(exposure, MIN_WINDOW_S) / 2.0
    first = gpmf.nearest(times, t - half)
    window = [rates[i] for i in range(first, len(times)) if times[i] <= t + half and times[i] >= t - half]
    if not window or not exposure or not focal_px:
        return None
    mean = [sum(sample[axis] for sample in window) / len(window) for axis in range(3)]
    turn = math.sqrt(sum(v * v for v in mean))
    across = math.sqrt(turn * turn - mean[ROLL_AXIS] ** 2)
    blur = exposure * math.hypot(focal_px * across, ROLL_RADIUS * width * mean[ROLL_AXIS])
    dps = math.degrees(turn)
    if not (dps <= 2000.0 and blur <= 1000.0):
        return None
    return {"v": 1, "rotation_dps": round(dps, 1), "flou_px": round(blur, 1)}


def _focal(video: str) -> Tuple[float, int]:
    """(focale en pixels, largeur) des photos tirees de cette video ; (0, 0) sans modele d'objectif simple."""
    camera = lens.from_video(video) or {}
    width = camera.get("width") or 0
    focal = camera.get("focal_x") or camera.get("focal") or 0.0
    return focal * max(width, camera.get("height") or 0), width


def of_video(video: str, frames: Sequence[tuple], info: dict) -> Dict[str, dict]:
    """{nom: {cle: contenu}} des images tirees d'une video : `frames` = [(FramePlan, chemin)]."""
    settings = video_settings(video, info)
    try:
        if not attitude.supported(video):  # les axes du gyroscope ne sont verifies que sur ces cameras
            raise ValueError
        times, rates = gpmf.read_gyroscope(video)
        exposure = gpmf.read_exposure(video)["SHUT"]
    except (gpmf.TelemetryError, OSError, struct.error, IndexError, TypeError, ValueError):
        times, rates, exposure = [], [], ([], [])
    focal, width = _focal(video) if times else (0.0, 0)
    found = {}
    for plan, path in frames:
        t = plan.t if plan.shot is None else plan.shot
        values = {}
        if settings:
            values[calibration_tags.VIDEO] = settings
        values[calibration_tags.FRAME] = {"v": 1, "video": os.path.basename(video), "t": round(max(t, 0.0), 3)}
        precision = accuracy(plan.point.dop, plan.point.fix)
        if precision:
            values[calibration_tags.ACCURACY] = precision
        if times and exposure[0]:
            motion = rotation(times, rates, t, exposure[1][gpmf.nearest(exposure[0], t)], focal, width)
            if motion:
                values[calibration_tags.MOTION] = motion
        found[os.path.basename(path)] = dict(values, octets=os.path.getsize(path))
    return found


def _read(folder: str) -> Optional[dict]:
    """Le contenu de capture.json ; {} s'il n'existe pas, None s'il est illisible."""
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
    """Note les valeurs des images `names` et oublie celles que ces noms portaient."""
    data = _read(folder)
    if data is None:
        return  # fichier illisible : ce n'est pas le notre, on le laisse
    for name in names:
        data.pop(name, None)
    data.update(values)
    path = os.path.join(folder, FILE)
    if data:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    elif os.path.exists(path):
        os.remove(path)


def of_files(files: List[str]) -> Dict[str, dict]:
    """{nom: {cle: contenu}} des valeurs qui portent bien sur ces photos."""
    out, folders = {}, {}
    for path in files:
        folder, name = os.path.split(path)
        if folder not in folders:
            folders[folder] = _read(folder) or {}
        entry = folders[folder].get(name)
        if entry and os.path.isfile(path) and entry.get("octets") == os.path.getsize(path):
            out[name] = {key: entry[key] for key in KEYS if key in entry}
    return out


def _exif_dop(path: str) -> Optional[float]:
    try:
        from PIL import Image

        with Image.open(path) as im:
            value = im.getexif().get_ifd(0x8825).get(11)
        return float(value) if value else None
    except (ImportError, OSError, TypeError, ValueError, ZeroDivisionError):
        return None


def tags(files: List[str], folder: str) -> Dict[str, list]:
    """{nom: tags a joindre}. Apres un recalage, la precision annoncee est celle qu'il atteint, si elle se mesure."""
    noted, shifted = of_files(files), calibration.of_files(files)
    fixed = calibration.fixed_accuracy(folder) if files else None
    out = {}
    for path in files:
        name = os.path.basename(path)
        values = dict(noted.get(name, {}))
        precision = values.get(calibration_tags.ACCURACY) or accuracy(_exif_dop(path))
        if fixed and calibration.SHIFT in shifted.get(name, {}):
            precision = dict(precision or {"v": 1}, h_m=fixed["h_m"], residu_m=fixed["residu_m"], origine="recalage")
        if precision:
            values[calibration_tags.ACCURACY] = precision
        if values:
            out[name] = [{"key": key, "value": calibration_tags.written(content)} for key, content in values.items()]
    return out


def carry(src: str, dst: str, names: List[str]) -> None:
    """Suit les photos copiees (geotaguage). La precision, liee a l'ancienne position, ne suit pas."""
    values = {}
    for name, entry in of_files([os.path.join(src, n) for n in names]).items():
        copy = os.path.join(dst, name)
        entry.pop(calibration_tags.ACCURACY, None)
        if entry and os.path.isfile(copy):
            values[name] = dict(entry, octets=os.path.getsize(copy))
    if values:
        remember(dst, values, list(values))
