"""Calibrations d'une sortie, gardees dans le dossier des photos entre l'extraction et l'envoi.

`calibration.json` note, photo par photo, le contenu des tags a joindre a l'envoi. Les photos, leurs
coordonnees et `images.geojson` ne sont pas modifies. Une valeur ne suit une photo que tant qu'elle garde
la meme taille : apres une nouvelle extraction dans le dossier, les anciennes valeurs sont sans effet.
"""
from __future__ import annotations

import json
import math
import os
import secrets
import statistics
from datetime import timedelta
from typing import Dict, List, Optional, Sequence

from . import attitude, lens
from .geometry import calibration_tags, height_calibration, lens_math, route, shift_math, tilt

FILE = "calibration.json"
HEIGHT = calibration_tags.HEIGHT
SHIFT = calibration_tags.SHIFT
LANDMARK = calibration_tags.LANDMARK
SKIPPED = calibration_tags.SKIPPED
KEYS = (HEIGHT, SHIFT, LANDMARK)
#: l'ecart entre reperes dit leur accord, pas l'erreur du fond sur lequel ils sont pointes
MIN_FIXED_ACCURACY_M = 0.5
HEIGHT_RANGE = calibration_tags.HEIGHT_RANGE_M  # metres, du centre optique au sol
BANDE, OBJET = "bande_pietonne", "objet_connu"
MILESTONE_M = route.MILESTONE_M
ENCADRE, PROLONGE, NON_RECALE = route.FRAMED, route.EXTENDED, route.NOT_FIXED
REFUSALS = {
    "too_high": "visée trop proche de l'horizon : choisissez un élément plus près",
    "too_far": "marque vue trop petite : choisissez une bande plus proche",
    "edge_too_short": "les deux premiers points sont trop proches l'un de l'autre",
    "same_edge": "le troisième point est sur le même bord que les deux premiers",
    "not_above": "le sommet n'est pas au-dessus du pied",
    "too_small": "objet vu trop petit",
    "implausible": "hauteur invraisemblable : vérifiez les points et la taille réelle",
}


def _load(folder: str) -> dict:
    """Le fichier de travail ; ValueError s'il existe et ne se lit pas."""
    path = os.path.join(folder, FILE)
    doc = {"v": 1}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            if not all(isinstance(entry, dict) for entry in doc.get("photos", {}).values()):
                raise ValueError
            if not all(isinstance(doc.get(key, []), list) for key in ("mesures", "reperes", "passes")):
                raise ValueError
        except (OSError, ValueError, TypeError, AttributeError):
            raise ValueError("Fichier de calibration illisible : %s" % path)
    doc.setdefault("photos", {})
    return doc


def _save(folder: str, doc: dict) -> None:
    path = os.path.join(folder, FILE)
    if not any(doc.get(key) for key in ("photos", "mesures", "reperes", "montage", "passes")):
        if os.path.exists(path):
            os.remove(path)
        return
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def of_files(files: List[str]) -> Dict[str, dict]:
    """{nom: {cle: contenu}} des valeurs qui portent bien sur ces photos."""
    out, folders = {}, {}
    for path in files:
        folder, name = os.path.split(path)
        if folder not in folders:
            folders[folder] = _load(folder)["photos"]
        entry = folders[folder].get(name)
        if entry and os.path.isfile(path) and entry.get("octets") == os.path.getsize(path):
            out[name] = {key: entry[key] for key in KEYS if key in entry}
    return out


def _update(files: List[str], values_of: Dict[str, dict], keys: Sequence[str]) -> int:
    """Remplace les valeurs `keys` de ces photos (un meme dossier) par celles de `values_of` {nom: {cle: contenu}}."""
    if not files:
        return 0
    folder = os.path.dirname(files[0])
    doc, kept = _load(folder), of_files(files)
    for path in files:
        name = os.path.basename(path)
        values = {k: v for k, v in kept.get(name, {}).items() if k not in keys}
        values.update(values_of.get(name, {}))
        if values:
            doc["photos"][name] = dict(values, octets=os.path.getsize(path))
        else:
            doc["photos"].pop(name, None)
    _save(folder, doc)
    return len(files)


def _set(files: List[str], key: str, content: Optional[dict]) -> int:
    values = {} if content is None else {os.path.basename(p): {key: content} for p in files}
    return _update(files, values, (key,))


