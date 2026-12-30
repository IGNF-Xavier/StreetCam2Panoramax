"""Modele de distorsion de l'objectif, envoye avec les photos pour qu'elles soient exploitables.

Une photo grand angle n'est pas l'image d'un stenope : sans le modele de l'objectif, une direction visee
sur la photo est fausse de plusieurs degres. Le modele est ecrit au format JSON des cameras d'OpenSfM
(`cameras.json`, aussi lu par OpenDroneMap) et part avec chaque photo dans le tag `camera:distortion`.

Une image etiree (SuperView, HyperView d'une GoPro, ou autre) n'entre dans aucune de ces projections. Elle porte
a la place le tag `camera:warp` : un polynome qui defait l'etirement, suivi de la camera OpenSfM de l'image non
etiree. Le format ne depend pas de l'appareil. Dans un dossier d'images il est note dans `warp.json`, a part de
`cameras.json` qu'OpenSfM ne saurait pas lire sinon.

    x = u / width - 0.5, y = v / height - 0.5             (u, v : pixel depuis le coin haut gauche)
    x' = somme c * x^i * y^j (liste "x"), y' de meme (liste "y")
    u' = (x' + 0.5) * camera.width, v' = (y' + 0.5) * camera.height, puis le modele "camera"

Sources, dans cet ordre :

1. l'objectif choisi par l'utilisateur (un fichier `cameras.json`) ;
2. les reglages que la GoPro (HERO10 et suivantes) ecrit dans ses videos ou ses photos ;
3. les objectifs deja importes, pour les photos du meme appareil ;
4. a defaut, les modeles `lensfun_cameras.json`, tires de la base Lensfun (CC BY-SA 3.0).

La reserve proposee au choix contient en plus les modeles marques `manual` : le 16:9 obtenu en recadrant les modeles
Lensfun (approximatif) et `gopro_cameras.json` (reglages d'une HERO11 Black, champ Large). Ils ne sont jamais
appliques d'office, le champ de prise de vue d'une photo sans reglages etant inconnu.
"""
from __future__ import annotations

import json
import math
import os
import re
import struct
from typing import Dict, List, Optional

from .auth import default_config_dir
from .gpmf import _boxes, _child

TAG = "camera:distortion"
FILE = "cameras.json"
WARP_TAG = "camera:warp"
WARP_FILE = "warp.json"
WARPED_FIELDS = {"S": "SuperView", "H": "HyperView", "X": "Max SuperView"}
BUNDLED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lensfun_cameras.json")
GOPRO = os.path.join(os.path.dirname(BUNDLED), "gopro_cameras.json")
RATIO_TOLERANCE = 0.02
# Regles communes avec Panoramax2Vector, qui lit ces modeles : ce qu'il refuserait n'est pas envoye.
FOCAL_RANGE = (0.05, 20.0)  # fraction du plus grand cote
ROUNDTRIP = 0.005  # aller-retour pixel -> direction -> pixel, en fraction du plus grand cote
WARP_POWER = 9
WARP_TERMS = 40
MARGIN = 1.1  # une direction se dessine un peu au-dela du coin, pas plus loin
MAX_TAG = 2048  # limite des valeurs de tag du serveur
STRETCHED_NAMES = ("champ superview", "champ hyperview")
#: projections OpenSfM acceptees : parametres obligatoires, puis facultatifs
PROJECTIONS = {
    "perspective": (("focal",), ("k1", "k2")),
    "fisheye": (("focal",), ("k1", "k2")),
    "brown": (("focal_x", "focal_y"), ("c_x", "c_y", "k1", "k2", "p1", "p2", "k3")),
    "fisheye_opencv": (("focal_x", "focal_y"), ("c_x", "c_y", "k1", "k2", "k3", "k4")),
}
FIELDS = {"W": "Large", "S": "SuperView", "L": "Linéaire", "H": "HyperView"}
CAMERA_SOURCE = "Réglages écrits par la caméra dans sa vidéo"
PHOTO_SOURCE = "Réglages écrits par la caméra dans sa photo"
MEDIA = (".mp4", ".mov", ".360", ".jpg", ".jpeg")
#: d'ou vient l'objectif d'une photo
CHOSEN, VIDEO, PHOTO, LIBRARY, LENSFUN = "choisi", "vidéo", "photo", "importé", "Lensfun"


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


