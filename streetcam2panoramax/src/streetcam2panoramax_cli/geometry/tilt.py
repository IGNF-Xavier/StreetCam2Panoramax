#! python3  # noqa: E265

"""Correction of the camera tilt declared by a picture.

Pictures taken from a bike or a helmet are rarely level: ``pers:pitch`` and
``pers:roll`` say by how much. Read naively, a pixel of such a picture gives an
elevation wrong by the full tilt and, away from the horizon, a wrong azimuth.

Camera axes: x to the right, y forward (centre of the picture), z up. Pitch is
positive when the camera looks up, roll is positive when its right side goes
down. This is the convention of the Panoramax web viewer, checked against the
vertical edges of the pictures themselves. A direction ``c`` seen by the camera
is, in the level frame, ``Rx(pitch) . Ry(roll) . c``.

Angles are in degrees; azimuths are relative to the heading of the picture.
"""

from __future__ import annotations

import math

#: Beyond this the declared value is not a plausible camera attitude.
MAX_TILT_DEG: float = 45.0


def normalize_tilt(pitch, roll) -> tuple[float, float]:
    """Usable (pitch, roll) from raw picture properties.

    Missing or unreadable values count as level. Some cameras publish angles
    between 0 and 360 degrees: 348.5 means -11.5.
    """
    values = []
    for raw in (pitch, roll):
        try:
            value = (float(raw) + 180.0) % 360.0 - 180.0
        except (TypeError, ValueError):
            value = 0.0
        values.append(value if abs(value) <= MAX_TILT_DEG else 0.0)
    return values[0], values[1]


def _vector(azimuth: float, elevation: float) -> tuple[float, float, float]:
    az, el = math.radians(azimuth), math.radians(elevation)
    return math.cos(el) * math.sin(az), math.cos(el) * math.cos(az), math.sin(el)


def _angles(x: float, y: float, z: float) -> tuple[float, float]:
    azimuth = math.degrees(math.atan2(x, y))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, z))))
    return azimuth, elevation


def camera_to_level(
    azimuth: float, elevation: float, pitch: float, roll: float
) -> tuple[float, float]:
    """Direction read in the picture, expressed in the level frame."""
    if not pitch and not roll:
        return azimuth, elevation
    x, y, z = _vector(azimuth, elevation)
    p, r = math.radians(pitch), math.radians(roll)
    x, z = x * math.cos(r) + z * math.sin(r), -x * math.sin(r) + z * math.cos(r)
    y, z = y * math.cos(p) - z * math.sin(p), y * math.sin(p) + z * math.cos(p)
    return _angles(x, y, z)


def level_to_camera(
    azimuth: float, elevation: float, pitch: float, roll: float
) -> tuple[float, float]:
    """Inverse of :func:`camera_to_level`: where a direction shows up."""
    if not pitch and not roll:
        return azimuth, elevation
    x, y, z = _vector(azimuth, elevation)
    p, r = math.radians(pitch), math.radians(roll)
    y, z = y * math.cos(p) + z * math.sin(p), -y * math.sin(p) + z * math.cos(p)
    x, z = x * math.cos(r) - z * math.sin(r), x * math.sin(r) + z * math.cos(r)
    return _angles(x, y, z)
