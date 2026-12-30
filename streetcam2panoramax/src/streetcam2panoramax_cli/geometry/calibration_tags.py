#! python3  # noqa: E265

"""Calibrations a picture carries: tags, then what the camera itself recorded.

StreetCam2Panoramax establishes the tilt of each picture, the height of the
camera and the position fix, and sends them as Panoramax tags: compact JSON with
a version, ``v``. A tag which cannot be read, or of a version unknown here, is
left aside with the reason, never guessed at.

The tilt has several possible sources. The first one which gives a value is the
only one used: they are never added up.

The reference cases of both extensions are in ``contrat/``. This module needs
neither QGIS nor Qt, so that the other extension can run the same code.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass

ATTITUDE = "camera:attitude"
HEIGHT = "camera:height"
SHIFT = "position:shift"
LANDMARK = "position:landmark"
KEYS = (ATTITUDE, HEIGHT, SHIFT, LANDMARK)

#: Version of the tags read here.
VERSION = 1
MAX_CHARS = 2048
MAX_TILT_DEG = 45.0
HEIGHT_RANGE_M = (0.5, 5.0)
MAX_SHIFT_M = 30.0
#: Statuses of a height somebody measured: any other one asks for a check.
CHECKED_STATUSES = ("etalonnee", "saisie")

#: Why a tag is left aside.
TOO_LONG = "too_long"
UNREADABLE = "unreadable"
UNKNOWN_VERSION = "unknown_version"
MISSING = "missing"
OUT_OF_RANGE = "out_of_range"
CONFLICT = "conflict"

#: Where the tilt of a picture comes from, after the ``camera:attitude`` tag.
PERS = "pers"
#: EXIF/XMP fields of each angle, in the order the Panoramax server reads them,
#: so that a tag made from them says the same as ``pers:``. Each angle has its
#: own: pitch may come from one and roll from the other.
EXIF_PITCH = ("Xmp.Camera.Pitch", "Xmp.GPano.PosePitchDegrees")
EXIF_ROLL = ("Xmp.Camera.Roll", "Xmp.GPano.PoseRollDegrees")


@dataclass(frozen=True)
class Attitude:
    """Tilt of a picture, in degrees, with the signs of :mod:`logic.tilt`."""

    pitch: float
    roll: float
    #: ``camera:attitude``, ``pers`` or the EXIF/XMP key it was read from
    origin: str
    #: what the tag says established it: ``gopro``, ``image``, ``saisie``, ``exif``
    source: str = ""
    uncertainty: float | None = None


@dataclass(frozen=True)
class Height:
    meters: float
    method: str = ""
    status: str = ""
    measures: int = 0
    spread: float | None = None

    @property
    def checked(self) -> bool:
        return self.status in CHECKED_STATUSES


@dataclass(frozen=True)
class Shift:
    """What to add to the published shooting position, in meters."""

    east: float
    north: float
    reference: str = ""
    origin: str = ""  # "repere" or "interpole"
    set_id: str = ""


@dataclass(frozen=True)
class Landmark:
    """A landmark a shift comes from: provenance, not a measure to redo."""

    id: str
    computed: tuple  # (lon, lat)
    true: tuple  # (lon, lat)
    photo: str = ""
    time: str = ""
    reference: str = ""
    set_id: str = ""


@dataclass(frozen=True)
class Problem:
    """A tag left aside, and why."""

    key: str
    reason: str
    detail: str = ""  # the field at fault, when there is one


@dataclass(frozen=True)
class Calibration:
    """What a picture says of itself."""

    attitude: Attitude | None = None
    height: Height | None = None
    shift: Shift | None = None
    landmarks: tuple = ()
    problems: tuple = ()


class _Refused(Exception):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(reason, detail)
        self.reason, self.detail = reason, detail


def tag_values(properties: dict, key: str) -> list:
    """Every value of a tag of a picture: a key may be given several times."""
    found = []
    for item in properties.get("semantics") or []:
        # a key may say where the tag comes from: "source|key"
        if str(item.get("key", "")).rsplit("|", 1)[-1] == key:
            found.append(str(item.get("value", "")))
    return found


def _content(value: str) -> dict:
    if len(value) > MAX_CHARS:
        raise _Refused(TOO_LONG)
    try:
        content = json.loads(value)
    except ValueError:
        raise _Refused(UNREADABLE) from None
    if not isinstance(content, dict):
        raise _Refused(UNREADABLE)
    if type(content.get("v")) is not int or content["v"] != VERSION:
        raise _Refused(UNKNOWN_VERSION, str(content.get("v")))
    return content


def _finite(value) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


def _number(content: dict, name: str, low: float, high: float) -> float:
    value = content.get(name)
    if not _finite(value):
        raise _Refused(MISSING, name)
    if not low <= value <= high:
        raise _Refused(OUT_OF_RANGE, name)
    return float(value)


def _optional(content: dict, name: str) -> float | None:
    """A positive number which may be absent; unreadable, it is as if absent."""
    value = content.get(name)
    return float(value) if _finite(value) and value >= 0 else None


def _text(content: dict, name: str) -> str:
    value = content.get(name)
    return value if isinstance(value, str) else ""


def _attitude(content: dict) -> Attitude:
    return Attitude(
        pitch=_number(content, "tangage", -MAX_TILT_DEG, MAX_TILT_DEG),
        roll=_number(content, "roulis", -MAX_TILT_DEG, MAX_TILT_DEG),
        origin=ATTITUDE,
        source=_text(content, "source"),
        uncertainty=_optional(content, "incertitude"),
    )


def _height(content: dict) -> Height:
    return Height(
        meters=_number(content, "m", *HEIGHT_RANGE_M),
        method=_text(content, "methode"),
        status=_text(content, "statut"),
        measures=int(_optional(content, "mesures") or 0),
        spread=_optional(content, "ecart"),
    )


def _shift(content: dict) -> Shift:
    east = _number(content, "e", -MAX_SHIFT_M, MAX_SHIFT_M)
    north = _number(content, "n", -MAX_SHIFT_M, MAX_SHIFT_M)
    if math.hypot(east, north) > MAX_SHIFT_M:
        raise _Refused(OUT_OF_RANGE, "e, n")
    return Shift(
        east,
        north,
        reference=_text(content, "ref"),
        origin=_text(content, "origine"),
        set_id=_text(content, "jeu"),
    )


def _position(content: dict, name: str) -> tuple:
    value = content.get(name)
    if not (isinstance(value, list) and len(value) == 2 and all(map(_finite, value))):
        raise _Refused(MISSING, name)
    lon, lat = float(value[0]), float(value[1])
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise _Refused(OUT_OF_RANGE, name)
    return lon, lat


def _landmark(content: dict) -> Landmark:
    name = _text(content, "id")
    if not name:
        raise _Refused(MISSING, "id")
    return Landmark(
        id=name,
        computed=_position(content, "calcule"),
        true=_position(content, "vrai"),
        photo=_text(content, "photo"),
        time=_text(content, "heure"),
        reference=_text(content, "ref"),
        set_id=_text(content, "jeu"),
    )


def _read_all(properties: dict, key: str, parse, problems: list) -> list:
    found = []
    for value in tag_values(properties, key):
        try:
            found.append(parse(_content(value)))
        except _Refused as refused:
            problems.append(Problem(key, refused.reason, refused.detail))
    return found


def _single(properties: dict, key: str, parse, problems: list):
    """The one value of a tag, none when two readable ones say different things."""
    found = dict.fromkeys(_read_all(properties, key, parse, problems))
    if len(found) > 1:
        problems.append(Problem(key, CONFLICT))
        return None
    return next(iter(found), None)


def _written(value) -> float | None:
    """An angle written as a number or a fraction, else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        top, _, bottom = str(value).partition("/")
        angle = float(top) / float(bottom or 1)
    except (ValueError, ZeroDivisionError):
        return None
    return angle if math.isfinite(angle) else None