def fisheye_camera(samples: List[tuple], width: int, height: int) -> dict:
    """Camera `fisheye_opencv` ajustee sur des couples (angle en radians, rayon en pixels).

    r = f * angle * (1 + k1 angle^2 + k2 angle^4 + k3 angle^6 + k4 angle^8), f exprimee en OpenSfM par
    rapport au plus grand cote de l'image.
    """
    size = max(width, height)
    powers = (1, 3, 5, 7, 9)
    values = _solve([[sum(a ** (p + q) for a, _r in samples) for q in powers] for p in powers],
                    [sum(r / size * a ** p for a, r in samples) for p in powers])
    camera = {"projection_type": "fisheye_opencv", "width": width, "height": height,
              "focal_x": round(values[0], 8), "focal_y": round(values[0], 8), "c_x": 0.0, "c_y": 0.0}
    camera.update({"k%d" % i: round(v / values[0], 8) for i, v in enumerate(values[1:], 1)})
    return camera


def _warp(values: dict) -> str:
    """Le champ etire (SuperView, HyperView) annonce par les reglages de la camera, ou ""."""
    field = str(values.get("VFOV", ""))
    if field in WARPED_FIELDS:
        return WARPED_FIELDS[field]
    # MAPX/MAPY : polynomes d'etirement, reduits a 1 quand l'image n'est pas etiree
    return "image étirée" if any(len(values.get(key) or ()) > 1 for key in ("MAPX", "MAPY")) else ""


def video_warp(path: str) -> str:
    return _warp(read_settings(path))


def _warped_camera(camera: dict) -> bool:
    """Un modele tire des reglages d'une video SuperView / HyperView par une version anterieure : faux."""
    return ("camera" not in camera and camera.get("source") in (CAMERA_SOURCE, PHOTO_SOURCE)
            and str(camera.get("name", "")).endswith(tuple(WARPED_FIELDS.values())))


def from_video(path: str) -> Optional[dict]:
    """La camera (format OpenSfM) decrite par les reglages de la video, ou None."""
    values = read_settings(path)
    width, height = (int(v) for v in (values.get("VRES") or (1920, 1080)))
    return _gopro_camera(values, str(values.get("MINF", "")), width, height, "vidéo", CAMERA_SOURCE)


def read_photo_settings(path: str) -> dict:
    """Les reglages de la camera dans une photo JPEG : segment APP6 « GoPro » (vide si absent)."""
    values: dict = {}
    try:
        with open(path, "rb") as f:
            if f.read(2) != b"\xff\xd8":
                return {}
            while True:
                head = f.read(4)
                if len(head) < 4 or head[0] != 0xFF or head[1] == 0xDA:
                    return values
                length = struct.unpack(">H", head[2:])[0] - 2
                if head[1] != 0xE6:
                    f.seek(length, 1)
                    continue
                data = f.read(length)
                if data.startswith(b"GoPro\0"):
                    _settings(data[6:], values)
    except (OSError, struct.error, ValueError):
        return {}


def from_photo(path: str, model: str = "", size: Optional[tuple] = None) -> Optional[dict]:
    """La camera decrite par les reglages enregistres dans la photo, ou None."""
    values = read_photo_settings(path)
    if not values.get("POLY") or not values.get("ZMPL"):
        return None
    if not size:
        from PIL import Image

        with Image.open(path) as im:
            size, model = im.size, str(im.getexif().get(0x0110, ""))
    return _gopro_camera(values, str(values.get("MINF") or model), size[0], size[1], "photo", PHOTO_SOURCE)


def _gopro_camera(values: dict, model: str, width: int, height: int, medium: str, source: str) -> Optional[dict]:
    if not values.get("POLY") or not values.get("ZMPL"):
        return None
    if _warp(values):
        return _gopro_warp(values, model, width, height, medium, source)
    model = model.replace("GoPro", "").strip("\0 ")
    field = str(values.get("VFOV", ""))
    half_diagonal = math.hypot(width, height) / 2
    samples = []
    for i in range(1, 201):  # la camera donne l'angle en fonction de la distance au centre
        x = values["ZMPL"][0] * i / 200
        samples.append((sum(c * x ** p for p, c in enumerate(values["POLY"])), half_diagonal * i / 200))
    camera = fisheye_camera(samples, width, height)
    camera.update(make="GoPro", camera_model=model, source=source,
                  name="GoPro %s, %s %dx%d, champ %s" % (model, medium, width, height,
                                                        FIELDS.get(field, field or "inconnu")))
    return camera