def set_height(files: List[str], meters: float) -> int:
    """Hauteur mesuree au metre ; vaut pour ces photos, donc pour un seul montage."""
    if not HEIGHT_RANGE[0] <= meters <= HEIGHT_RANGE[1]:
        raise ValueError("La hauteur de la caméra doit être comprise entre %g et %g m." % HEIGHT_RANGE)
    count = _set(files, HEIGHT, {"v": 1, "m": round(float(meters), 2), "methode": "ruban", "statut": "saisie"})
    _refit(files)
    return count


def remove_height(files: List[str]) -> int:
    count = _set(files, HEIGHT, None)
    _refit(files)
    return count


def height(files: List[str]) -> tuple:
    """(hauteur en metres ou None si les photos n'en ont pas ou en ont plusieurs, photos qui en ont une)."""
    found = [v[HEIGHT].get("m") for v in of_files(files).values() if HEIGHT in v]
    return (found[0] if len(set(found)) == 1 else None), len(found)


def taped(files: List[str]) -> bool:
    """Vrai si la hauteur en place a ete saisie au metre : les mesures sur photo ne comptent pas."""
    return any(v[HEIGHT].get("statut") == "saisie" for v in of_files(files).values() if HEIGHT in v)


def fixed_accuracy(folder: str) -> Optional[dict]:
    """Precision des positions recalees, d'apres l'ecart entre reperes : {"h_m", "residu_m", "arrets"}.

    Chaque arret de repere est predit par les autres ; il en faut trois pour mesurer cet ecart (sinon None).
    """
    found, _alone = shift_math.check(_marks(landmarks(folder)))
    if not found:
        return None
    gap = statistics.median(g for g, _mark in found)
    if gap > calibration_tags.MAX_SHIFT_M:
        return None
    return {"h_m": round(max(gap, MIN_FIXED_ACCURACY_M), 2), "residu_m": round(gap, 2), "arrets": len(found)}


def accuracy_note(folder: str) -> str:
    """Ce que l'envoi annoncera comme precision des photos recalees, a dire avant de publier."""
    if not landmarks(folder):
        return ""
    found = fixed_accuracy(folder)
    if found:
        return ("Précision annoncée des photos recalées : %s m (écart entre repères : %s m)."
                % (("%g" % found["h_m"]).replace(".", ","), ("%g" % found["residu_m"]).replace(".", ",")))
    return ("Précision annoncée : celle du GPS, avant recalage. Posez des repères à trois endroits pour mesurer "
            "et annoncer celle du recalage.")


def _passed(files: List[str], ids: Dict[str, str]) -> Dict[str, list]:
    """{nom de la photo porteuse: [contenu de position:skipped]} des jalons acceptes sans repere."""
    folder = os.path.dirname(files[0])
    accepted = _load(folder).get("passes", [])
    if not accepted:
        return {}
    every = [os.path.join(folder, n) for n in os.listdir(folder) if n.lower().endswith((".jpg", ".jpeg"))]
    where = positions(sorted(every))
    steps = _steps(where, {})
    sent = {os.path.basename(p) for p in files}
    out: Dict[str, list] = {}
    for step in steps:
        name = step.shot.id
        if name not in accepted:
            continue
        near = [s for s in steps if s.section == step.section and s.shot.id in sent]
        if not near:
            continue
        carrier = min(near, key=lambda s: abs(s.along - step.along)).shot.id
        content = {"v": 1, "photo": name, "heure": where[name]["heure"]}
        if ids.get(name):
            content["picture"] = ids[name]
        out.setdefault(carrier, []).append(content)
    return out


def tags(files: List[str], ids: Optional[Dict[str, str]] = None) -> Dict[str, list]:
    """{nom: tags a joindre} ; un repere donne un tag chacun.

    `ids` : {nom de photo: identifiant Panoramax}, pour designer la photo pointee ou passee.
    """
    ids = ids or {}
    values = of_files(files)
    for name, passed in (_passed(files, ids) if files else {}).items():
        values.setdefault(name, {})[SKIPPED] = passed
    for found in values.values():
        if LANDMARK in found:
            found[LANDMARK] = [dict(mark, picture=ids[mark["photo"]]) if ids.get(mark.get("photo")) else mark
                               for mark in found[LANDMARK]]
    return {name: [{"key": key, "value": calibration_tags.written(content)}
                   for key, found in entry.items() for content in (found if isinstance(found, list) else [found])]
            for name, entry in values.items() if entry}


