#! python3  # noqa: E265

"""Position fix of a campaign: the calculations, without QGIS.

StreetCam2Panoramax copies this file as it is, so it imports nothing but the
standard library. Positions are (longitude, latitude) in WGS84, shifts are
(east, north) in meters.

A landmark is a mark of the ground seen in a picture and found again on a map or
an orthophotograph. The gap between where it is and where the picture puts it
moves the shooting positions around. A landmark set aside is kept, and counts
for nothing.

A GNSS error drifts with time more than with place. A landmark only holds within
``REACH_M`` and ``REACH_S`` of the picture it was measured from, and between two
of them the shift goes from one to the other as the clock does: two passes in the
same street keep each its own. Pictures without a time fall back on distance,
the nearest landmarks weighing the most.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from statistics import median

#: how far from a landmark its shift still holds, in meters
REACH_M = 200.0
#: how long before or after its picture a landmark still holds, in seconds
REACH_S = 600.0
#: landmarks shot this close in time and place are one stop, checked together
SAME_STOP_S = 10.0
SAME_STOP_M = 30.0
NO_SHIFT = (0.0, 0.0)
#: kind of the landmarks measured on a mark of the ground
GROUND_MARK = "marque_au_sol"

# -- distances on the WGS84 ellipsoid (Vincenty) ----------------------------

_A = 6378137.0
_F = 1 / 298.257223563
_B = _A * (1 - _F)


def _series(cos2_alpha: float) -> tuple[float, float]:
    """Coefficients A and B of Vincenty for an azimuth at the equator."""
    u2 = cos2_alpha * (_A * _A - _B * _B) / (_B * _B)
    big_a = 1 + u2 / 16384 * (4096 + u2 * (-768 + u2 * (320 - 175 * u2)))
    big_b = u2 / 1024 * (256 + u2 * (-128 + u2 * (74 - 47 * u2)))
    return big_a, big_b


def _delta_sigma(big_b: float, sigma: float, cos_2m: float) -> float:
    sin_s, cos_s = math.sin(sigma), math.cos(sigma)
    inner = cos_s * (-1 + 2 * cos_2m**2) - big_b / 6 * cos_2m * (
        -3 + 4 * sin_s**2
    ) * (-3 + 4 * cos_2m**2)
    return big_b * sin_s * (cos_2m + big_b / 4 * inner)


def inverse(first: tuple, second: tuple) -> tuple[float, float]:
    """(distance in meters, bearing in radians) from a position to another."""
    u1 = math.atan((1 - _F) * math.tan(math.radians(first[1])))
    u2 = math.atan((1 - _F) * math.tan(math.radians(second[1])))
    turn = math.radians(second[0] - first[0])
    sin_u1, cos_u1 = math.sin(u1), math.cos(u1)
    sin_u2, cos_u2 = math.sin(u2), math.cos(u2)
    lam = turn
    for _ in range(100):
        sin_l, cos_l = math.sin(lam), math.cos(lam)
        across = cos_u2 * sin_l
        along = cos_u1 * sin_u2 - sin_u1 * cos_u2 * cos_l
        sin_s = math.hypot(across, along)
        if sin_s == 0.0:
            return 0.0, 0.0
        cos_s = sin_u1 * sin_u2 + cos_u1 * cos_u2 * cos_l
        sigma = math.atan2(sin_s, cos_s)
        sin_alpha = cos_u1 * cos_u2 * sin_l / sin_s
        cos2_alpha = 1 - sin_alpha**2
        cos_2m = cos_s - 2 * sin_u1 * sin_u2 / cos2_alpha if cos2_alpha else 0.0
        c = _F / 16 * cos2_alpha * (4 + _F * (4 - 3 * cos2_alpha))
        previous = lam
        lam = turn + (1 - c) * _F * sin_alpha * (
            sigma + c * sin_s * (cos_2m + c * cos_s * (-1 + 2 * cos_2m**2))
        )
        if abs(lam - previous) < 1e-12:
            break
    big_a, big_b = _series(cos2_alpha)
    distance = _B * big_a * (sigma - _delta_sigma(big_b, sigma, cos_2m))
    return distance, math.atan2(across, along)


def direct(origin: tuple, distance: float, bearing: float) -> tuple[float, float]:
    """The position that many meters away from another, in a direction."""
    u1 = math.atan((1 - _F) * math.tan(math.radians(origin[1])))
    sin_u1, cos_u1 = math.sin(u1), math.cos(u1)
    sin_b, cos_b = math.sin(bearing), math.cos(bearing)
    sigma1 = math.atan2(math.tan(u1), cos_b)
    sin_alpha = cos_u1 * sin_b
    cos2_alpha = 1 - sin_alpha**2
    big_a, big_b = _series(cos2_alpha)
    sigma = distance / (_B * big_a)
    for _ in range(100):
        cos_2m = math.cos(2 * sigma1 + sigma)
        previous = sigma
        sigma = distance / (_B * big_a) + _delta_sigma(big_b, sigma, cos_2m)
        if abs(sigma - previous) < 1e-12:
            break
    cos_2m = math.cos(2 * sigma1 + sigma)
    sin_s, cos_s = math.sin(sigma), math.cos(sigma)
    base = sin_u1 * sin_s - cos_u1 * cos_s * cos_b
    lat = math.atan2(
        sin_u1 * cos_s + cos_u1 * sin_s * cos_b,
        (1 - _F) * math.hypot(sin_alpha, base),
    )
    lam = math.atan2(sin_s * sin_b, cos_u1 * cos_s - sin_u1 * sin_s * cos_b)
    c = _F / 16 * cos2_alpha * (4 + _F * (4 - 3 * cos2_alpha))
    turn = lam - (1 - c) * _F * sin_alpha * (
        sigma + c * sin_s * (cos_2m + c * cos_s * (-1 + 2 * cos_2m**2))
    )
    return origin[0] + math.degrees(turn), math.degrees(lat)


def offset(origin: tuple, point: tuple) -> tuple[float, float]:
    """(east, north) meters from a position to another."""
    distance, bearing = inverse(origin, point)
    return distance * math.sin(bearing), distance * math.cos(bearing)


def moved(position: tuple, shift: tuple) -> tuple[float, float]:
    """A position moved by meters to the east and to the north."""
    east, north = shift
    if not east and not north:
        return position[0], position[1]
    return direct(position, math.hypot(east, north), math.atan2(east, north))


@dataclass(frozen=True)
class Landmark:
    """A measure: the shift to apply around a shooting position."""

    lon: float  # shooting position, as published
    lat: float
    east: float  # shift, in meters
    north: float
    picture_id: str = ""
    time: float | None = None  # when the picture was shot, epoch seconds
    reference: str = ""  # name of the data the true position was pointed on
    #: its name among those of the campaign, given when it is first written
    id: str = field(default="", compare=False)
    kind: str = GROUND_MARK
    #: where the picture put the mark, and where it is: (lon, lat)
    computed: tuple | None = field(default=None, compare=False)
    true: tuple | None = field(default=None, compare=False)
    active: bool = True
    #: (x, y) of the mark in the picture, fractions from its top left corner
    pixel: tuple | None = field(default=None, compare=False)


#: best accuracy claimed for a position after a fix, in meters
MIN_FIXED_ACCURACY_M = 0.5
#: a larger gap says nothing of a position: the largest shift a tag may carry
MAX_RESIDUAL_M = 30.0


def parse_time(text) -> float | None:
    """Epoch seconds of an ISO date and time, None when it is not one."""
    value = str(text or "").replace("Z", "+00:00")
    if len(value) < 16 or "T" not in value and " " not in value:
        return None
    try:
        taken = datetime.fromisoformat(value)
    except ValueError:
        return None
    if taken.tzinfo is None:
        taken = taken.replace(tzinfo=timezone.utc)
    return taken.timestamp()


def tag_shift(shift, rtk: bool = False) -> tuple[float, float]:
    """(east, north) a shift tag asks for, none on an RTK position.

    :param shift: (east, north) read in the tags, None when there is none
    """
    if shift is None or rtk:
        return NO_SHIFT
    return shift[0], shift[1]


def shift_for(
    position: tuple,
    time: float | None,
    landmarks: list,
    tagged=None,
    rtk: bool = False,
) -> tuple[float, float] | None:
    """Shift of a shooting position, None when it is not fixed here.

    Landmarks of the campaign replace what the pictures carry: the two are never
    added up.
    """
    if rtk:
        return NO_SHIFT
    if active(landmarks):
        return shift_at(landmarks, position, time)
    shift = tag_shift(tagged)
    return shift if any(shift) else None


def measure(
    shot: tuple,
    computed: tuple,
    true: tuple,
    picture_id: str = "",
    time: float | None = None,
    reference: str = "",
    pixel: tuple | None = None,
) -> Landmark:
    """A landmark from where the picture put it and where it really is.

    :param shot: published shooting position of the picture
    :param computed: position computed from that published shooting position
    :param true: position pointed on the map
    :param time: when the picture was shot, epoch seconds
    """
    east, north = offset(computed, true)
    return Landmark(
        shot[0],
        shot[1],
        east,
        north,
        picture_id,
        time,
        reference,
        computed=(computed[0], computed[1]),
        true=(true[0], true[1]),
        pixel=pixel,
    )


def active(landmarks: list) -> list:
    """The landmarks which count: those nobody set aside."""
    return [mark for mark in landmarks if mark.active]


def references(landmarks: list) -> str:
    """What the landmarks of a campaign were pointed on."""
    used = active(landmarks)
    return " ; ".join(dict.fromkeys(m.reference for m in used if m.reference))


def _distance(mark: Landmark, position: tuple) -> float:
    return inverse(position, (mark.lon, mark.lat))[0]


def _mean(marks: list) -> tuple[float, float]:
    return (
        sum(m.east for m in marks) / len(marks),
        sum(m.north for m in marks) / len(marks),
    )


def shift_at(
    landmarks: list, position: tuple, time: float | None = None
) -> tuple[float, float] | None:
    """Shift to apply to a shooting position, None when no landmark reaches it.

    :param time: when the picture was shot, epoch seconds
    """
    landmarks = active(landmarks)
    if time is not None:
        timed = [
            m for m in landmarks if m.time is not None and abs(m.time - time) <= REACH_S
        ]
        if timed:
            return _in_time(timed, position, time)
    total = east = north = 0.0
    for mark in landmarks:
        # a landmark of another moment says nothing of this one
        if time is not None and mark.time is not None:
            continue
        distance = _distance(mark, position)
        if distance > REACH_M:
            continue
        weight = 1.0 / max(distance, 5.0) ** 2
        total += weight
        east += weight * mark.east
        north += weight * mark.north
    if not total:
        return None
    return east / total, north / total


def _in_time(
    landmarks: list, position: tuple, time: float
) -> tuple[float, float] | None:
    """From the landmarks before and after a moment, as the clock goes."""
    before = [m for m in landmarks if m.time <= time]
    after = [m for m in landmarks if m.time >= time]
    ends = []
    if before:
        last = max(m.time for m in before)
        ends.append([m for m in before if last - m.time <= SAME_STOP_S])
    if after:
        first = min(m.time for m in after)
        ends.append([m for m in after if m.time - first <= SAME_STOP_S])
    if all(_distance(m, position) > REACH_M for end in ends for m in end):
        return None
    if len(ends) == 1:
        return _mean(ends[0])
    early, late = ends
    start = sum(m.time for m in early) / len(early)
    stop = sum(m.time for m in late) / len(late)
    part = 0.0 if stop <= start else min(max((time - start) / (stop - start), 0), 1)
    (e0, n0), (e1, n1) = _mean(early), _mean(late)
    return e0 + (e1 - e0) * part, n0 + (n1 - n0) * part


def stops(landmarks: list) -> list:
    """Landmarks grouped by where and when they were measured from."""
    groups: list = []
    for mark in sorted(
        active(landmarks), key=lambda m: (m.time is None, m.time or 0.0)
    ):
        where = (mark.lon, mark.lat)
        for group in groups:
            first = group[0]
            together = (first.time is None) == (mark.time is None) and (
                mark.time is None or abs(mark.time - first.time) <= SAME_STOP_S
            )
            if together and _distance(first, where) <= SAME_STOP_M:
                group.append(mark)
                break
        else:
            groups.append([mark])
    return groups


def check(landmarks: list) -> tuple[list, int]:
    """How well each stop is found again from the others.

    Each in turn is left out and its shift predicted by the rest, which says
    how good the fix is between the landmarks. It takes three stops.

    :return: (gap in meters, stop) for those the others reach, and the number of
        those they do not
    """
    groups = stops(landmarks)
    if len(groups) < 3:
        return [], 0
    found, alone = [], 0
    for index, group in enumerate(groups):
        others = [m for i, g in enumerate(groups) if i != index for m in g]
        where = (group[0].lon, group[0].lat)
        predicted = shift_at(others, where, group[0].time)
        if predicted is None:
            alone += 1
            continue
        east, north = _mean(group)
        found.append((math.hypot(predicted[0] - east, predicted[1] - north), group[0]))
    return found, alone


def fixed_accuracy(landmarks: list) -> tuple[float, float] | None:
    """(``h_m``, ``residu_m``) of the positions a fix gives, in meters, to the
    centimeter.

    The gap is the median of those :func:`check` measures. None when it cannot
    be measured, or is beyond ``MAX_RESIDUAL_M``: the accuracy of the GPS then
    stands.
    """
    gaps = [gap for gap, _stop in check(landmarks)[0]]
    if not gaps:
        return None
    residual = median(gaps)
    if residual > MAX_RESIDUAL_M:
        return None
    return round(max(residual, MIN_FIXED_ACCURACY_M), 2), round(residual, 2)


def summary(landmarks: list) -> tuple[float, float, float]:
    """(mean east, mean north, largest departure from the mean), in meters."""
    landmarks = active(landmarks)
    if not landmarks:
        return 0.0, 0.0, 0.0
    east = sum(mark.east for mark in landmarks) / len(landmarks)
    north = sum(mark.north for mark in landmarks) / len(landmarks)
    spread = max(math.hypot(m.east - east, m.north - north) for m in landmarks)
    return east, north, spread


def _iso(time: float) -> str:
    moment = datetime.fromtimestamp(time, timezone.utc)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _degrees(position: tuple) -> list:
    return [round(position[0], 9), round(position[1], 9)]


def _names(landmarks: list) -> list:
    """The name of each landmark: its own, else the next one free."""
    taken = {mark.id for mark in landmarks if mark.id}
    names, number = [], 1
    for mark in landmarks:
        if mark.id:
            names.append(mark.id)
            continue
        while f"r{number}" in taken:
            number += 1
        taken.add(f"r{number}")
        names.append(f"r{number}")
    return names


def _record(mark: Landmark, name: str) -> dict:
    shot = (mark.lon, mark.lat)
    computed = shot if mark.computed is None else mark.computed
    true = mark.true
    if true is None:
        true = moved(computed, (mark.east, mark.north))
    return {
        "id": name,
        "type": mark.kind,
        "publie": _degrees(shot),
        "calcule": _degrees(computed),
        "vrai": _degrees(true),
        "photo": mark.picture_id,
        "heure": None if mark.time is None else _iso(mark.time),
        "ref": mark.reference,
        "actif": mark.active,
        **({"pixel": [round(v, 4) for v in mark.pixel]} if mark.pixel else {}),
    }


def dumps(landmarks: list) -> str:
    """Landmarks as the text kept in the table of campaigns: named objects."""
    return json.dumps(
        [_record(mark, name) for mark, name in zip(landmarks, _names(landmarks))],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _pair(value) -> tuple[float, float]:
    lon, lat = value
    return float(lon), float(lat)


def _landmark(record: dict) -> Landmark:
    shot, computed = _pair(record["publie"]), _pair(record["calcule"])
    true = _pair(record["vrai"])
    # the shift is what the two positions say, to the millimeter
    east, north = offset(computed, true)
    written = record.get("heure")
    time = None if written is None else parse_time(written)
    if written is not None and time is None:
        raise ValueError(f"unreadable time: {written}")
    used = record.get("actif", True)
    if not isinstance(used, bool):
        raise ValueError(f"actif is true or false: {used}")
    return Landmark(
        shot[0],
        shot[1],
        round(east, 3),
        round(north, 3),
        str(record.get("photo") or ""),
        time,
        str(record.get("ref") or ""),
        id=str(record["id"]),
        kind=str(record.get("type") or GROUND_MARK),
        computed=computed,
        true=true,
        active=used,
        pixel=_pair(record["pixel"]) if record.get("pixel") else None,
    )


def loads(text) -> list:
    """Landmarks from their text, an empty list when it holds none."""
    try:
        return [_landmark(record) for record in json.loads(str(text))]
    except (KeyError, ValueError, TypeError, AttributeError):
        return []