def camera_id(camera: dict) -> str:
    """Cle d'une camera dans un cameras.json (ou d'une entree de warp.json)."""
    if "projection_type" not in camera:
        camera = dict(camera, projection_type="warp", width=camera.get("width"), height=camera.get("height"))
    return " ".join(str(v) for v in (camera.get("make", ""), camera.get("camera_model", ""), camera["width"] or camera.get("field"),
                                     camera["height"], camera["projection_type"]) if v).lower()


# --------------------------------------------- un modele redonne-t-il ses pixels ? --
# Coordonnees comptees depuis le centre de l'image, y vers le bas ; direction : x droite, y bas, z avant.

def _distort(camera: dict, x: float, y: float) -> tuple:
    """Gain radial et decalage tangentiel d'une camera perspective ou brown."""
    k1, k2, k3, p1, p2 = (float(camera.get(k, 0.0)) for k in ("k1", "k2", "k3", "p1", "p2"))
    if camera["projection_type"] != "brown":
        k3 = p1 = p2 = 0.0
    r2 = x * x + y * y
    return (1.0 + r2 * (k1 + r2 * (k2 + r2 * k3)),
            2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x),
            p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y)


def _radius(camera: dict, theta: float) -> float:
    """Rayon d'un fisheye a un angle de l'axe."""
    k1, k2, k3, k4 = (float(camera.get("k%d" % i, 0.0)) for i in range(1, 5))
    if camera["projection_type"] == "fisheye":
        k3 = k4 = 0.0
    t2 = theta * theta
    return theta * (1.0 + t2 * (k1 + t2 * (k2 + t2 * (k3 + t2 * k4))))


def _angle(camera: dict, radius: float) -> float:
    high = 0.0
    while high < 3.0 and _radius(camera, high + 0.02) > _radius(camera, high):
        high += 0.02
        if _radius(camera, high) >= radius:
            break
    low = 0.0
    for _ in range(50):
        middle = (low + high) / 2.0
        if _radius(camera, middle) < radius:
            low = middle
        else:
            high = middle
    return low


def _optics(camera: dict) -> tuple:
    focal = camera.get("focal")
    fx, fy = (focal, focal) if camera["projection_type"] in ("perspective", "fisheye") else (
        camera["focal_x"], camera["focal_y"])
    shift = camera["projection_type"] in ("brown", "fisheye_opencv")
    return fx, fy, camera.get("c_x", 0.0) if shift else 0.0, camera.get("c_y", 0.0) if shift else 0.0


def _ray(camera: dict, u: float, v: float) -> tuple:
    """Direction vue par le pixel (u, v) compte depuis le centre."""
    fx, fy, cx, cy = _optics(camera)
    size = max(int(camera["width"]), int(camera["height"]))
    x, y = (u / size - cx) / fx, (v / size - cy) / fy
    if camera["projection_type"].startswith("fisheye"):
        radius = math.hypot(x, y)
        if radius == 0.0:
            return 0.0, 0.0, 1.0
        theta = _angle(camera, radius)
        across = math.sin(theta) / radius
        return across * x, across * y, math.cos(theta)
    flat_x, flat_y = x, y
    for _ in range(40):
        gain, shift_x, shift_y = _distort(camera, flat_x, flat_y)
        if gain <= 0.05:
            break
        flat_x, flat_y = (x - shift_x) / gain, (y - shift_y) / gain
    norm = math.sqrt(flat_x * flat_x + flat_y * flat_y + 1.0)
    return flat_x / norm, flat_y / norm, 1.0 / norm


def _pixel(camera: dict, ray: tuple) -> Optional[tuple]:
    """Pixel montrant une direction, ou None quand l'image ne peut pas la montrer."""
    x, y, z = ray
    width, height = int(camera["width"]), int(camera["height"])
    across = math.hypot(x, y)
    theta = math.atan2(across, z)
    corner = _ray(camera, width / 2.0, -height / 2.0)
    if theta > min(MARGIN * math.atan2(math.hypot(corner[0], corner[1]), corner[2]), math.pi * 0.95):
        return None
    if camera["projection_type"].startswith("fisheye"):
        radius = _radius(camera, theta)
        seen_x = radius * x / across if across else 0.0
        seen_y = radius * y / across if across else 0.0
    else:
        if z <= 0.0:
            return None
        flat_x, flat_y = x / z, y / z
        gain, shift_x, shift_y = _distort(camera, flat_x, flat_y)
        seen_x, seen_y = flat_x * gain + shift_x, flat_y * gain + shift_y
    fx, fy, cx, cy = _optics(camera)
    size = max(width, height)
    return (seen_x * fx + cx) * size, (seen_y * fy + cy) * size


