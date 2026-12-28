"""Modele de distorsion de l'objectif, envoye avec les photos pour qu'elles soient exploitables.

Une photo grand angle n'est pas l'image d'un stenope : sans le modele de l'objectif, une direction visee
sur la photo est fausse de plusieurs degres. Le modele est ecrit au format JSON des cameras d'OpenSfM
(`cameras.json`, aussi lu par OpenDroneMap) et part avec chaque photo dans le tag `camera:distortion`.

Sources, dans cet ordre :

1. l'objectif choisi par l'utilisateur (un fichier `cameras.json`) ;
2. les reglages que la GoPro (HERO10 et suivantes) ecrit dans ses videos ou ses photos ;
3. les objectifs deja importes, pour les photos du meme appareil ;
4. a defaut, les modeles `lensfun_cameras.json`, tires de la base Lensfun (CC BY-SA 3.0).
"""
from __future__ import annotations

import json
import math
import os
import struct
from typing import Dict, List, Optional

from .auth import default_config_dir
from .gpmf import _boxes, _child

TAG = "camera:distortion"
FILE = "cameras.json"
BUNDLED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lensfun_cameras.json")
RATIO_TOLERANCE = 0.02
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
    """Cle d'une camera dans un cameras.json."""
    return " ".join(str(v) for v in (camera.get("make", ""), camera.get("camera_model", ""), camera["width"],
                                     camera["height"], camera["projection_type"]) if v).lower()


# ------------------------------------------------------------- fichiers JSON --

def check(camera: dict) -> dict:
    """Verifie une camera OpenSfM. Leve ValueError avec la raison."""
    if not isinstance(camera, dict):
        raise ValueError("une caméra doit être un objet JSON")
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
    return dict(camera, projection_type=projection)


def load_cameras(path: str) -> Dict[str, dict]:
    """Les cameras d'un cameras.json (OpenSfM / OpenDroneMap). Leve ValueError s'il est inutilisable."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not data:
            raise ValueError("le fichier ne contient pas de caméra")
        if "projection_type" in data:  # une seule camera, sans son identifiant
            data = {os.path.splitext(os.path.basename(path))[0]: data}
        return {key: check(camera) for key, camera in data.items()}
    except (OSError, ValueError) as e:
        raise ValueError("Modèle d'objectif illisible (%s) : %s" % (os.path.basename(path), e))


def fits(camera: dict, width: int, height: int) -> bool:
    """Un modele ne vaut que pour les photos de memes proportions."""
    return abs(width / height - camera["width"] / camera["height"]) <= RATIO_TOLERANCE


def label(camera: dict) -> str:
    return camera.get("name") or "%s (%s)" % (camera.get("camera_model") or "caméra importée",
                                              camera["projection_type"])


# ---------------------------------------------------- objectifs en reserve -----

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


def stock() -> List[dict]:
    """Les objectifs proposes au choix : les importes puis ceux tires de Lensfun."""
    return ([{"origin": LIBRARY, "file": path, "key": "", "camera": camera} for path, camera in library()]
            + [{"origin": LENSFUN, "file": "", "key": key, "camera": camera}
               for key, camera in load_cameras(BUNDLED).items()])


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


def _read_folder(folder: str) -> dict:
    try:
        with open(os.path.join(folder, FILE), encoding="utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(folder: str, camera: Optional[dict], names: List[str]) -> None:
    """Note dans `cameras.json` la camera des images `names` tirees d'une video.

    La liste des images est le champ `images` ; les cameras sans ce champ ne sont pas touchees.
    """
    path = os.path.join(folder, FILE)
    data = _read_folder(folder)
    if not data and os.path.exists(path):
        return  # fichier illisible : ce n'est pas le notre, on le laisse
    for key, entry in list(data.items()):
        if isinstance(entry, dict) and "images" in entry:
            entry["images"] = [n for n in entry["images"] if n not in names]
            if not entry["images"]:
                del data[key]
    if camera:
        key, n = camera_id(camera), 2
        while key in data and {k: v for k, v in data[key].items() if k != "images"} != camera:
            key, n = "%s %d" % (camera_id(camera), n), n + 1
        entry = data.setdefault(key, dict(camera, images=[]))
        entry["images"] = entry.get("images", []) + list(names)
    if data:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    elif os.path.exists(path):
        os.remove(path)


def carry(source: str, destination: str, names: List[str]) -> None:
    """Reporte les objectifs des images `names` d'un dossier vers les copies d'un autre."""
    for entry in _read_folder(source).values():
        if isinstance(entry, dict) and "images" in entry:
            copied = [n for n in entry["images"] if n in names]
            if copied:
                remember(destination, {k: v for k, v in entry.items() if k != "images"}, copied)


def detect(files: List[str], lens_file: Optional[str] = None) -> Dict[str, tuple]:
    """La camera de chaque photo qui en a une, et d'ou elle vient : {nom: (camera, origine)}."""
    from PIL import Image

    chosen = load_cameras(lens_file) if lens_file else {}
    imported = {path: camera for path, camera in library()}
    bundled = load_cameras(BUNDLED)
    found: Dict[str, tuple] = {}
    folders: Dict[str, dict] = {}
    for path in files:
        folder, name = os.path.split(path)
        data = folders.setdefault(folder, _read_folder(folder))
        try:
            with Image.open(path) as im:
                width, height = im.size
                model = str(im.getexif().get(0x0110, "")).strip("\0 ")
        except (OSError, ValueError):
            continue
        camera, origin = pick(chosen, model, width, height, chosen=True), CHOSEN
        if not camera:
            own = next((e for e in data.values() if isinstance(e, dict) and name in e.get("images", [])), None)
            if own:
                try:
                    camera, origin = pick({"": check(own)}, model, width, height, chosen=True), VIDEO
                except ValueError:
                    camera = None
        if not camera:
            camera, origin = from_photo(path, model, (width, height)), PHOTO
        if not camera:
            camera, origin = pick(imported, model, width, height), LIBRARY
        if not camera:
            camera, origin = pick(bundled, model, width, height), LENSFUN
        if camera:  # parametres relatifs au plus grand cote : on donne la taille reelle de la photo
            camera = dict({k: v for k, v in camera.items() if k != "images"}, width=width, height=height)
            found[name] = (camera, origin)
    return found


def of_pictures(files: List[str], lens_file: Optional[str] = None) -> Dict[str, dict]:
    """La camera de chaque photo qui en a une : {nom: camera}."""
    return {name: camera for name, (camera, _origin) in detect(files, lens_file).items()}


def tags(files: List[str], lens_file: Optional[str] = None) -> Dict[str, list]:
    """Le tag a envoyer avec chaque photo : {nom: [{"key", "value"}]}."""
    out = {}
    for name, camera in of_pictures(files, lens_file).items():
        value = json.dumps(camera, ensure_ascii=False, separators=(",", ":"))
        if len(value) <= 2048:  # limite des valeurs de tag du serveur
            out[name] = [{"key": TAG, "value": value}]
    return out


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
