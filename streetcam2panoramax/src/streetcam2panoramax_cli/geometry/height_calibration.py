#! python3  # noqa: E265

"""Camera height deduced from a known width painted on the road.

Every distance and height computed from a single aim is proportional to the
height of the camera. A stripe of a French pedestrian crossing is 0.50 m wide,
so three aims on one stripe give that height: two along one edge, the third on
the other edge. An upright object of known height gives it too, from one aim at
its foot and one at its top. No shooting position is involved in either case,
hence no GNSS error.
"""

from __future__ import annotations

import math
from statistics import median

#: Width of a stripe of a pedestrian crossing, in France.
STRIPE_WIDTH_M = 0.50

#: An aim closer to the horizon says too little about a distance on the road.
MAX_ELEVATION_DEG = -4.0

#: Heights a camera can plausibly have above the road.
PLAUSIBLE_HEIGHTS_M = (0.5, 5.0)

#: A mark seen under a smaller angle is too far: one click off changes the
#: height by more than a tenth.
MIN_SEPARATION_DEG = 1.5

#: A top this far to the side of its foot is not above it.
MAX_LEAN_DEG = 10.0

#: Length of the first edge and width, both seen from 1 m above the ground.
MIN_EDGE, MIN_WIDTH = 0.2, 0.02


class CalibrationError(ValueError):
    """Raised when aims cannot give a camera height."""

    #: ``too_high``, ``too_far``, ``edge_too_short``, ``same_edge``,
    #: ``not_above``, ``too_small`` or ``implausible``
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _ground(aim: tuple) -> tuple[float, float]:
    """(east, north) where an (azimuth, elevation) aim meets a flat ground 1 m
    below the camera."""
    azimuth, elevation = aim
    if elevation > MAX_ELEVATION_DEG:
        raise CalibrationError("too_high")
    distance = 1.0 / math.tan(math.radians(-elevation))
    return (
        distance * math.sin(math.radians(azimuth)),
        distance * math.cos(math.radians(azimuth)),
    )


def _direction(aim: tuple) -> tuple[float, float, float]:
    azimuth, elevation = (math.radians(value) for value in aim)
    return (
        math.cos(elevation) * math.sin(azimuth),
        math.cos(elevation) * math.cos(azimuth),
        math.sin(elevation),
    )


def separation(edge_start: tuple, edge_end: tuple, other_edge: tuple) -> float:
    """Angle, in degrees, under which the camera sees the width of the mark."""
    a, b, c = (_direction(aim) for aim in (edge_start, edge_end, other_edge))
    normal = (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )
    norm = math.hypot(*normal)
    if not norm:
        return 0.0
    sine = abs(sum(n * value for n, value in zip(normal, c))) / norm
    return math.degrees(math.asin(min(1.0, sine)))


def camera_height(
    edge_start: tuple, edge_end: tuple, other_edge: tuple, width: float
) -> float:
    """Height of the camera, from three aims taken in one picture.

    :param edge_start: (azimuth, elevation) of a point on one edge
    :param edge_end: another point of the same edge
    :param other_edge: a point of the opposite edge
    :param width: real distance between the two edges, in meters
    """
    a, b, c = (_ground(aim) for aim in (edge_start, edge_end, other_edge))
    along = (b[0] - a[0], b[1] - a[1])
    length = math.hypot(*along)
    if length < MIN_EDGE:
        raise CalibrationError("edge_too_short")
    across = abs(along[0] * (c[1] - a[1]) - along[1] * (c[0] - a[0])) / length
    if across < MIN_WIDTH:
        raise CalibrationError("same_edge")
    if separation(edge_start, edge_end, other_edge) < MIN_SEPARATION_DEG:
        raise CalibrationError("too_far")
    height = width / across
    if not PLAUSIBLE_HEIGHTS_M[0] <= height <= PLAUSIBLE_HEIGHTS_M[1]:
        raise CalibrationError("implausible")
    return height


def object_distance(foot: tuple, top: tuple, height: float) -> float:
    """Horizontal distance to an upright object of known height.

    :param foot: (azimuth, elevation) of its foot
    :param top: (azimuth, elevation) of its top, in the same picture
    :param height: real height of the object, in meters
    """
    if foot[1] > MAX_ELEVATION_DEG:
        raise CalibrationError("too_high")
    if abs((top[0] - foot[0] + 180.0) % 360.0 - 180.0) > MAX_LEAN_DEG:
        raise CalibrationError("not_above")
    if not MIN_SEPARATION_DEG <= top[1] - foot[1] or top[1] >= 90.0:
        raise CalibrationError("too_small")
    return height / (math.tan(math.radians(top[1])) - math.tan(math.radians(foot[1])))


def camera_height_from_object(
    foot: tuple, top: tuple, height: float, ground: float = 0.0
) -> float:
    """Height of the camera, from the foot and the top of an object.

    :param ground: altitude of the ground at the foot of the object, minus the
        one under the camera (a kerb, a slope)
    """
    distance = object_distance(foot, top, height)
    camera = distance * math.tan(math.radians(-foot[1])) + ground
    if not PLAUSIBLE_HEIGHTS_M[0] <= camera <= PLAUSIBLE_HEIGHTS_M[1]:
        raise CalibrationError("implausible")
    return camera


def combine(heights: list) -> tuple[float, float]:
    """(height to keep, half of the spread) of several measures."""
    return median(heights), (max(heights) - min(heights)) / 2.0