def _value(terms: list, x: float, y: float) -> float:
    return sum(c * x ** i * y ** j for i, j, c in terms)


def _stretched(entry: dict, wanted_x: float, wanted_y: float) -> Optional[tuple]:
    """Ou se trouve, dans l'image etiree, un point de l'image droite (Newton)."""
    x, y = wanted_x, wanted_y
    for _ in range(30):
        error_x = _value(entry["x"], x, y) - wanted_x
        error_y = _value(entry["y"], x, y) - wanted_y
        if abs(error_x) < 1e-9 and abs(error_y) < 1e-9:
            break
        (a, b), (c, d) = (
            (sum(k * i * x ** (i - 1) * y ** j for i, j, k in terms if i),
             sum(k * j * x ** i * y ** (j - 1) for i, j, k in terms if j))
            for terms in (entry["x"], entry["y"]))
        determinant = a * d - b * c
        if abs(determinant) < 1e-6:
            return None
        x -= (d * error_x - b * error_y) / determinant
        y -= (a * error_y - c * error_x) / determinant
        x, y = max(-0.7, min(0.7, x)), max(-0.7, min(0.7, y))  # le polynome ne veut plus rien dire au-dela
    else:
        return None
    return (x, y) if max(abs(x), abs(y)) <= 0.5 * MARGIN else None


def _returns(read, show, width: float, height: float, shares: tuple) -> bool:
    """Ce qui est lu a un pixel doit reapparaitre au meme endroit."""
    limit = ROUNDTRIP * max(width, height)
    try:
        for share in shares:
            for sign_x, sign_y in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                u, v = sign_x * share * width / 2.0, sign_y * share * height / 2.0
                back = show(read(u, v))
                if back is None or not math.hypot(back[0] - u, back[1] - v) <= limit:  # NaN compris
                    return False
    except (OverflowError, ValueError, ZeroDivisionError):
        return False
    return True


def _warp_returns(entry: dict) -> bool:
    camera, width, height = entry["camera"], int(entry["width"]), int(entry["height"])
    cw, ch = int(camera["width"]), int(camera["height"])

    def read(u, v):
        x, y = u / width, v / height
        return _ray(camera, _value(entry["x"], x, y) * cw, _value(entry["y"], x, y) * ch)

    def show(ray):
        offset = _pixel(camera, ray)
        found = offset and _stretched(entry, offset[0] / cw, offset[1] / ch)
        return found and (found[0] * width, found[1] * height)

    return _returns(read, show, width, height, (0.5, 0.95))


# ------------------------------------------------------------- fichiers JSON --

def check(camera: dict) -> dict:
    """Verifie une camera OpenSfM. Leve ValueError avec la raison."""
    if not isinstance(camera, dict):
        raise ValueError("une caméra doit être un objet JSON")
    if "camera" in camera:
        return _check_warp(camera)
    projection = camera.get("projection_type", "perspective")
    if projection not in PROJECTIONS:
        raise ValueError("projection « %s » non prise en charge (%s)" % (projection, ", ".join(PROJECTIONS)))
    required, optional = PROJECTIONS[projection]
    for key in ("width", "height") + required + tuple(k for k in optional if k in camera):
        value = camera.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("« %s » manquant ou non numérique" % key)
        if key in ("width", "height") + required and value <= 0:
            raise ValueError("« %s » doit être positif" % key)
    checked = dict(camera, projection_type=projection)
    if not all(FOCAL_RANGE[0] <= camera[key] <= FOCAL_RANGE[1] for key in required):
        raise ValueError("la focale doit être une fraction du plus grand côté (de %g à %g), pas des pixels" % FOCAL_RANGE)
    if int(camera["width"]) < 1 or int(camera["height"]) < 1 or not _returns(
            lambda u, v: _ray(checked, u, v), lambda ray: _pixel(checked, ray),
            int(camera["width"]), int(camera["height"]), (0.5, 1.0)):
        raise ValueError("la distorsion ne se relit pas jusqu'aux coins")
    return checked


