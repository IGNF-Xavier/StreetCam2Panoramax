"""Where an aim meets the ground, and where two aims cross.

Pure computations, copied into StreetCam2Panoramax with the other shared modules:
both place a landmark the same way. Angles are in degrees, azimuths from north,
elevations negative downwards, positions (lon, lat) on WGS 84.
"""

from __future__ import annotations

import math

from . import shift_math  # relative: the file is copied with it

#: A flatter ray meets the ground too far away, too uncertainly.
MIN_DEPRESSION_DEG = 2.0

#: Furthest point searched along the ray, and sampling step, in meters.
MAX_GROUND_DISTANCE_M = 40.0
PROFILE_STEP_M = 0.5

#: Under this angle two aims are too parallel to cross.
MIN_INTERSECTION_ANGLE_DEG = 12.0
#: Two shots closer than this give no baseline, in meters.
MIN_BASELINE_M = 0.75
#: A crossing further than this from a shot is not used, in meters.
MAX_DISTANCE_M = 250.0

#: Why an aim gives no point.
TOO_FLAT = "too_flat"
NO_ALTITUDE = "no_altitude"
NOT_REACHED = "not_reached"
TOO_CLOSE = "too_close"
TOO_PARALLEL = "too_parallel"
DIVERGING = "diverging"
TOO_FAR = "too_far"


class GroundError(ValueError):
    """Raised when aims give no point."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def profile_distances() -> list[float]:
    """Distances at which the terrain is sampled along a ray."""
    count = int(round(MAX_GROUND_DISTANCE_M / PROFILE_STEP_M))
    return [index * PROFILE_STEP_M for index in range(count + 1)]


def profile_points(origin: tuple, azimuth: float) -> list[tuple]:
    """(lon, lat) of those distances, towards an azimuth."""
    bearing = math.radians(azimuth)
    return [shift_math.direct(origin, step, bearing) for step in profile_distances()]


def ray_ground_distance(
    camera_height: float,
    elevation: float,
    distances: list[float],
    ground: list,
) -> float | None:
    """Horizontal distance at which a ray first reaches the terrain.

    :param camera_height: height of the camera above the ground, in meters
    :param elevation: vertical angle of the ray, in degrees, negative downwards
    :param distances: increasing distances along the ray, starting at 0
    :param ground: terrain altitude at each distance, ``None`` where unknown
    :return: the distance, or ``None`` when the ray does not reach the ground
    """
    if not ground or ground[0] is None:
        return None
    camera_altitude = ground[0] + camera_height
    slope = math.tan(math.radians(elevation))
    previous_distance, previous_gap = 0.0, camera_height
    for distance, altitude in zip(distances[1:], ground[1:]):
        if altitude is None:
            return None
        gap = camera_altitude + distance * slope - altitude
        if gap <= 0:
            share = previous_gap / (previous_gap - gap)
            return previous_distance + share * (distance - previous_distance)
        previous_distance, previous_gap = distance, gap
    return None


def ground_distance(camera_height: float, elevation: float, ground: list) -> float:
    """Distance of the point aimed at on the ground.

    :param ground: altitude at each of ``profile_distances()``
    :raises GroundError: ``too_flat``, ``no_altitude`` or ``not_reached``
    """
    if elevation > -MIN_DEPRESSION_DEG:
        raise GroundError(TOO_FLAT)
    if not ground or ground[0] is None:
        raise GroundError(NO_ALTITUDE)
    found = ray_ground_distance(camera_height, elevation, profile_distances(), ground)
    if found is None:
        raise GroundError(NOT_REACHED)
    return found


def cross(first: tuple, first_azimuth: float, second: tuple, second_azimuth: float):
    """(lon, lat) where two aims from two shots cross on the map.

    No terrain nor camera height is needed.

    :raises GroundError: ``too_close``, ``too_parallel``, ``diverging`` or ``too_far``
    """
    east, north = shift_math.offset(first, second)
    if math.hypot(east, north) < MIN_BASELINE_M:
        raise GroundError(TOO_CLOSE)
    one, two = (
        (math.sin(math.radians(azimuth)), math.cos(math.radians(azimuth)))
        for azimuth in (first_azimuth, second_azimuth)
    )
    denominator = one[0] * two[1] - one[1] * two[0]
    angle = math.degrees(math.asin(min(1.0, abs(denominator))))
    if angle < MIN_INTERSECTION_ANGLE_DEG:
        raise GroundError(TOO_PARALLEL)
    near = (east * two[1] - north * two[0]) / denominator
    far = (east * one[1] - north * one[0]) / denominator
    if near <= 0 or far <= 0:
        raise GroundError(DIVERGING)
    if max(near, far) > MAX_DISTANCE_M:
        raise GroundError(TOO_FAR)
    return shift_math.direct(first, near, math.radians(first_azimuth))