def pixel_of(path: str, u: float, v: float) -> Optional[list]:
    """(u, v) en fractions de la photo ; None si elle ne se lit plus."""
    try:
        width, height_px = picture_size(path)
    except (OSError, ValueError):
        return None
    if not (0 <= u <= width and 0 <= v <= height_px):
        return None
    return [round(u / width, 4), round(v / height_px, 4)]


def carry(src: str, dst: str, names: List[str]) -> None:
    """Suit les photos copiees dans un autre dossier (geotaguage). Les decalages, lies aux positions, ne suivent pas."""
    values = of_files([os.path.join(src, n) for n in names])
    if not values:
        return
    doc = _load(dst)
    for name, entry in values.items():
        copy = os.path.join(dst, name)
        entry = {k: v for k, v in entry.items() if k == HEIGHT}
        if entry and os.path.isfile(copy):
            doc["photos"][name] = dict(entry, octets=os.path.getsize(copy))
    _save(dst, doc)


# ------------------------------------------------------- annotations des mesures --

def annotations(files: List[str]) -> Dict[str, list]:
    """{nom: annotations a poser a l'envoi} : les reperes pointes et ce qui a servi a mesurer la hauteur."""
    out: Dict[str, list] = {}
    if not files:
        return out
    folder = os.path.dirname(files[0])
    doc = _load(folder)
    sent = {os.path.basename(p): p for p in files}
    for mark in doc.get("reperes", []):
        path = sent.get(mark.get("photo"))
        seen = path and pixel_of(path, mark["u"], mark["v"])
        if not seen:
            continue
        out.setdefault(mark["photo"], []).append({
            "shape": _outline(calibration_tags.landmark_square(tuple(seen), *picture_size(path))),
            "semantics": [{"key": calibration_tags.ROLE, "value": calibration_tags.ROLE_LANDMARK},
                          {"key": calibration_tags.ROLE_LANDMARK_ID, "value": mark["id"]}]})
    for measure in doc.get("mesures", []):
        path, points = sent.get(measure.get("photo")), measure.get("points")
        if not path or not points:
            continue
        width, height_px = picture_size(path)
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        box = [max(0, int(min(xs)) - 4), max(0, int(min(ys)) - 4),
               min(width, int(max(xs)) + 5), min(height_px, int(max(ys)) + 5)]
        out.setdefault(measure["photo"], []).append({
            "shape": box, "semantics": [{"key": calibration_tags.ROLE, "value": calibration_tags.ROLE_HEIGHT}]})
    return out


def _outline(square: list) -> list:
    """[x1, y1, x2, y2], la forme des cadres de cet outil, d'apres le contour du contrat."""
    return [square[0][0], square[0][1], square[2][0], square[2][1]]


# ------------------------------------------------------------- viser dans une photo --

def picture_size(path: str) -> tuple:
    from PIL import Image

    with Image.open(path) as im:
        return im.size


def direction(path: str, u: float, v: float, lens_file: Optional[str] = None) -> tuple:
    """(azimut depuis le cap, site au-dessus de l'horizontale) vus par le pixel (u, v), coin haut gauche."""
    width, height = picture_size(path)
    if width == 2 * height:  # 360 assemblee : chaque pixel est une direction
        azimuth, elevation = (u / width - 0.5) * 360.0, (0.5 - v / height) * 180.0
    else:
        camera = lens.of_pictures([path], lens_file).get(os.path.basename(path))
        if not camera:
            raise ValueError("Objectif inconnu pour cette photo : importez la vidéo d'origine ou un modèle.")
        model = lens_math.parse_warp(camera) if "camera" in camera else lens_math.parse_lens(camera)
        x, y, z = model.ray(u - width / 2.0, height / 2.0 - v, width, height)
        azimuth, elevation = math.degrees(math.atan2(x, z)), math.degrees(math.atan2(y, math.hypot(x, z)))
    angles = tilt_of(path)
    return tilt.camera_to_level(azimuth, elevation, *angles) if angles else (azimuth, elevation)


def tilt_of(path: str) -> Optional[tuple]:
    """(tangage, roulis) de la photo, celui qui partira avec elle ; None s'il est inconnu."""
    found = attitude.tags([path]).get(os.path.basename(path))
    if not found:
        return None
    value = json.loads(found[0]["value"])
    return value["tangage"], value["roulis"]


# ------------------------------------------------------------------------- hauteur --