def _number(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _check_warp(entry: dict) -> dict:
    if entry.get("type", "polynomial") != "polynomial":
        raise ValueError("étirement « %s » non pris en charge (polynomial)" % entry.get("type"))
    for key in ("width", "height"):
        if not _number(entry.get(key)) or entry[key] <= 0:
            raise ValueError("« %s » doit être un nombre positif" % key)
    for key in ("x", "y"):
        terms = entry.get(key)
        if not (isinstance(terms, list) and 0 < len(terms) <= WARP_TERMS and all(
                isinstance(t, list) and len(t) == 3 and all(_number(v) for v in t)
                and all(type(v) is int and 0 <= v <= WARP_POWER for v in t[:2]) for t in terms)):
            raise ValueError("« %s » doit être une liste de %d termes au plus [puissance de x, puissance de y, "
                             "coefficient], puissances de 0 à %d" % (key, WARP_TERMS, WARP_POWER))
    checked = dict(entry, type="polynomial", camera=check(entry["camera"]))
    if int(entry["width"]) < 1 or int(entry["height"]) < 1 or not _warp_returns(checked):
        raise ValueError("l'étirement ne se relit pas jusqu'aux coins")
    return checked


def load_cameras(path: str) -> Dict[str, dict]:
    """Les cameras d'un cameras.json (OpenSfM / OpenDroneMap). Leve ValueError s'il est inutilisable."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not data:
            raise ValueError("le fichier ne contient pas de caméra")
        if "projection_type" in data or "camera" in data:  # une seule camera, sans son identifiant
            data = {os.path.splitext(os.path.basename(path))[0]: data}
        cameras = {}
        for key, camera in data.items():
            try:
                cameras[key] = check(camera)
            except ValueError as e:
                raise ValueError("caméra « %s » : %s" % (key, e))
        kept = {key: camera for key, camera in cameras.items() if not _warped_camera(camera)}
        if not kept:
            raise ValueError("modèle SuperView / HyperView écrit par une version antérieure, il est faux")
        return kept
    except (OSError, ValueError) as e:
        raise ValueError("Modèle d'objectif illisible (%s) : %s" % (os.path.basename(path), e))


def _terms(names: str, coefficients: tuple, axis: str) -> Optional[list]:
    """Les termes [i, j, c] (c * x^i * y^j) nommes par MXCF / MYCF : "x1", "x3", "y1x2", "yx4"..."""
    other = "y" if axis == "x" else "x"
    found = re.findall(r"%s\d*(?:%s\d*)?" % (axis, other), names)
    if not found or len(found) != len(coefficients):
        return None
    terms = []
    for name, value in zip(found, coefficients):
        powers = {letter: int(power or 1) for letter, power in re.findall(r"([xy])(\d*)", name)}
        terms.append([powers.get("x", 0), powers.get("y", 0), round(value, 8)])
    return terms


def _gopro_warp(values: dict, model: str, width: int, height: int, medium: str, source: str) -> Optional[dict]:
    """L'entree `camera:warp` d'une GoPro : MAPX / MAPY, puis l'objectif de l'image non etiree (POLY, ARUW)."""
    x = _terms(str(values.get("MXCF", "")), values.get("MAPX") or (), "x")
    y = _terms(str(values.get("MYCF", "")), values.get("MAPY") or (), "y")
    aspect = (values.get("ARUW") or (0,))[0]
    if not x or not y or not aspect:
        return None
    straight = dict(values, VFOV="W", MAPX=(1.0,), MAPY=(1.0,))
    camera = _gopro_camera(straight, model, round(height * aspect), height, medium, source)
    for key in ("make", "camera_model", "source", "name"):
        camera.pop(key)
    model = model.replace("GoPro", "").strip("\0 ")
    field = _warp(values)
    return {"type": "polynomial", "width": width, "height": height, "x": x, "y": y, "camera": camera,
            "make": "GoPro", "camera_model": model, "field": field, "source": source,
            "name": "GoPro %s, %s %dx%d, champ %s" % (model, medium, width, height, field)}


def is_warp(entry: dict) -> bool:
    """Entree de `warp.json` : un etirement et sa camera, ou le seul nom du champ faute de reglages."""
    return "camera" in entry or set(entry) - {"images"} == {"field"}


def fits(camera: dict, width: int, height: int) -> bool:
    """Un modele ne vaut que pour les photos de memes proportions."""
    return abs(width / height - camera["width"] / camera["height"]) <= RATIO_TOLERANCE


def label(camera: dict) -> str:
    return camera.get("name") or "%s (%s)" % (camera.get("camera_model") or "caméra importée",
                                              camera.get("projection_type", WARP_TAG))


# ---------------------------------------------------- objectifs en reserve -----

def format_of(width: int, height: int) -> str:
    """Les proportions d'une image : "16:9", "4:3"..."""
    for text in ("16:9", "4:3", "8:7", "3:2", "1:1", "2:1", "9:16", "3:4"):
        w, h = (int(v) for v in text.split(":"))
        if abs(width / height - w / h) <= RATIO_TOLERANCE:
            return text
    return "%dx%d" % (width, height)


def library_dir() -> str:
    """Les objectifs importes, gardes d'un envoi a l'autre : un cameras.json par objectif."""
    return os.path.join(default_config_dir(), "objectifs")


def _slug(text: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in text.lower()).strip("_")[:80] or "objectif"


def _store(folder: str, key: str, camera: dict) -> str:
    """Ecrit la camera dans `folder`, sans doublon ni ecrasement. Retourne le fichier."""
    os.makedirs(folder, exist_ok=True)
    stem, n = _slug(key), 2
    path = os.path.join(folder, stem + ".json")
    while os.path.exists(path):
        try:
            if list(load_cameras(path).values()) == [camera]:
                return path
        except ValueError:
            pass
        path, n = os.path.join(folder, "%s_%d.json" % (stem, n)), n + 1
    with open(path, "w", encoding="utf-8") as f:
        json.dump({key: camera}, f, ensure_ascii=False, indent=1)
    return path


def import_lens(path: str) -> List[str]:
    """Ajoute aux objectifs en reserve ceux d'un cameras.json, ou celui d'une video ou d'une photo GoPro.

    Retourne les fichiers crees (ou deja presents). Leve ValueError avec la raison.
    """
    if path.lower().endswith(MEDIA):
        video = not path.lower().endswith((".jpg", ".jpeg"))
        try:
            camera = from_video(path) if video else from_photo(path)
        except OSError as e:
            raise ValueError("Fichier illisible : %s" % e)
        if not camera:
            raise ValueError("Ce fichier ne contient pas les réglages de l'objectif (GoPro HERO10 et suivantes, "
                             "fichier d'origine de la caméra).")
        cameras = {camera["name"]: camera}
    else:
        cameras = {key: {k: v for k, v in c.items() if k != "images"} for key, c in load_cameras(path).items()}
    return [_store(library_dir(), key, camera) for key, camera in cameras.items()]


def library() -> List[tuple]:
    """Les objectifs importes : [(fichier, camera)]."""
    folder, found = library_dir(), []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".json"):
            try:
                cameras = load_cameras(os.path.join(folder, name))
            except ValueError:
                continue
            found += [(os.path.join(folder, name), camera) for camera in cameras.values()]
    return found


