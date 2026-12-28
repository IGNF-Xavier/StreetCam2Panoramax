"""Modele de distorsion de l'objectif, envoye avec les photos pour qu'elles soient exploitables.

Une photo grand angle n'est pas l'image d'un stenope : sans le modele de l'objectif, une direction visee
sur la photo est fausse de plusieurs degres. Le modele est ecrit au format `panoramax-lens`, celui de
l'extension QGIS qgis_panoramax, et part avec chaque photo dans le tag `camera:distortion`.

Deux sources, dans cet ordre :

1. les reglages que la GoPro (HERO10 et suivantes) ecrit dans ses videos ;
2. a defaut, la base Lensfun (https://lensfun.github.io), pour quelques cameras d'action. Ses coefficients
   sont repris de data/db/actioncams.xml, base diffusee sous licence CC BY-SA 3.0, et convertis.
"""
from __future__ import annotations

import json
import math
import os
import struct
from typing import Dict, List, Optional

from .gpmf import _boxes, _child

TAG = "camera:distortion"
FILE = "lens.json"
FORMAT = "panoramax-lens"
RATIO_TOLERANCE = 0.02

FIELDS = {"W": "Large", "S": "SuperView", "L": "Linéaire", "H": "HyperView"}
CAMERA_SOURCE = "Réglages écrits par la caméra dans sa vidéo"
LENSFUN_SOURCE = ("Lensfun (https://lensfun.github.io), base sous licence CC BY-SA 3.0, "
                  "convertie en polynôme d'angle ; approximatif, surtout dans les coins")


# ---------------------------------------------------------------- video GoPro --