def _angle(value) -> float | None:
    """A plausible tilt angle, else None."""
    angle = _written(value)
    if angle is None:
        return None
    # some cameras publish angles between 0 and 360 degrees: 348.5 means -11.5
    angle = (angle + 180.0) % 360.0 - 180.0
    return angle if abs(angle) <= MAX_TILT_DEG else None


def _first_written(exif: dict, keys: tuple) -> tuple:
    """(key, raw value) of the first field holding a number, else (None, None)."""
    for key in keys:
        if _written(exif.get(key)) is not None:
            return key, exif[key]
    return None, None


def _recorded_attitude(properties: dict) -> Attitude | None:
    """Tilt published by the instance, else written by the camera."""
    pitch = _angle(properties.get("pers:pitch"))
    roll = _angle(properties.get("pers:roll"))
    origin = PERS
    if pitch is None and roll is None:
        exif = properties.get("exif") or {}
        pitch_key, raw_pitch = _first_written(exif, EXIF_PITCH)
        roll_key, raw_roll = _first_written(exif, EXIF_ROLL)
        pitch, roll = _angle(raw_pitch), _angle(raw_roll)
        origin = pitch_key if pitch is not None else roll_key
    if pitch is None and roll is None:
        return None
    return Attitude(pitch or 0.0, roll or 0.0, origin)


def read(properties: dict) -> Calibration:
    """Calibrations of a picture, from the properties of its STAC item.

    The tilt is the one of the tag, else ``pers:pitch`` and ``pers:roll``, else
    the EXIF/XMP fields.
    """
    problems: list = []
    attitude = _single(properties, ATTITUDE, _attitude, problems)
    return Calibration(
        attitude=attitude or _recorded_attitude(properties),
        height=_single(properties, HEIGHT, _height, problems),
        shift=_single(properties, SHIFT, _shift, problems),
        landmarks=tuple(_read_all(properties, LANDMARK, _landmark, problems)),
        problems=tuple(problems),
    )