def library_rejected() -> List[str]:
    """Les objectifs importes qui ne sont plus proposes, avec la raison."""
    folder, out = library_dir(), []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".json"):
            try:
                load_cameras(os.path.join(folder, name))
            except ValueError as e:
                out.append(str(e))
    return out


def stock() -> List[dict]:
    """Les objectifs proposes au choix : les importes puis ceux tires de Lensfun."""
    bundled = [(GOPRO, VIDEO), (BUNDLED, LENSFUN)]
    return ([{"origin": LIBRARY, "file": path, "key": "", "camera": camera} for path, camera in library()]
            + [{"origin": origin, "file": "", "key": key, "camera": camera}
               for source, origin in bundled for key, camera in load_cameras(source).items()])


def as_file(entry: dict) -> str:
    """Le cameras.json d'un objectif de `stock()`, a donner comme `lens_file`."""
    return entry["file"] or _store(os.path.join(library_dir(), LENSFUN.lower()), entry["key"], entry["camera"])


def forget(path: str) -> None:
    """Retire un objectif importe."""
    if os.path.dirname(os.path.abspath(path)) == os.path.abspath(library_dir()):
        os.remove(path)


def pick(cameras: Dict[str, dict], model: str, width: int, height: int, chosen: bool = False) -> Optional[dict]:
    """La camera qui convient a une photo : memes proportions, et meme modele d'appareil.

    `chosen` : fichier choisi par l'utilisateur, dont l'unique camera est retenue meme sans nom de modele.
    """
    fitting = {key: c for key, c in cameras.items() if fits(c, width, height)}
    name = model.strip().lower()
    if name:
        for key, camera in fitting.items():
            known = str(camera.get("camera_model", "")).lower()
            if (known and name in (known, "gopro " + known)) or (not known and name in key.lower()):
                return camera
    return next(iter(fitting.values())) if chosen and len(cameras) == 1 and fitting else None