def _settings(data: bytes, values: dict) -> None:
    """Reglages GPMF (cle, type, taille, repetition) d'un bloc, sous-blocs compris."""
    position = 0
    while position + 8 <= len(data):
        key, kind, size, repeat = struct.unpack(">4scBH", data[position:position + 8])
        position += 8
        length = size * repeat
        payload = data[position:position + length]
        position += (length + 3) & ~3
        if key == b"\0\0\0\0":
            break
        name = key.decode("latin1")
        if kind == b"\0":
            _settings(payload, values)
        elif kind == b"c":
            values[name] = payload.decode("latin1").strip("\0")
        elif kind in (b"f", b"L"):
            values[name] = struct.unpack(">%d%s" % (length // 4, "f" if kind == b"f" else "I"),
                                         payload[:length // 4 * 4])


def read_settings(path: str) -> dict:
    """Les reglages de la camera : bloc moov/udta/GPMF d'un MP4 (vide si absent)."""
    try:
        with open(path, "rb") as f:
            span = (0, os.fstat(f.fileno()).st_size)
            for name in ("moov", "udta", "GPMF"):
                span = _child(f, span, name)
                if span is None:
                    return {}
            f.seek(span[0])
            data = f.read(min(span[1] - span[0], 1 << 20))
        values: dict = {}
        _settings(data, values)
        return values
    except (OSError, struct.error):
        return {}


def from_video(path: str) -> Optional[dict]:
    """Le modele ecrit par la camera dans la video, ou None."""
    values = read_settings(path)
    if not values.get("POLY") or not values.get("ZMPL"):
        return None
    camera = str(values.get("MINF", "GoPro")).replace("GoPro", "").strip()
    width, height = values.get("VRES") or (16, 9)
    field = str(values.get("VFOV", ""))
    coefficients = [round(c, 7) for c in values["POLY"]]
    while len(coefficients) > 2 and coefficients[-1] == 0:
        coefficients.pop()
    return {"format": FORMAT, "version": 1,
            "name": "GoPro %s, vidéo %dx%d, champ %s" % (camera, width, height, FIELDS.get(field, field or "inconnu")),
            "match": {"camera_model": [camera], "image_ratio": round(width / height, 4)},
            "model": "angle_polynomial", "coefficients": coefficients,
            "radius_scale": round(values["ZMPL"][0], 7), "source": CAMERA_SOURCE}


# -------------------------------------------------------------------- Lensfun --
# (marque, modele EXIF) -> projection, coefficient de recadrage, rapport, focale, modele, termes

LENSFUN = {
    ("gopro", "hd2"): ("fisheye", 6.4, 4 / 3, 2.5, "ptlens", (-0.07664, 0.21934, -0.10671)),
    ("gopro", "hero4 silver"): ("equisolid", 7.66, 4 / 3, 3.0, "ptlens", (0.03183, -0.11592, 0.0)),
    ("gopro", "hero4 black"): ("stereographic", 5.0, 4 / 3, 3.0, "poly3", (-0.03012,)),
    ("gopro", "hero5 black"): ("stereographic", 5.0, 4 / 3, 3.0, "poly3", (-0.03012,)),
    ("gopro", "hero10 black"): ("rectilinear", 5.5, 4 / 3, 2.7, "ptlens", (0.04608, -0.13007, -0.21816)),
    ("gitup", "git2"): ("equisolid", 5.57, 4 / 3, 3.0, "poly3", (0.01419,)),
}
# La HERO11 en est absente : son etalonnage (photo 8:7) donne des angles impossibles dans les coins.
#: Au-dela de cet angle au coin, l'extrapolation du polynome n'est plus credible.
WIDEST = math.radians(85)


def _angle(projection: str, radius: float) -> Optional[float]:
    if projection == "fisheye":
        return radius
    if projection == "rectilinear":
        return math.atan(radius)
    if projection == "stereographic":
        return 2 * math.atan(radius / 2)
    return 2 * math.asin(radius / 2) if radius <= 2 else None  # equisolid


def _undistorted(model: str, terms: tuple, radius: float) -> Optional[float]:
    """Rayon corrige u tel que P(u) = rayon observe (unite : demi petit cote)."""
    def distort(u: float) -> float:
        if model == "poly3":
            return u * (1 - terms[0] + terms[0] * u * u)
        a, b, c = terms
        return u * (((a * u + b) * u + c) * u + 1 - a - b - c)

    low, value = 0.0, 0.0
    for i in range(1, 801):  # on avance tant que P croit : au-dela le modele n'a plus de sens
        u = i * 0.005
        next_value = distort(u)
        if next_value <= value:
            return None
        if next_value >= radius:
            high = u
            for _ in range(40):
                middle = (low + high) / 2
                low, high = (middle, high) if distort(middle) < radius else (low, middle)
            return low
        low, value = u, next_value
    return None


def _solve(matrix: List[list], vector: list) -> list:
    n = len(vector)
    rows = [row + [v] for row, v in zip(matrix, vector)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(rows[r][col]))
        rows[col], rows[pivot] = rows[pivot], rows[col]
        for r in range(n):
            if r != col:
                factor = rows[r][col] / rows[col][col]
                rows[r] = [a - factor * b for a, b in zip(rows[r], rows[col])]
    return [rows[i][n] / rows[i][i] for i in range(n)]


def from_lensfun(make: str, model: str, width: int, height: int,
                 focal: Optional[float] = None) -> Optional[dict]:
    """Modele tire de Lensfun, seulement pour une photo au rapport de l'etalonnage, ou None."""
    model = model.strip()
    name = model.lower()
    if name.startswith("gopro "):
        name = name[6:]
    entry = LENSFUN.get((make.strip().lower(), name))
    if not entry or not width or not height:
        return None
    projection, crop, ratio, nominal, kind, terms = entry
    if abs(width / height - ratio) > RATIO_TOLERANCE or (focal and abs(focal / nominal - 1) > 0.25):
        return None
    half_side = math.hypot(36, 24) / crop / math.hypot(ratio, 1) / 2  # mm
    corner = math.hypot(ratio, 1)  # demi diagonale, en demi petits cotes
    xs, angles = [], []
    for i in range(1, 51):
        x = i / 50
        u = _undistorted(kind, terms, x * corner)
        angle = None if u is None else _angle(projection, u * half_side / nominal)
        if angle is None or angle > WIDEST:
            return None
        xs.append(x)
        angles.append(angle)
    powers = range(1, 5)
    coefficients = _solve([[sum(x ** (p + q) for x in xs) for q in powers] for p in powers],
                          [sum(a * x ** p for x, a in zip(xs, angles)) for p in powers])
    return {"format": FORMAT, "version": 1, "name": "%s %s, photo (Lensfun)" % (make.strip(), model),
            "match": {"camera_model": [model], "image_ratio": round(width / height, 4)},
            "model": "angle_polynomial", "coefficients": [0.0] + [round(c, 7) for c in coefficients],
            "radius_scale": 1.0, "source": LENSFUN_SOURCE}


# ------------------------------------------------------- dossier d'images ------

def load(folder: str) -> dict:
    """{"lenses": [...], "pictures": {nom: indice}} ecrit a l'extraction."""
    try:
        with open(os.path.join(folder, FILE), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data.get("lenses"), list) and isinstance(data.get("pictures"), dict):
            return data
    except (OSError, ValueError, AttributeError):
        pass
    return {"lenses": [], "pictures": {}}


def remember(folder: str, lens: Optional[dict], names: List[str]) -> None:
    """Note le modele des images `names` tirees d'une video (les autres images sont gardees)."""
    data = load(folder)
    for name in names:
        data["pictures"].pop(name, None)
    if lens:
        if lens not in data["lenses"]:
            data["lenses"].append(lens)
        data["pictures"].update({name: data["lenses"].index(lens) for name in names})
    path = os.path.join(folder, FILE)
    if data["pictures"]:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    elif os.path.exists(path):
        os.remove(path)


def of_pictures(files: List[str]) -> Dict[str, dict]:
    """Le modele de chaque photo qui en a un : {nom: modele}."""
    from PIL import Image

    found: Dict[str, dict] = {}
    folders: Dict[str, dict] = {}
    for path in files:
        folder, name = os.path.split(path)
        data = folders.setdefault(folder, load(folder))
        try:
            with Image.open(path) as im:
                width, height = im.size
                exif = im.getexif()
                make, model = str(exif.get(0x010F, "")), str(exif.get(0x0110, ""))
                focal = exif.get_ifd(0x8769).get(0x920A)
            focal = float(focal) if focal else None
        except (OSError, ValueError, TypeError, ZeroDivisionError):
            continue
        model = model.strip("\0 ")
        index = data["pictures"].get(name)
        lens = None
        if isinstance(index, int) and 0 <= index < len(data["lenses"]):
            lens = data["lenses"][index]
            ratio = lens.get("match", {}).get("image_ratio")
            if ratio and abs(width / height - ratio) > RATIO_TOLERANCE:
                lens = None
        else:
            lens = from_lensfun(make.strip("\0 "), model, width, height, focal)
        if lens:
            found[name] = lens
    return found


def tags(files: List[str]) -> Dict[str, list]:
    """Le tag a envoyer avec chaque photo : {nom: [{"key", "value"}]}."""
    return {name: [{"key": TAG, "value": json.dumps(lens, ensure_ascii=False, separators=(",", ":"))}]
            for name, lens in of_pictures(files).items()}


def summary(files: List[str]) -> str:
    """Les objectifs reconnus, pour le dire avant l'envoi ("" si aucun)."""
    found = of_pictures(files)
    names = sorted({lens["name"] for lens in found.values()})
    if not names:
        return ""
    partial = "" if len(found) == len(files) else " (%d photos sur %d)" % (len(found), len(files))
    return " ; ".join(names) + partial