def measure_height(path: str, method: str, points: Sequence[tuple], size_m: float,
                   lens_file: Optional[str] = None) -> float:
    """Hauteur d'apres trois points d'une bande (bord, meme bord, autre bord) ou le pied et le sommet d'un objet."""
    wanted = 3 if method == BANDE else 2
    if len(points) != wanted:
        raise ValueError("Il faut %d points." % wanted)
    aims = [direction(path, u, v, lens_file) for u, v in points]
    try:
        if method == BANDE:
            return height_calibration.camera_height(*aims, size_m)
        return height_calibration.camera_height_from_object(*aims, size_m)
    except height_calibration.CalibrationError as e:
        raise ValueError("Mesure refusée : %s." % REFUSALS.get(e.reason, e.reason))


def set_mount(folder: str, text: str) -> None:
    """Note libre sur le montage de la camera : la hauteur ne vaut que pour lui. Elle reste dans le dossier."""
    doc = _load(folder)
    doc["montage"] = text.strip()
    if not doc["montage"]:
        del doc["montage"]
    _save(folder, doc)


def set_skipped(folder: str, photo: str, skipped: bool) -> None:
    """Jalon accepte sans repere (rien de reconnaissable a pointer), note par la photo du jalon."""
    doc = _load(folder)
    found = [p for p in doc.get("passes", []) if p != photo]
    if skipped:
        found.append(photo)
    doc["passes"] = found
    if not found:
        del doc["passes"]
    _save(folder, doc)


def measures(folder: str) -> List[dict]:
    return _load(folder).get("mesures", [])


def _apply_measures(files: List[str], found: List[dict]) -> None:
    if found:
        meters, spread = height_calibration.combine([m["m"] for m in found])
        _set(files, HEIGHT, {"v": 1, "m": round(meters, 2), "methode": found[-1]["methode"], "statut": "etalonnee",
                             "mesures": len(found), "ecart": round(spread, 2)})
    else:
        _set(files, HEIGHT, None)
    _refit(files)


def add_measure(files: List[str], name: str, method: str, meters: float, points: Sequence[tuple] = ()) -> float:
    """Garde une mesure et donne a toutes les photos la mediane des mesures. Retourne la hauteur retenue."""
    folder = os.path.dirname(files[0])
    doc = _load(folder)
    entry = {"photo": name, "methode": method, "m": round(float(meters), 3)}
    if points:  # pour encadrer sur la photo ce qui a ete mesure
        entry["points"] = [[round(float(u), 1), round(float(v), 1)] for u, v in points]
    doc.setdefault("mesures", []).append(entry)
    _save(folder, doc)
    _apply_measures(files, doc["mesures"])
    return height(files)[0]


def remove_measure(files: List[str], index: int) -> None:
    folder = os.path.dirname(files[0])
    doc = _load(folder)
    if 0 <= index < len(doc.get("mesures", [])):
        del doc["mesures"][index]
        _save(folder, doc)
        _apply_measures(files, doc["mesures"])


# ------------------------------------------------------------------------ recalage --