def _read_folder(folder: str, file: str = FILE) -> dict:
    try:
        with open(os.path.join(folder, file), encoding="utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: str, data: dict) -> None:
    if data:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    elif os.path.exists(path):
        os.remove(path)


def remember(folder: str, camera: Optional[dict], names: List[str]) -> None:
    """Note la camera (cameras.json) ou l'etirement (warp.json) des images `names` tirees d'une video.

    La liste des images est le champ `images` ; les entrees sans ce champ ne sont pas touchees.
    """
    target = WARP_FILE if camera and is_warp(camera) else FILE
    for file in (FILE, WARP_FILE):
        path = os.path.join(folder, file)
        data = _read_folder(folder, file)
        if not data and os.path.exists(path):
            continue  # fichier illisible : ce n'est pas le notre, on le laisse
        for key, entry in list(data.items()):
            if isinstance(entry, dict) and "images" in entry:
                entry["images"] = [n for n in entry["images"] if n not in names]
                if not entry["images"]:
                    del data[key]
        if camera and file == target:
            key, n = camera_id(camera), 2
            while key in data and {k: v for k, v in data[key].items() if k != "images"} != camera:
                key, n = "%s %d" % (camera_id(camera), n), n + 1
            entry = data.setdefault(key, dict(camera, images=[]))
            entry["images"] = entry.get("images", []) + list(names)
        _write(path, data)


def carry(source: str, destination: str, names: List[str]) -> None:
    """Reporte les objectifs des images `names` d'un dossier vers les copies d'un autre."""
    for file in (FILE, WARP_FILE):
        for entry in _read_folder(source, file).values():
            if isinstance(entry, dict) and "images" in entry:
                copied = [n for n in entry["images"] if n in names]
                if copied:
                    remember(destination, {k: v for k, v in entry.items() if k != "images"}, copied)


def _listing(data: dict, name: str) -> Optional[dict]:
    return next((e for e in data.values() if isinstance(e, dict) and name in e.get("images", [])), None)


def warped_pictures(files: List[str]) -> Dict[str, str]:
    """Les photos etirees : {nom: champ}."""
    found: Dict[str, str] = {}
    folders: Dict[str, tuple] = {}
    for path in files:
        folder, name = os.path.split(path)
        if folder not in folders:
            folders[folder] = (_read_folder(folder), _read_folder(folder, WARP_FILE))
        cameras, warps = folders[folder]
        entry, old = _listing(warps, name), _listing(cameras, name)
        if entry:
            field = entry.get("field") or "image étirée"
        elif old and _warped_camera(old):
            field = str(old["name"]).rsplit("champ ", 1)[-1]
        else:
            field = _warp(read_photo_settings(path))
        if field:
            found[name] = field
    return found


def _value_of(camera: dict) -> str:
    return json.dumps(camera, ensure_ascii=False, separators=(",", ":"))


def refusal(camera: dict) -> str:
    """Pourquoi ce modele ne part pas avec les photos ("" s'il part)."""
    try:
        check(camera)
    except ValueError as e:
        return str(e)
    if "camera" not in camera and str(camera.get("name", "")).lower().endswith(STRETCHED_NAMES):
        return "modèle d'une image étirée, faux sans son étirement"
    length = len(_value_of(camera))
    return "modèle trop long (%d caractères, %d au plus)" % (length, MAX_TAG) if length > MAX_TAG else ""


def describe_refused(refused: Dict[str, str]) -> str:
    """« la distorsion ne se relit pas... (3 photos) »."""
    reasons = list(refused.values())
    return " ; ".join("%s (%d photo%s)" % (r, reasons.count(r), "s" if reasons.count(r) > 1 else "")
                      for r in sorted(set(reasons)))


def detect(files: List[str], lens_file: Optional[str] = None,
           refused: Optional[Dict[str, str]] = None) -> Dict[str, tuple]:
    """La camera (ou l'etirement) de chaque photo qui en a une, et d'ou elle vient : {nom: (camera, origine)}.

    Un modele qui ne respecte pas les regles n'est pas retenu ; la raison est notee dans `refused` : {nom: raison}.
    """
    from PIL import Image

    refused = {} if refused is None else refused
    verdicts: Dict[str, str] = {}

    chosen = load_cameras(lens_file) if lens_file else {}
    imported = dict(library())
    # un etirement lu dans une GoPro ne vaut que pour les photos qu'on sait etirees dans ce champ
    plain = {k: c for k, c in imported.items() if "camera" not in c or not c.get("field")}
    stretched = {k: c for k, c in imported.items() if "camera" in c}
    bundled = {k: c for k, c in load_cameras(BUNDLED).items() if not c.get("manual")}
    warped = warped_pictures(files)
    found: Dict[str, tuple] = {}
    folders: Dict[tuple, dict] = {}
    for path in files:
        folder, name = os.path.split(path)
        file = WARP_FILE if name in warped else FILE
        if (folder, file) not in folders:
            folders[folder, file] = _read_folder(folder, file)
        try:
            with Image.open(path) as im:
                width, height = im.size
                model = str(im.getexif().get(0x0110, "")).strip("\0 ")
        except (OSError, ValueError):
            continue
        camera, origin = pick(chosen, model, width, height, chosen=True), CHOSEN
        if not camera:
            own = _listing(folders[folder, file], name)
            if own:
                try:
                    camera, origin = pick({"": check(own)}, model, width, height, chosen=True), VIDEO
                except ValueError as e:
                    camera, refused[name] = None, "modèle noté dans le dossier : %s" % e
        if not camera:
            camera, origin = from_photo(path, model, (width, height)), PHOTO
        if not camera:
            if name in warped:  # ni modele d'un champ non etire, ni Lensfun
                wanted = {k: c for k, c in stretched.items() if c.get("field") in (None, warped[name])}
                camera, origin = pick(wanted, model, width, height), LIBRARY
            else:
                camera, origin = pick(plain, model, width, height), LIBRARY
                if not camera:
                    camera, origin = pick(bundled, model, width, height), LENSFUN
        if camera:  # parametres relatifs : on donne la taille reelle de la photo
            camera = dict({k: v for k, v in camera.items() if k != "images"}, width=width, height=height)
            key = _value_of(camera)
            if key not in verdicts:
                verdicts[key] = refusal(camera)
            if verdicts[key]:
                refused[name] = verdicts[key]
            else:
                found[name] = (camera, origin)
    return found


def of_pictures(files: List[str], lens_file: Optional[str] = None) -> Dict[str, dict]:
    """La camera de chaque photo qui en a une : {nom: camera}."""
    return {name: camera for name, (camera, _origin) in detect(files, lens_file).items()}


def tags(files: List[str], lens_file: Optional[str] = None,
         refused: Optional[Dict[str, str]] = None) -> Dict[str, list]:
    """Le tag a envoyer avec chaque photo : {nom: [{"key", "value"}]} ; les refus sont notes dans `refused`."""
    return {name: [{"key": WARP_TAG if "camera" in camera else TAG, "value": _value_of(camera)}]
            for name, (camera, _origin) in detect(files, lens_file, refused).items()}


def summary(files: List[str], lens_file: Optional[str] = None) -> str:
    """Les objectifs reconnus, pour le dire avant l'envoi ("" si aucun)."""
    return describe(detect(files, lens_file), len(files))


def describe(found: Dict[str, tuple], total: int) -> str:
    origins = {CHOSEN: "choisi", VIDEO: "lu dans la vidéo", PHOTO: "lu dans la photo", LIBRARY: "importé",
               LENSFUN: "Lensfun"}
    names = sorted({"%s [%s]" % (label(camera), origins[origin]) for camera, origin in found.values()})
    if not names:
        return ""
    partial = "" if len(found) == total else " (%d photos sur %d)" % (len(found), total)
    return " ; ".join(names) + partial
