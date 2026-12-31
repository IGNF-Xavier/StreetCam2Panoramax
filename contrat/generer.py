"""Write the reference cases of ``contrat/`` and their manifest.

    python contrat/generer.py

Nothing of the extensions is imported: the expected values come from the
contract and from the formulas written here, so that running an extension
against them checks it. Change a case here, run this, then run the tests of
both extensions.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def write(name: str, content) -> None:
    path = ROOT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(content, ensure_ascii=False, indent=1) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


# -- tags -------------------------------------------------------------------


def tag(key: str, value) -> dict:
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return {"key": key, "value": value}


ATTITUDE = {"v": 1, "tangage": 6.2, "roulis": -0.8, "source": "gopro", "incertitude": 2.0}
HEIGHT = {"v": 1, "m": 1.2, "methode": "bande_pietonne", "statut": "etalonnee", "mesures": 3, "ecart": 0.03}
SHIFT = {"v": 1, "e": 1.42, "n": -0.85, "ref": "PCRS", "origine": "interpole", "jeu": "a1f3"}
SKIPPED = {"v": 1, "photo": "img_000115.jpg", "heure": "2026-12-07T09:18:40Z"}
LANDMARK = {
    "v": 1,
    "id": "r1",
    "photo": "img_000001.jpg",
    "heure": "2026-12-07T09:15:02Z",
    "calcule": [2.42728, 48.84778],
    "vrai": [2.4272993, 48.8477924],
    "ref": "PCRS",
    "jeu": "a1f3",
}

GPANO = {"Xmp.GPano.PosePitchDegrees": "357.5", "Xmp.GPano.PoseRollDegrees": "3/2"}
CAMERA = {"Xmp.Camera.Pitch": "4", "Xmp.Camera.Roll": "-1"}


def expected(attitude=None, height=None, shift=None, landmarks=(), ignored=(), skipped=False, pixels=None,
             video=None, accuracy=None, frame=None, motion=None, heading=None, landmark_pictures=None, skipped_pictures=()) -> dict:
    said = {"passe": True} if skipped else {}
    if video:
        said["video"] = dict(zip(("largeur", "hauteur", "ips", "champ", "stabilisation", "lecture_ms"), video))
    if accuracy:
        said["precision"] = dict(zip(("h_m", "origine", "dop", "fixe", "residu_m"), accuracy))
    if frame:
        said["image_video"] = dict(zip(("video", "t"), frame))
    if motion:
        said["mouvement"] = dict(zip(("rotation_dps", "flou_px"), motion))
    if heading:
        said["cap_etabli"] = heading
    if landmark_pictures:
        said["photos_reperes"] = dict(landmark_pictures)
    if skipped_pictures:
        said["photos_passees"] = list(skipped_pictures)
    if pixels:
        said["visees_reperes"] = {name: list(uv) for name, uv in pixels.items()}
    return {**said,
        "attitude": None if attitude is None else dict(zip(
            ("tangage", "roulis", "origine", "source", "incertitude"),
            (*attitude, "", None) if len(attitude) == 3 else attitude)),
        "hauteur": None if height is None else dict(zip(("m", "verifiee"), height)),
        "recalage": None if shift is None else list(shift),
        "reperes": list(landmarks),
        "ignores": [list(item) for item in ignored],
    }


def case(name: str, result: dict, *tags, **properties) -> dict:
    if tags:
        properties["semantics"] = list(tags)
    return {"nom": name, "properties": properties, "attendu": result}


def tag_cases() -> None:
    pers = {"pers:pitch": 2.0, "pers:roll": 1.0}
    attitude_tag = tag("camera:attitude", ATTITUDE)
    said = (6.2, -0.8, "camera:attitude", "gopro", 2.0)
    from_exif = {"v": 1, "tangage": 4.0, "roulis": -1.0, "source": "exif"}
    write("tags/attitude.json", {"cas": [
        case("tag seul", expected(said), attitude_tag),
        case("tag de source exif, sans incertitude", expected((4.0, -1.0, "camera:attitude", "exif", None)), tag("camera:attitude", from_exif)),
        case("pers seul", expected((2.0, 1.0, "pers")), **pers),
        case("pers, tangage seul : roulis nul", expected((2.0, 0.0, "pers")), **{"pers:pitch": 2.0}),
        case("GPano seul, angle entre 0 et 360 et fraction", expected((-2.5, 1.5, "Xmp.GPano.PosePitchDegrees")), exif=GPANO),
        case("Camera seul", expected((4.0, -1.0, "Xmp.Camera.Pitch")), exif=CAMERA),
        case("Camera avant GPano, comme le serveur", expected((4.0, -1.0, "Xmp.Camera.Pitch")), exif={**GPANO, **CAMERA}),
        case("chaque angle a son champ : tangage Camera, roulis GPano", expected((4.0, 1.5, "Xmp.Camera.Pitch")),
             exif={"Xmp.Camera.Pitch": "4", "Xmp.GPano.PoseRollDegrees": "3/2"}),
        case("champ Camera illisible : GPano", expected((-2.5, 1.5, "Xmp.GPano.PosePitchDegrees")),
             exif={**GPANO, "Xmp.Camera.Pitch": "nord"}),
        case("tag, pers et EXIF : le tag seul, sans cumul", expected(said), attitude_tag, exif={**GPANO, **CAMERA}, **pers),
        case("pers et EXIF : pers seul", expected((2.0, 1.0, "pers")), exif=GPANO, **pers),
        case("version inconnue : repli sur pers", expected((2.0, 1.0, "pers"), ignored=[("camera:attitude", "unknown_version")]), tag("camera:attitude", {**ATTITUDE, "v": 2}), **pers),
        case("illisible : repli sur EXIF", expected((4.0, -1.0, "Xmp.Camera.Pitch"), ignored=[("camera:attitude", "unreadable")]), tag("camera:attitude", "{v:1"), exif=CAMERA),
        case("tangage hors bornes", expected(ignored=[("camera:attitude", "out_of_range")]), tag("camera:attitude", {**ATTITUDE, "tangage": 60})),
        case("roulis absent", expected(ignored=[("camera:attitude", "missing")]), tag("camera:attitude", {"v": 1, "tangage": 1.0})),
        case("pers invraisemblable : rien", expected(), **{"pers:pitch": 90.0}),
        case("rien", expected()),
    ]})

    write("tags/hauteur.json", {"cas": [
        case("valide", expected(height=(1.2, True)), tag("camera:height", HEIGHT)),
        case("saisie", expected(height=(2.0, True)), tag("camera:height", {"v": 1, "m": 2, "methode": "saisie", "statut": "saisie"})),
        case("statut non vérifié", expected(height=(1.2, False)), tag("camera:height", {**HEIGHT, "statut": "par_defaut"})),
        case("clé préfixée par sa source", expected(height=(1.2, True)), tag("sc|camera:height", HEIGHT)),
        case("version inconnue", expected(ignored=[("camera:height", "unknown_version")]), tag("camera:height", {**HEIGHT, "v": 2})),
        case("version écrite en texte", expected(ignored=[("camera:height", "unknown_version")]), tag("camera:height", {**HEIGHT, "v": "1"})),
        case("version absente", expected(ignored=[("camera:height", "unknown_version")]), tag("camera:height", {"m": 1.2})),
        case("hors bornes", expected(ignored=[("camera:height", "out_of_range")]), tag("camera:height", {**HEIGHT, "m": 12})),
        case("hauteur en texte", expected(ignored=[("camera:height", "missing")]), tag("camera:height", {**HEIGHT, "m": "1.2"})),
        case("pas un objet", expected(ignored=[("camera:height", "unreadable")]), tag("camera:height", "[1.2]")),
        case("trop long", expected(ignored=[("camera:height", "too_long")]), tag("camera:height", {**HEIGHT, "note": "x" * 2100})),
        case("deux fois la même valeur", expected(height=(1.2, True)), tag("camera:height", HEIGHT), tag("camera:height", HEIGHT)),
        case("deux valeurs différentes", expected(ignored=[("camera:height", "conflict")]), tag("camera:height", HEIGHT), tag("camera:height", {**HEIGHT, "m": 1.4})),
    ]})

    shift = tag("position:shift", SHIFT)
    second = tag("position:landmark", {**LANDMARK, "id": "r2"})
    first = tag("position:landmark", LANDMARK)
    skip = tag("position:skipped", SKIPPED)
    write("tags/recalage.json", {"cas": [
        case("jalon accepté sans repère", expected(skipped=True), skip),
        case("deux jalons acceptés portés par la même photo", expected(skipped=True), skip, tag("position:skipped", {**SKIPPED, "photo": "img_000116.jpg"})),
        case("jalon accepté, version inconnue", expected(ignored=[("position:skipped", "unknown_version")]), tag("position:skipped", {**SKIPPED, "v": 2})),
        case("repère avec sa visée dans la photo", expected(shift=(1.42, -0.85), landmarks=["r1"], pixels={"r1": (0.5123, 0.7312)}), shift, tag("position:landmark", {**LANDMARK, "pixel": [0.5123, 0.7312]})),
        case("visée hors de la photo : le repère reste, sans visée", expected(shift=(1.42, -0.85), landmarks=["r1"]), shift, tag("position:landmark", {**LANDMARK, "pixel": [1.2, 0.5]})),
        case("décalage et un repère", expected(shift=(1.42, -0.85), landmarks=["r1"]), shift, first),
        case("plusieurs repères sous la même clé", expected(shift=(1.42, -0.85), landmarks=["r1", "r2"]), shift, first, second),
        case("un repère illisible n'écarte pas les autres", expected(shift=(1.42, -0.85), landmarks=["r2"], ignored=[("position:landmark", "missing")]), shift, tag("position:landmark", {k: v for k, v in LANDMARK.items() if k != "vrai"}), second),
        case("repère de version inconnue", expected(shift=(1.42, -0.85), ignored=[("position:landmark", "unknown_version")]), shift, tag("position:landmark", {**LANDMARK, "v": 3})),
        case("décalage de plus de 30 m", expected(ignored=[("position:shift", "out_of_range")]), tag("position:shift", {**SHIFT, "e": 25, "n": 25})),
        case("est absent", expected(ignored=[("position:shift", "missing")]), tag("position:shift", {"v": 1, "n": 1})),
        case("deux décalages différents", expected(ignored=[("position:shift", "conflict")]), shift, tag("position:shift", {**SHIFT, "e": 2})),
    ]})


VIDEO = {"v": 1, "largeur": 1920, "hauteur": 1080, "ips": 30, "champ": "Large", "stabilisation": "non"}
ACCURACY = {"v": 1, "dop": 1.1, "fixe": 3, "h_m": 3.3, "origine": "gps"}
FRAME = {"v": 1, "video": "GX011654.MP4", "t": 12.4}
PICTURE = "0b6f7d2e-5c1a-4e8b-9a3d-2f4c6e8a0b1d"
OTHER_PICTURE = "7c9e6679-7425-40de-944b-e07fc1f90ae7"


def without(content: dict, name: str) -> dict:
    return {k: v for k, v in content.items() if k != name}


def one_value_cases(key: str, content: dict, result: dict, other: dict) -> list:
    """What every single valued tag must do when it cannot be read."""
    value = tag(key, content)
    def left(reason):
        return expected(ignored=[(key, reason)])
    return [
        case("version inconnue", left("unknown_version"), tag(key, {**content, "v": 2})),
        case("illisible", left("unreadable"), tag(key, "{v:1")),
        case("trop long", left("too_long"), tag(key, {**content, "note": "x" * 2100})),
        case("deux fois la même valeur", expected(**result), value, value),
        case("deux valeurs différentes", left("conflict"), value, tag(key, other)),
        case("clé préfixée par sa source", expected(**result), tag("sc|" + key, content)),
    ]


def new_tag_cases() -> None:
    def video(*values):
        return {"video": values}

    full = video(1920, 1080, 30.0, "Large", "non", None)
    key = "camera:video"
    write("tags/video.json", {"cas": [
        case("valide", expected(**full), tag(key, VIDEO)),
        case("avec le temps de lecture du capteur", expected(**video(1920, 1080, 30.0, "Large", "non", 15.4)), tag(key, {**VIDEO, "lecture_ms": 15.4})),
        case("obligatoires seuls", expected(**video(3840, 2160, 29.97, "", "", None)), tag(key, {"v": 1, "largeur": 3840, "hauteur": 2160, "ips": 29.97})),
        case("temps de lecture hors bornes : absent", expected(**full), tag(key, {**VIDEO, "lecture_ms": 900})),
        case("largeur absente", expected(ignored=[(key, "missing")]), tag(key, without(VIDEO, "largeur"))),
        case("images par seconde absentes", expected(ignored=[(key, "missing")]), tag(key, without(VIDEO, "ips"))),
        case("largeur non entière", expected(ignored=[(key, "out_of_range")]), tag(key, {**VIDEO, "largeur": 1920.5})),
        case("hauteur nulle", expected(ignored=[(key, "out_of_range")]), tag(key, {**VIDEO, "hauteur": 0})),
        case("images par seconde hors bornes", expected(ignored=[(key, "out_of_range")]), tag(key, {**VIDEO, "ips": 5000})),
        *one_value_cases(key, VIDEO, full, {**VIDEO, "champ": "SuperView"}),
    ]})

    def accuracy(*values):
        return {"accuracy": values}

    full = accuracy(3.3, "gps", 1.1, 3, None)
    key = "position:accuracy"
    write("tags/precision.json", {"cas": [
        case("valide", expected(**full), tag(key, ACCURACY)),
        case("après recalage, avec l'écart restant", expected(**accuracy(0.4, "recalage", None, None, 0.35)), tag(key, {"v": 1, "h_m": 0.4, "origine": "recalage", "residu_m": 0.35})),
        case("fixe inconnu et dop illisible : absents", expected(**accuracy(3.3, "gps", None, None, None)), tag(key, {**ACCURACY, "fixe": 5, "dop": "1.1"})),
        case("précision absente", expected(ignored=[(key, "missing")]), tag(key, without(ACCURACY, "h_m"))),
        case("origine absente", expected(ignored=[(key, "missing")]), tag(key, without(ACCURACY, "origine"))),
        case("origine inconnue", expected(ignored=[(key, "out_of_range")]), tag(key, {**ACCURACY, "origine": "rtk"})),
        case("précision nulle", expected(ignored=[(key, "out_of_range")]), tag(key, {**ACCURACY, "h_m": 0})),
        case("précision de plus de 100 m", expected(ignored=[(key, "out_of_range")]), tag(key, {**ACCURACY, "h_m": 250})),
        *one_value_cases(key, ACCURACY, full, {**ACCURACY, "h_m": 5.0}),
    ]})

    full = {"frame": ("GX011654.MP4", 12.4)}
    key = "capture:frame"
    write("tags/image_video.json", {"cas": [
        case("valide", expected(**full), tag(key, FRAME)),
        case("début de la vidéo", expected(frame=("GX011654.MP4", 0.0)), tag(key, {**FRAME, "t": 0})),
        case("fichier absent", expected(ignored=[(key, "missing")]), tag(key, without(FRAME, "video"))),
        case("nom de fichier vide", expected(ignored=[(key, "missing")]), tag(key, {**FRAME, "video": ""})),
        case("instant absent", expected(ignored=[(key, "missing")]), tag(key, without(FRAME, "t"))),
        case("instant négatif", expected(ignored=[(key, "out_of_range")]), tag(key, {**FRAME, "t": -1})),
        *one_value_cases(key, FRAME, full, {**FRAME, "t": 13.4}),
    ]})

    motion = {"v": 1, "rotation_dps": 24.0, "flou_px": 15.6}
    full = {"motion": (24.0, 15.6)}
    key = "camera:motion"
    write("tags/mouvement.json", {"cas": [
        case("valide", expected(**full), tag(key, motion)),
        case("caméra immobile", expected(motion=(0.0, 0.0)), tag(key, {"v": 1, "rotation_dps": 0, "flou_px": 0})),
        case("rotation absente", expected(ignored=[(key, "missing")]), tag(key, without(motion, "rotation_dps"))),
        case("flou absent", expected(ignored=[(key, "missing")]), tag(key, without(motion, "flou_px"))),
        case("rotation négative", expected(ignored=[(key, "out_of_range")]), tag(key, {**motion, "rotation_dps": -1})),
        case("flou de plus de 1000 px", expected(ignored=[(key, "out_of_range")]), tag(key, {**motion, "flou_px": 4000})),
        *one_value_cases(key, motion, full, {**motion, "flou_px": 3.0}),
    ]})

    key = "camera:heading"
    heading = {"v": 1, "source": "cori"}
    write("tags/cap.json", {"cas": [
        case("cap établi : aucune correction à ajouter", expected(heading="cori"), tag(key, heading)),
        case("origine absente", expected(ignored=[(key, "missing")]), tag(key, {"v": 1})),
        *one_value_cases(key, heading, {"heading": "cori"}, {**heading, "source": "repere"}),
    ]})

    shift = tag("position:shift", SHIFT)
    named = tag("position:landmark", {**LANDMARK, "picture": PICTURE})
    fixed = {"shift": (1.42, -0.85), "landmarks": ["r1"]}
    write("tags/identifiants.json", {"cas": [
        case("repère qui désigne sa photo", expected(**fixed, landmark_pictures={"r1": PICTURE}), shift, named),
        case("identifiant illisible : le repère reste, sans lui", expected(**fixed), shift, tag("position:landmark", {**LANDMARK, "picture": "photo-12"})),
        case("identifiant qui n'est pas un texte", expected(**fixed), shift, tag("position:landmark", {**LANDMARK, "picture": 12})),
        case("jalon accepté qui désigne sa photo", expected(skipped=True, skipped_pictures=[PICTURE]), tag("position:skipped", {**SKIPPED, "picture": PICTURE})),
        case("deux jalons acceptés sur la même photo porteuse", expected(skipped=True, skipped_pictures=[PICTURE, OTHER_PICTURE]),
             tag("position:skipped", {**SKIPPED, "picture": PICTURE}), tag("position:skipped", {**SKIPPED, "picture": OTHER_PICTURE})),
    ]})


def match_cases() -> None:
    """Which picture a landmark was pointed in: identifier, then time."""
    pictures = [[PICTURE, 100.0], [OTHER_PICTURE, 102.0], ["3f2b8c1a-9d4e-4f6a-8b7c-1a2b3c4d5e6f", None]]
    unknown = "00000000-0000-4000-8000-000000000000"

    def match(name, picture, time, index, found):
        return {"nom": name, "picture": picture, "heure_s": time, "attendu": {"rang": index, "trouvee": found}}

    write("recalage/rattachement.json", {"photos": pictures, "cas": [
        match("par l'identifiant", OTHER_PICTURE, 100.0, 1, True),
        match("par l'identifiant, photo sans heure", pictures[2][0], None, 2, True),
        match("identifiant inconnu : par l'heure", unknown, 102.4, 1, True),
        match("sans identifiant : par l'heure", "", 100.9, 0, True),
        match("heure à plus d'une seconde : la plus proche, non trouvée", "", 110.0, 1, False),
        match("ni identifiant ni heure", "", None, None, False),
    ]})


def annotation_cases() -> None:
    def annotation(*tags):
        return {"semantics": [tag(k, v) for k, v in tags]}

    def read(name, content, expected_role):
        return {"nom": name, "annotation": content, "attendu": expected_role}

    def square(name, pixel, width, height, left, top, side):
        right, bottom = left + side, top + side
        outline = [[left, top], [right, top], [right, bottom], [left, bottom], [left, top]]
        return {"nom": name, "pixel": pixel, "largeur": width, "hauteur": height, "attendu": outline}

    write("annotations/cas.json", {
        "lecture": [
            read("repère de recalage", annotation(("photogrammetry:role", "landmark"), ("photogrammetry:landmark", "r1")), {"role": "landmark", "repere": "r1"}),
            read("mesure de hauteur", annotation(("photogrammetry:role", "height_reference")), {"role": "height_reference", "repere": ""}),
            read("rôle inconnu : ce n'est pas un objet pour autant", annotation(("photogrammetry:role", "autre")), {"role": "autre", "repere": ""}),
            read("clé préfixée par sa source", annotation(("sc|photogrammetry:role", "height_reference")), {"role": "height_reference", "repere": ""}),
            read("panneau détecté : un objet", annotation(("osm|traffic_sign", "FR:B1")), None),
        ],
        "carres": [
            square("au milieu d'une image 1920 x 1080", [0.5, 0.5], 1920, 1080, 951, 531, 19),
            square("côté minimal de 8 px", [0.25, 0.5], 400, 300, 96, 146, 8),
            square("au coin : le carré reste dans l'image", [0.0, 1.0], 1920, 1080, 0, 1061, 19),
        ],
    })


def publication_cases() -> None:
    """What a correction sends, from what the picture carries."""
    height = {"v": 1, "m": 1.2, "methode": "ruban", "statut": "saisie"}
    other = {**height, "m": 1.4}
    first, second = LANDMARK, {**LANDMARK, "id": "r2"}

    def send(action, key, content):
        value = content if isinstance(content, str) else tag(key, content)["value"]
        return {"action": action, "key": key, "value": value}

    def publish(name, current, wanted, sent):
        return {"nom": name, "actuels": current, "voulus": wanted, "envoi": sent}

    key, mark = "camera:height", "position:landmark"
    write("publication/cas.json", {"cas": [
        publish("ajouter", [], {key: [height]}, [send("add", key, height)]),
        publish("remplacer : supprimer puis ajouter", [tag(key, other)], {key: [height]},
                [send("delete", key, other), send("add", key, height)]),
        publish("déjà à jour : rien", [tag(key, height)], {key: [height]}, []),
        publish("même contenu écrit autrement : rien", [{"key": key, "value": json.dumps(height, indent=1)}], {key: [height]}, []),
        publish("retirer", [tag(key, height)], {key: []}, [send("delete", key, height)]),
        publish("clé préfixée d'une autre valeur : supprimée sous son nom", [tag("sc|" + key, other)], {key: [height]},
                [send("delete", "sc|" + key, other), send("add", key, height)]),
        publish("valeur illisible : remplacée", [{"key": key, "value": "{v:1"}], {key: [height]},
                [send("delete", key, "{v:1"), send("add", key, height)]),
        publish("clé non gérée : laissée", [tag("osm|surface", "asphalt")], {key: [height]}, [send("add", key, height)]),
        publish("plusieurs repères : seuls les écarts partent", [tag(mark, first), tag(mark, {**second, "ref": "BD ORTHO"})], {mark: [first, second]},
                [send("delete", mark, {**second, "ref": "BD ORTHO"}), send("add", mark, second)]),
        publish("une valeur voulue deux fois n'est envoyée qu'une", [], {key: [height, height]}, [send("add", key, height)]),
        publish("objectif étiré à la place d'un objectif simple", [tag("camera:distortion", PERSPECTIVE)], {"camera:distortion": [], "camera:warp": [WARP]},
                [send("delete", "camera:distortion", PERSPECTIVE), send("add", "camera:warp", WARP)]),
    ]})


def kept_cases() -> None:
    """What serves in place of a tag a picture no longer carries."""
    def said(key, content):
        return [key, tag(key, content)["value"]]

    lens = said("camera:distortion", PERSPECTIVE)
    warp = said("camera:warp", WARP)
    shift = said("position:shift", SHIFT)
    height = said("camera:height", HEIGHT)
    older = said("camera:height", {**HEIGHT, "m": 1.4})

    def kept(name, carried, stored, taken, after):
        return {
            "nom": name,
            "portes": [{"key": key, "value": value} for key, value in carried],
            "gardes": stored,
            "attendu": {"reprises": taken, "gardes_apres_lecture": after},
        }

    write("gardes/cas.json", {"cas": [
        kept("objectif porté : le warp gardé n'est pas repris", [lens], [warp, shift], [shift], [shift, lens]),
        kept("warp porté : le modèle gardé n'est pas repris", [warp], [lens], [], [warp]),
        kept("aucun objectif porté : le modèle gardé est repris", [], [lens], [lens], [lens]),
        kept("aucun objectif porté : le warp gardé est repris", [], [warp], [warp], [warp]),
        kept("clé portée : la valeur publiée remplace la gardée", [height], [older], [], [height]),
        kept("clé préfixée : elle est portée", [["sc|camera:height", height[1]]], [older], [], [height]),
        kept("clé absente : la gardée sert", [height], [shift], [shift], [shift, height]),
    ]})


# -- optics -----------------------------------------------------------------

#: GoPro HERO11 Black, 16:9, wide: as it writes it in its videos.
HERO11 = {
    "projection_type": "fisheye_opencv", "width": 1920, "height": 1080,
    "focal_x": 0.49850033, "focal_y": 0.49850033, "c_x": 0.0, "c_y": 0.0,
    "k1": 0.03537151, "k2": 0.05612266, "k3": -0.05085111, "k4": 0.01599675,
}
PERSPECTIVE = {"projection_type": "perspective", "width": 4000, "height": 3000, "focal": 0.73, "k1": -0.05, "k2": 0.01}
FISHEYE = {"projection_type": "fisheye", "width": 4000, "height": 3000, "focal": 0.55, "k1": 0.02, "k2": -0.005}
BROWN = {
    "projection_type": "brown", "width": 4000, "height": 3000, "focal_x": 0.75, "focal_y": 0.752,
    "c_x": 0.004, "c_y": -0.003, "k1": -0.08, "k2": 0.02, "p1": 0.0008, "p2": -0.0005, "k3": -0.004,
}
#: straight camera of the warp: a plain pinhole, so that directions are exact
STRAIGHT = {"projection_type": "perspective", "width": 4000, "height": 3000, "focal": 0.6}
WARP = {
    "type": "polynomial", "width": 1920, "height": 1080,
    "x": [[1, 0, 0.9], [3, 0, 0.4]], "y": [[0, 1, 1.0], [2, 1, 0.05]],
    "camera": STRAIGHT,
}


def optics() -> None:
    valid = {
        "perspective": PERSPECTIVE, "fisheye": FISHEYE, "brown": BROWN,
        "fisheye_opencv_hero11": HERO11,
        "largeur_non_entiere": {**PERSPECTIVE, "width": 4000.5},
    }
    invalid = {
        "focale_en_pixels": ("focales dans [0,05 ; 20]", {**PERSPECTIVE, "focal": 1500}),
        "distorsion_non_inversible": ("aller-retour pixel, rayon, pixel", {**PERSPECTIVE, "focal": 0.5, "k1": -1.5, "k2": 0.0}),
        "projection_inconnue": ("projection connue", {**PERSPECTIVE, "projection_type": "equisolid"}),
        "focale_absente": ("champs obligatoires", {k: v for k, v in PERSPECTIVE.items() if k != "focal"}),
        "focale_en_texte": ("champs numériques", {**PERSPECTIVE, "focal": "0.73"}),
        "largeur_negative": ("width, height, focales > 0", {**PERSPECTIVE, "width": -4000}),
    }
    bad_warps = {
        "warp_puissance_11": ("puissances entières 0 à 9", {**WARP, "x": [[1, 0, 1.0], [11, 0, 0.001]]}),
        "warp_41_termes": ("40 termes au plus", {**WARP, "x": [[1, 0, 1.0]] + [[0, 0, 0.0]] * 40}),
        "warp_non_polynomial": ("warp polynomial", {**WARP, "type": "table"}),
        "warp_non_inversible": ("aller-retour à 50 % et 95 %", {**WARP, "x": [[1, 0, 1.0], [3, 0, -4.0]]}),
    }
    verdicts = []
    for name, camera in valid.items():
        write(f"optique/valides/{name}.json", {name: camera})
        verdicts.append({"fichier": f"valides/{name}.json", "genre": "camera", "verdict": "accepte"})
    write("optique/valides/warp.json", WARP)
    verdicts.append({"fichier": "valides/warp.json", "genre": "warp", "verdict": "accepte"})
    for name, (rule, camera) in invalid.items():
        write(f"optique/invalides/{name}.json", {name: camera})
        verdicts.append({"fichier": f"invalides/{name}.json", "genre": "camera", "verdict": "refuse", "regle": rule})
    for name, (rule, warp) in bad_warps.items():
        write(f"optique/invalides/{name}.json", warp)
        verdicts.append({"fichier": f"invalides/{name}.json", "genre": "warp", "verdict": "refuse", "regle": rule})
    name = "plusieurs_cameras_dont_une_invalide"
    write(f"optique/invalides/{name}.json", {"bonne": PERSPECTIVE, "mauvaise": {**PERSPECTIVE, "focal": 1500}})
    verdicts.append({"fichier": f"invalides/{name}.json", "genre": "camera", "verdict": "refuse", "regle": "fichier rejeté si une caméra est invalide"})
    write("optique/verdicts.json", {"cas": verdicts})
    directions()


def project(camera: dict, x: float, y: float, z: float) -> tuple:
    """Where a direction (x right, y down, z forward) shows, in OpenSfM units:
    offsets from the centre as fractions of the largest side, y downwards."""
    kind = camera["projection_type"]
    if kind.startswith("fisheye"):
        across = math.hypot(x, y)
        theta = math.atan2(across, z)
        t2 = theta * theta
        radius = theta * (1 + sum(camera.get(f"k{i}", 0.0) * t2**i for i in range(1, 5)))
        a, b = (radius * x / across, radius * y / across) if across else (0.0, 0.0)
        if kind == "fisheye":
            return camera["focal"] * a, camera["focal"] * b
        return camera["focal_x"] * a + camera["c_x"], camera["focal_y"] * b + camera["c_y"]
    a, b = x / z, y / z
    r2 = a * a + b * b
    radial = 1 + camera.get("k1", 0.0) * r2 + camera.get("k2", 0.0) * r2**2 + camera.get("k3", 0.0) * r2**3
    if kind == "perspective":
        return camera["focal"] * radial * a, camera["focal"] * radial * b
    p1, p2 = camera["p1"], camera["p2"]
    xd = a * radial + 2 * p1 * a * b + p2 * (r2 + 2 * a * a)
    yd = b * radial + p1 * (r2 + 2 * b * b) + 2 * p2 * a * b
    return camera["focal_x"] * xd + camera["c_x"], camera["focal_y"] * yd + camera["c_y"]


def angles(x: float, y: float, z: float) -> tuple:
    """(azimuth right of the axis, elevation above it) of x right, y down, z."""
    return math.degrees(math.atan2(x, z)), math.degrees(math.atan2(-y, math.hypot(x, z)))


#: directions looked at, as (azimuth, elevation) from the optical axis
LOOKS = [(0, 0), (20, 0), (-20, 0), (0, 15), (0, -15), (28, -18), (-28, 18), (12, -22), (-35, -10)]


def vector(azimuth: float, elevation: float) -> tuple:
    a, e = math.radians(azimuth), math.radians(elevation)
    return math.cos(e) * math.sin(a), -math.sin(e), math.cos(e) * math.cos(a)


def directions() -> None:
    cases = []
    for name, camera in (("fisheye_opencv_hero11", HERO11), ("brown", BROWN), ("perspective", PERSPECTIVE), ("fisheye", FISHEYE)):
        width, height = int(camera["width"]), int(camera["height"])
        size = max(width, height)
        points = []
        for azimuth, elevation in LOOKS:
            a, b = project(camera, *vector(azimuth, elevation))
            u, v = width / 2 + a * size, height / 2 + b * size
            if 0 <= u <= width and 0 <= v <= height:
                points.append({"u": round(u, 4), "v": round(v, 4), "azimut": azimuth, "site": elevation})
        cases.append({"fichier": f"valides/{name}.json", "photo": {"largeur": width, "hauteur": height}, "points": points})
    # a stretched picture is read the other way round: a pixel, then its direction
    width, height, straight = WARP["width"], WARP["height"], WARP["camera"]
    points = []
    for u, v in ((960, 540), (1500, 700), (300, 200), (1700, 150), (200, 950), (1100, 540)):
        x, y = u / width - 0.5, v / height - 0.5
        xs = sum(c * x**i * y**j for i, j, c in WARP["x"])
        ys = sum(c * x**i * y**j for i, j, c in WARP["y"])
        focal = straight["focal"] * max(straight["width"], straight["height"])
        azimuth, elevation = angles(xs * straight["width"] / focal, ys * straight["height"] / focal, 1.0)
        points.append({"u": u, "v": v, "azimut": round(azimuth, 6), "site": round(elevation, 6)})
    cases.append({"fichier": "valides/warp.json", "photo": {"largeur": width, "hauteur": height}, "points": points})
    write("optique/directions.json", {
        "convention": "u, v en pixels depuis le coin haut gauche ; azimut vers la droite et site vers le haut, en degrés, depuis l'axe optique",
        "tolerance_deg": 0.05,
        "cas": cases,
    })


# -- camera height ----------------------------------------------------------


def aim(east: float, north: float, up: float) -> list:
    """(azimuth, elevation) of a point seen from the camera."""
    return [round(math.degrees(math.atan2(east, north)) % 360, 7),
            round(math.degrees(math.atan2(up, math.hypot(east, north))), 7)]


def heights() -> None:
    cases = []
    for name, camera, stripe in (
        ("bande devant", 1.2, ((-1.0, 4.0), (1.0, 4.0), (0.3, 4.5))),
        ("bande sur le côté, caméra sur un toit", 2.3, ((3.0, 1.0), (3.0, 3.0), (3.5, 2.0))),
        ("bande en biais", 1.8, ((0.0, 5.0), (3.0, 5.0), (1.0, 5.5))),
    ):
        cases.append({"nom": name, "type": "bande", "largeur_m": 0.5,
                      "visees": [aim(e, n, -camera) for e, n in stripe], "attendu_m": camera})
    for name, camera, distance, size, ground in (
        ("potelet à 4 m", 1.5, 4.0, 1.1, 0.0),
        ("panneau à 7 m", 2.0, 7.0, 2.7, 0.0),
        ("objet sur un trottoir 12 cm plus haut", 1.4, 5.0, 1.0, 0.12),
    ):
        foot = aim(0.0, distance, ground - camera)
        top = aim(0.0, distance, ground + size - camera)
        cases.append({"nom": name, "type": "objet", "hauteur_objet_m": size, "pied": foot, "sommet": top,
                      "sol_m": ground, "attendu_m": camera})
    refused = [
        ("visée trop près de l'horizon", "too_high", [aim(-1, 40, -1.2), aim(1, 40, -1.2), aim(0, 41, -1.2)]),
        ("trois points sur le même bord", "same_edge", [aim(-1, 4, -1.2), aim(1, 4, -1.2), aim(0, 4, -1.2)]),
        ("bande trop lointaine", "too_far", [aim(-2, 14, -1.2), aim(2, 14, -1.2), aim(0, 14.5, -1.2)]),
    ]
    for name, reason, aims in refused:
        cases.append({"nom": name, "type": "bande", "largeur_m": 0.5, "visees": aims, "erreur": reason})
    write("hauteur/cas.json", {"tolerance_m": 0.001, "cas": cases})


# -- position fix -----------------------------------------------------------

LON, LAT = 2.4272, 48.8478


def metres_per_degree() -> tuple:
    p = math.radians(LAT)
    north = 111132.92 - 559.82 * math.cos(2 * p) + 1.175 * math.cos(4 * p)
    east = 111412.84 * math.cos(p) - 93.5 * math.cos(3 * p)
    return east, north


def at(east: float, north: float) -> list:
    """WGS84 position that many metres from the reference point."""
    per_east, per_north = metres_per_degree()
    return [round(LON + east / per_east, 9), round(LAT + north / per_north, 9)]


def mark(east, north, shift_east, shift_north, t=None) -> dict:
    lon, lat = at(east, north)
    return {"lon": lon, "lat": lat, "e": shift_east, "n": shift_north, "t": t}


def fixes() -> None:
    two = [mark(0, 0, 1.0, 0.0, 0), mark(0, 50, 3.0, 2.0, 100)]
    shift = lambda name, marks, east, north, t, result: {
        "nom": name, "reperes": marks, "position": at(east, north), "t": t, "attendu": result}
    cases = [
        shift("entre deux repères, au temps", two, 0, 25, 50, [2.0, 1.0]),
        shift("au quart du temps, où qu'on soit", two, 0, 40, 25, [1.5, 0.5]),
        shift("avant le premier : le premier seul", two, 0, -20, -300, [1.0, 0.0]),
        shift("après le dernier : le dernier seul", two, 0, 60, 400, [3.0, 2.0]),
        shift("plus de 600 s après", two, 0, 50, 701, None),
        shift("à plus de 200 m", two, 0, 400, 50, None),
        shift("sans heure : les plus proches pèsent le plus",
              [mark(0, 10, 4.0, 0.0), mark(0, -20, -1.0, 5.0)], 0, 0, None,
              [round((4.0 / 100 - 1.0 / 400) / (1 / 100 + 1 / 400), 4), round((5.0 / 400) / (1 / 100 + 1 / 400), 4)]),
        shift("aucun repère", [], 0, 0, 50, None),
    ]
    measures = []
    for name, east, north in (("vers le sud-est", 1.42, -0.85), ("plein ouest", -3.0, 0.0), ("nord", 0.0, 2.5)):
        measures.append({"nom": name, "calcule": at(5, 5), "vrai": at(5 + east, 5 + north), "attendu": [east, north]})
    here = [mark(0, 0, 3.0, 1.0, 0)]
    priority = lambda name, marks, tagged, rtk, t, result: {
        "nom": name, "reperes": marks, "position": at(0, 0), "t": t, "tag": tagged, "rtk": rtk, "attendu": result}
    priorities = [
        priority("tag seul", [], [1.42, -0.85], False, 0, [1.42, -0.85]),
        priority("repères locaux : ils remplacent le tag, sans cumul", here, [1.42, -0.85], False, 0, [3.0, 1.0]),
        priority("repères locaux hors de portée : le tag ne revient pas", here, [1.42, -0.85], False, 5000, None),
        priority("position RTK : laissée telle quelle", [], [1.42, -0.85], True, 0, [0.0, 0.0]),
        priority("ni repère ni tag", [], None, False, 0, None),
    ]
    write("recalage/cas.json", {
        "portee_m": 200, "portee_s": 600, "tolerance_m": 0.01,
        "decalages": cases, "mesures": measures, "priorites": priorities,
    })


def fixed_accuracies() -> None:
    """Accuracy written with the pictures a fix moves.

    Stops 80 m and 100 s apart. With shifts 0, 2 and 0 to the east, each stop
    predicted from the two others misses by 2 m.
    """
    def stops_(*east: float) -> list:
        return [mark(0, 80 * i, shift, 0.0, 100 * i) for i, shift in enumerate(east)]

    cases = [
        {"nom": name, "reperes": stops_(*east), "attendu": expected_}
        for name, east, expected_ in (
            ("deux arrêts : l'écart ne se mesure pas", (1.0, 1.0), None),
            ("trois arrêts d'accord : jamais mieux que 0,5 m", (1.0, 1.0, 1.0), {"h_m": 0.5, "residu_m": 0.0}),
            ("trois arrêts en désaccord : l'écart médian", (0.0, 2.0, 0.0), {"h_m": 2.0, "residu_m": 2.0}),
            ("au centimètre", (0.0, 1.2345, 0.0), {"h_m": 1.23, "residu_m": 1.23}),
            ("écart de plus de 30 m : la précision GPS reste", (-20.0, 20.0, -20.0), None),
        )
    ]
    write("recalage/precision.json", {"tolerance_m": 0.01, "cas": cases})


# -- route ------------------------------------------------------------------


def road(*legs, step=5, start=0.0, clock=0) -> list:
    """Pictures every ``step`` metres, one metre per second, leg after leg.

    :param legs: (metres to the east, metres to the north)
    """
    east, north, time = start, 0.0, clock
    pictures = [at(east, north) + [time]]
    for leg_east, leg_north in legs:
        count = int(math.hypot(leg_east, leg_north) // step)
        for index in range(1, count + 1):
            part = index / count
            pictures.append(at(east + leg_east * part, north + leg_north * part) + [time + index * step])
        east, north, time = east + leg_east, north + leg_north, time + count * step
    return pictures


def milestone(portion: int, distance: float, after_turn: bool = False) -> dict:
    return {"portion": portion, "distance_m": distance, "apres_virage": after_turn}


def routes() -> None:
    straight = road((600, 0))
    two = road((300, 0)) + road((300, 0), start=400.0, clock=305)
    silent = road((300, 0)) + road((300, 0), start=300.0, clock=1000)
    cut = {
        "portions": [61, 61],
        "jalons": [milestone(0, 0), milestone(0, 175), milestone(0, 300),
                   milestone(1, 300), milestone(1, 475), milestone(1, 600)],
    }
    shapes = [
        {"nom": "rue droite de 600 m", "photos": straight, "portions": [121],
         "jalons": [milestone(0, d) for d in (0, 175, 350, 525, 600)]},
        {"nom": "saut de 100 m : deux portions, le saut ne compte pas", "photos": two, **cut},
        {"nom": "plus de dix minutes sans photo : deux portions", "photos": silent, **cut},
        {"nom": "virage à angle droit : un jalon proposé juste après", "photos": road((80, 0), (0, 220)),
         "portions": [61],
         "jalons": [milestone(0, 0), milestone(0, 100, True), milestone(0, 175), milestone(0, 300)]},
    ]
    near = lambda distance, east=1.0, north=0.0: {"photo": distance // 5, "e": east, "n": north}
    states = lambda found: {str(distance // 5): state for distance, state in found.items()}
    covered = [
        {"nom": "deux repères à 150 m : encadré entre eux, prolongé de part et d'autre, rien au-delà de 200 m",
         "photos": straight, "reperes": [near(100), near(250)],
         "etats": states({10: "prolonge", 50: "prolonge", 150: "encadre", 200: "encadre",
                          300: "prolonge", 440: "prolonge", 460: "non", 600: "non"})},
        {"nom": "deux repères à 350 m : prolongé, jamais encadré", "photos": straight,
         "reperes": [near(50), near(400)], "etats": states({150: "prolonge", 225: "prolonge"})},
    ]
    four = [list(picture) for picture in road((15, 0))]
    tagged = {
        "nom": "sans repère local : ce que disent les tags", "photos": four, "reperes": [],
        "rtk": [0], "tags": {"1": 2, "2": 1},
        "etats": {"0": "rtk", "1": "encadre", "2": "prolonge", "3": "non"},
    }
    doubtful = [
        {"nom": "un repère à 5 m de ce que disent les autres", "photos": straight,
         "reperes": [near(0), near(150), near(300, 6.0), near(450), near(600)], "a_verifier": [2]},
        {"nom": "repères qui s'accordent", "photos": straight,
         "reperes": [near(0), near(150, 1.2), near(300), near(450, 0.8)], "a_verifier": []},
    ]
    # the tag is on a picture, by its number; the milestones are counted from 1
    accepted = [
        {"nom": "le jalon le plus proche de la photo qui porte le tag", "photos": straight,
         "reperes": [], "passes": [38], "passes_attendus": [2]},
        {"nom": "un jalon qui a son repère est calé, pas accepté", "photos": straight,
         "reperes": [near(175)], "passes": [36], "passes_attendus": []},
        {"nom": "le jalon de la même portion, même si un autre est aussi près", "photos": two,
         "reperes": [], "passes": [61], "passes_attendus": [4]},
    ]
    write("route/cas.json", {
        "jalons_m": 175, "encadrement_m": 200, "coupure_m": 50, "coupure_s": 600, "tolerance_m": 5,
        "parcours": shapes, "couverture": covered + [tagged], "reperes_douteux": doubtful,
        "jalons_passes": accepted,
    })


# -- point of the ground aimed at ------------------------------------------


def ground() -> None:
    """Distance of an aimed point of the ground, and crossing of two aims.

    The terrain is a slope from the camera, with a step for a kerb: the expected
    distances are those of a straight line meeting it, not of a sampled one.
    """
    flat = math.radians(11.402)
    distances = [
        {"nom": name, "hauteur_m": height, "site": site, "terrain": terrain, **result}
        for name, height, site, terrain, result in (
            ("sol plat", 1.2, -11.402, {"pente": 0.0}, {"distance_m": 1.2 / math.tan(flat)}),
            ("rue qui monte de 8 %", 1.2, -11.402, {"pente": 0.08}, {"distance_m": 1.2 / (math.tan(flat) + 0.08)}),
            ("rue qui descend de 8 %", 1.2, -11.402, {"pente": -0.08}, {"distance_m": 1.2 / (math.tan(flat) - 0.08)}),
            ("trottoir de 15 cm à 3 m", 1.2, -11.402, {"pente": 0.0, "marche": [3.0, 0.15]},
             {"distance_m": 1.05 / math.tan(flat)}),
            ("2,5 degrés sous l'horizon", 1.2, -2.5, {"pente": 0.0},
             {"distance_m": 1.2 / math.tan(math.radians(2.5))}),
            ("moins de 2 degrés sous l'horizon", 1.2, -1.5, {"pente": 0.0}, {"erreur": "too_flat"}),
            ("au-dessus de l'horizon", 1.2, 3.0, {"pente": 0.0}, {"erreur": "too_flat"}),
            ("sans altitude", 1.2, -11.402, None, {"erreur": "no_altitude"}),
            ("sol à plus de 40 m", 2.0, -2.5, {"pente": 0.0}, {"erreur": "not_reached"}),
        )
    ]
    for case in distances:
        if "distance_m" in case:
            case["distance_m"] = round(case["distance_m"], 3)

    def bearing(east: float, north: float) -> float:
        return round(math.degrees(math.atan2(east, north)) % 360, 6)

    crossings = []
    for name, second, target, result in (
        ("objet sur le côté", (0.0, 8.0), (5.0, 4.0), None),
        ("objet de l'autre côté", (0.0, 8.0), (-6.0, 12.0), None),
        ("prises de vue trop proches", (0.0, 0.5), (5.0, 4.0), "too_close"),
        ("visées trop parallèles", (0.0, 8.0), (0.5, 60.0), "too_parallel"),
        ("croisement à plus de 250 m", (80.0, 0.0), (40.0, 300.0), "too_far"),
    ):
        crossings.append({
            "nom": name, "premiere": at(0, 0), "seconde": at(*second),
            "azimuts": [bearing(*target), bearing(target[0] - second[0], target[1] - second[1])],
            **({"attendu": at(*target)} if result is None else {"erreur": result}),
        })
    crossings.append({"nom": "visées qui s'écartent", "premiere": at(0, 0), "seconde": at(0, 8),
                      "azimuts": [bearing(-5, 4), bearing(5, 4)], "erreur": "diverging"})
    write("sol/cas.json", {
        "pas_m": 0.5, "portee_m": 40.0, "tolerance_distance_m": 0.002, "tolerance_position_m": 0.05,
        "distances": distances, "croisements": crossings,
    })


# -- screens ----------------------------------------------------------------


def screens() -> None:
    """What both extensions show alike; the layout stays free."""
    write("ecrans/ecrans.json", {
        "recalage": {
            "jalons": {
                "cale": {"libelle": "calé", "couleur": "#1f9d55"},
                "a_faire": {"libelle": "à faire", "couleur": "#f08c00"},
                "passe": {"libelle": "accepté sans repère", "couleur": "#8a8a8a"},
            },
            "parcours": {
                "encadre": {"libelle": "encadré par deux repères", "couleur": "#1f9d55"},
                "prolonge": {"libelle": "prolongé d'un seul côté", "couleur": "#f08c00"},
                "non_recale": {"libelle": "non recalé", "couleur": "#d63a2f"},
            },
            "libelles": {
                "un_repere": "repère posé, décalage {metres} m",
                "plusieurs_reperes": "{nombre} repères, décalage {metres} m",
                "par_les_voisins": "calé par les repères voisins",
                "virage": "conseillé après un virage",
                "a_verifier": "à vérifier",
                "prochain": "Prochain à faire : {numero}",
                "rien": "Rien à faire",
                "passer": "Passer ce jalon",
                "reprendre": "Reprendre ce jalon",
                "retirer": "Retirer le repère",
                "pointer": "Pointer sur la carte",
            },
            "couleurs": {"visee": "#d500f9", "selection": "#d500f9", "visee_en_cours": "#ffd400"},
            "gestes": {"portee_du_clic_px": 14, "accrochage_px": 12, "demi_cote_du_zoom_m": 12.0},
            "ecart_refuse_m": 30.0,
        },
        "hauteur": {
            "methodes": ["Bande piétonne", "Objet connu", "Saisie au mètre"],
            "largeur_bande_m": 0.5,
            "hauteur_objet_m": 1.0,
        },
        "objectif": {"lignes": ["Objectif", "Tangage et roulis"]},
    })


def manifest() -> None:
    files = sorted(
        p for p in ROOT.rglob("*")
        if p.is_file() and p.name != "MANIFESTE.json" and "__pycache__" not in p.parts
    )
    write("MANIFESTE.json", {
        "contrat": 2,
        "sha256": {
            p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for p in files
        },
    })


if __name__ == "__main__":
    tag_cases()
    new_tag_cases()
    match_cases()
    annotation_cases()
    publication_cases()
    kept_cases()
    optics()
    heights()
    fixes()
    fixed_accuracies()
    routes()
    ground()
    screens()
    manifest()
    print("contrat/ written")