def positions(files: List[str]) -> Dict[str, dict]:
    """{nom: {lon, lat, cap, t, heure}} d'apres les EXIF, pour les photos geolocalisees."""
    from PIL import Image

    from .geotag import read_image_info

    out = {}
    for path in files:
        try:
            info = read_image_info(path)
            with Image.open(path) as im:
                gps = dict(im.getexif().get_ifd(0x8825))
            lat = sum(float(x) / 60 ** i for i, x in enumerate(gps[2])) * (-1 if str(gps.get(1)) == "S" else 1)
            lon = sum(float(x) / 60 ** i for i, x in enumerate(gps[4])) * (-1 if str(gps.get(3)) == "W" else 1)
            heading = float(gps[17]) if 17 in gps else None
        except (OSError, KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        taken = info.taken and info.taken - timedelta(minutes=info.offset_min or 0)
        heure = taken.strftime("%Y-%m-%dT%H:%M:%SZ") if taken else ""
        out[os.path.basename(path)] = {"lon": lon, "lat": lat, "cap": heading, "heure": heure,
                                       "t": shift_math.parse_time(heure)}
    return out


def landmarks(folder: str) -> List[dict]:
    return _load(folder).get("reperes", [])


def _marks(found: List[dict]) -> list:
    return [shift_math.Landmark(r["lon"], r["lat"], r["e"], r["n"], r["photo"], r.get("t"), r.get("ref", ""), id=r["id"])
            for r in found]


def ground_position(path: str, u: float, v: float, lens_file: Optional[str] = None) -> tuple:
    """(lon, lat) ou la photo place le point du sol vise, et la position de prise de vue."""
    files = [path]
    shot = positions(files).get(os.path.basename(path))
    if not shot or shot["cap"] is None:
        raise ValueError("Photo sans position ou sans cap : choisissez-en une autre.")
    meters = height(files)[0]
    if not meters:
        raise ValueError("Renseignez d'abord la hauteur de la caméra (onglet Hauteur).")
    azimuth, elevation = direction(path, u, v, lens_file)
    if elevation > height_calibration.MAX_ELEVATION_DEG:
        raise ValueError("Point trop proche de l'horizon : visez un élément au sol plus près.")
    distance = meters / math.tan(math.radians(-elevation))
    where = shift_math.direct((shot["lon"], shot["lat"]), distance, math.radians(shot["cap"] + azimuth))
    return where, shot


def add_landmark(files: List[str], path: str, u: float, v: float, true: tuple, reference: str = "",
                 lens_file: Optional[str] = None) -> dict:
    """Un element du sol vise dans la photo, retrouve en `true` (lon, lat) sur la vue de dessus."""
    computed, shot = ground_position(path, u, v, lens_file)
    mark = shift_math.measure((shot["lon"], shot["lat"]), computed, tuple(true))
    if math.hypot(mark.east, mark.north) > calibration_tags.MAX_SHIFT_M:
        raise ValueError("Écart de plus de %d m : les deux points ne désignent sans doute pas le même élément."
                         % calibration_tags.MAX_SHIFT_M)
    folder = os.path.dirname(files[0])
    doc = _load(folder)
    found = doc.setdefault("reperes", [])
    number = 1 + max([int(r["id"][1:]) for r in found] or [0])
    entry = {"id": "r%d" % number, "photo": os.path.basename(path), "heure": shot["heure"], "t": shot["t"],
             "lon": shot["lon"], "lat": shot["lat"], "e": round(mark.east, 3), "n": round(mark.north, 3),
             "calcule": [round(c, 7) for c in computed], "vrai": [round(c, 7) for c in true], "ref": reference[:200],
             "u": round(float(u), 1), "v": round(float(v), 1), "objectif": lens_file or ""}
    found.append(entry)
    doc.setdefault("jeu", secrets.token_hex(2))
    _save(folder, doc)
    apply_shifts(files)
    return entry


def remove_landmark(files: List[str], ident: str) -> None:
    folder = os.path.dirname(files[0])
    doc = _load(folder)
    doc["reperes"] = [r for r in doc.get("reperes", []) if r["id"] != ident]
    _save(folder, doc)
    apply_shifts(files)


def _steps(where: Dict[str, dict], values: Dict[str, dict], passed: Sequence[str] = ()) -> list:
    """Le parcours (route.py, commun avec Panoramax2Vector), photos dans l'ordre de prise de vue."""
    names = sorted(where, key=lambda n: (where[n]["t"] is None, where[n]["t"] or 0, n))
    return route.walk([route.Shot(n, where[n]["lon"], where[n]["lat"], where[n]["t"],
                                  tagged=SHIFT in values.get(n, {}),
                                  tag_marks=len(values.get(n, {}).get(LANDMARK) or []),
                                  skipped=n in passed) for n in names])


def _refit(files: List[str]) -> None:
    """La hauteur a change : les reperes sont recalcules avec elle, puis les decalages."""
    if not files or not landmarks(os.path.dirname(files[0])):
        return
    folder = os.path.dirname(files[0])
    doc = _load(folder)
    for r in doc["reperes"]:
        try:
            computed, shot = ground_position(os.path.join(folder, r["photo"]), r["u"], r["v"], r["objectif"] or None)
        except (ValueError, OSError, KeyError):
            continue  # hauteur retiree ou photo absente : le repere garde son dernier calcul
        mark = shift_math.measure((shot["lon"], shot["lat"]), computed, tuple(r["vrai"]))
        r.update(e=round(mark.east, 3), n=round(mark.north, 3), calcule=[round(c, 7) for c in computed])
    _save(folder, doc)
    apply_shifts(files)


def apply_shifts(files: List[str]) -> Dict[str, str]:
    """Reecrit les decalages des photos d'apres les reperes. Retourne {nom: encadre / prolonge / non}."""
    found = landmarks(os.path.dirname(files[0])) if files else []
    jeu = _load(os.path.dirname(files[0])).get("jeu", "") if files else ""
    marks, values = _marks(found), {}
    where = positions(files)
    steps = _steps(where, {})
    states = dict.fromkeys(where, NON_RECALE)
    by_id = {r["id"]: r for r in found}
    folder = os.path.dirname(files[0]) if files else ""
    seen = {r["id"]: pixel_of(os.path.join(folder, r["photo"]), r["u"], r["v"]) for r in found}
    for step, state in zip(steps, route.coverage(steps, marks) if marks else []):
        name, shot = step.shot.id, where[step.shot.id]
        place = (shot["lon"], shot["lat"])
        shift = shift_math.shift_at(marks, place, shot["t"])
        if shift is None or math.hypot(*shift) > calibration_tags.MAX_SHIFT_M:
            continue
        states[name] = state
        used = [by_id[i] for i in dict.fromkeys(m.id for end in route.sources(marks, place, shot["t"]) for m in end)]
        refs = " ; ".join(dict.fromkeys(r["ref"] for r in used if r["ref"]))[:500]
        values[name] = {
            SHIFT: {"v": 1, "e": round(shift[0], 2), "n": round(shift[1], 2), "ref": refs,
                    "origine": "repere" if any(r["photo"] == name for r in used) else "interpole", "jeu": jeu},
            LANDMARK: [{"v": 1, "id": r["id"], "photo": r["photo"], "heure": r["heure"], "calcule": r["calcule"],
                        "vrai": r["vrai"], "ref": r["ref"], "jeu": jeu,
                        **({"pixel": seen[r["id"]]} if seen[r["id"]] else {})} for r in used],
        }
    _update(files, values, (SHIFT, LANDMARK))
    return states


def _stops(steps: list, states: list, found: List[dict], passed: List[str]) -> List[dict]:
    """Les jalons de route.py avec leurs reperes. Etat : cale, passe (accepte sans repere) ou a_faire."""
    by_id = {r["id"]: r for r in found}
    milestones = route.milestones(steps, states, _marks(found))
    stops = [{"m": round(one.step.along, 1), "photo": one.step.shot.id, "reperes": list(one.marks),
              "virage": one.after_turn, "etat": "cale" if one.done else "passe" if one.passed else "a_faire",
              "accepte": None}
             for one in milestones]
    # la photo acceptee est notee sur le jalon de sa portion le plus proche, pour pouvoir la reprendre
    for step in steps:
        same = [i for i, one in enumerate(milestones) if one.step.section == step.section]
        if step.shot.id in passed and same:
            stops[min(same, key=lambda i: abs(milestones[i].along - step.along))]["accepte"] = step.shot.id
    for stop in stops:
        marks = [by_id[ident] for ident in stop["reperes"]]
        stop["photos_reperes"] = [r["photo"] for r in marks]
        stop["decalage"] = round(sum(math.hypot(r["e"], r["n"]) for r in marks) / len(marks), 2) if marks else None
    return stops


def status(files: List[str]) -> dict:
    """Ce que la sortie sait : hauteur, mesures, reperes, trace avec l'etat de chaque photo, jalons."""
    folder = os.path.dirname(files[0]) if files else ""
    found = landmarks(folder) if files else []
    where = positions(files)
    values = of_files(files)
    steps = _steps(where, values, _load(folder).get("passes", []) if files else [])
    states = [state if SHIFT in values.get(step.shot.id, {}) else NON_RECALE
              for step, state in zip(steps, route.coverage(steps, _marks(found)))]
    track, meters, along = [], {ENCADRE: 0.0, PROLONGE: 0.0, NON_RECALE: 0.0}, 0.0
    for step, state in zip(steps, states):
        meters[state] += step.along - along
        along = step.along
        track.append({"photo": step.shot.id, "lon": step.shot.lon, "lat": step.shot.lat, "m": round(along, 1),
                      "etat": state})
    stops = _stops(steps, states, found, _load(folder).get("passes", []) if files else [])
    return {"photos": len(files), "hauteur": height(files), "au_metre": taped(files), "mesures": measures(folder) if files else [],
            "reperes": found, "trace": track, "metres": {k: round(v) for k, v in meters.items()}, "jalons": stops,
            "montage": _load(folder).get("montage", "") if files else "",
            "decalees": sum(SHIFT in v for v in values.values()),
            "precision": accuracy_note(folder) if files else "",
            "inclinees": len(attitude.tags(files))}
