#! python3  # noqa: E265

"""Lens models of the flat pictures: the calculations, without QGIS.

StreetCam2Panoramax copies this file as it is, so it imports nothing but the
standard library. The files of models are handled by ``lens.py``.

A 360° picture is stitched into an equirectangular panorama: each pixel is a
direction and nothing needs correcting. A flat picture from a wide lens is not a
pinhole image, and reading it as one misplaces what is aimed at by several
degrees. A lens model says which direction each pixel looks at, in the
``cameras.json`` format of OpenSfM.

A stretched picture (SuperView or HyperView of a GoPro) fits none of these
projections. It carries a ``camera:warp`` tag instead: a polynomial undoing the
stretch, then the camera of the picture once straightened.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

#: Picture tag holding the camera of a picture, as one JSON object.
TAG = "camera:distortion"
#: Picture tag of a stretched picture.
WARP_TAG = "camera:warp"
#: Highest power and number of terms accepted in the polynomial of a warp.
WARP_POWER = 9
WARP_TERMS = 40
#: Projections of OpenSfM read here: mandatory numbers, then optional ones.
PROJECTIONS = {
    "perspective": (("focal",), ("k1", "k2")),
    "fisheye": (("focal",), ("k1", "k2")),
    "brown": (("focal_x", "focal_y"), ("c_x", "c_y", "k1", "k2", "p1", "p2", "k3")),
    "fisheye_opencv": (("focal_x", "focal_y"), ("c_x", "c_y", "k1", "k2", "k3", "k4")),
}
#: Names StreetCam2Panoramax gives to the models it reads from videos whose
#: picture is stretched: a radial model is wrong there.
STRETCHED_FIELDS = ("champ superview", "champ hyperview")
#: Two aspect ratios closer than this are the same.
RATIO_TOLERANCE = 0.02
#: A direction is drawn a little beyond the corner of the picture, not further.
MARGIN = 1.1


class LensError(ValueError):
    """Raised when a lens cannot be used."""


@dataclass(frozen=True)
class Lens:
    """A camera of OpenSfM.

    Offsets are counted in pixels from the centre of the picture, x to the right
    and y upwards. Directions are in the frame of the camera: x to the right,
    y upwards, z forwards. OpenSfM counts y downwards, and every length as a
    fraction of the largest side of the picture.
    """

    key: str
    name: str
    projection: str
    #: size of the pictures the model was made for: only their shape matters
    width: int
    height: int
    focal: tuple
    centre: tuple = (0.0, 0.0)
    #: radial terms k1 to k4, then tangential p1 and p2
    k: tuple = (0.0, 0.0, 0.0, 0.0)
    p: tuple = (0.0, 0.0)
    camera_model: str = ""
    source: str = ""

    @property
    def is_fisheye(self) -> bool:
        return self.projection.startswith("fisheye")

    def fits(self, camera: str, width: int, height: int) -> bool:
        """Whether the model was made for such a picture."""
        if width and height:
            if abs(width / height - self.width / self.height) > RATIO_TOLERANCE:
                return False
        name = camera.strip().lower()
        if not name:
            return False
        known = self.camera_model.strip().lower()
        if not known:
            return name in self.key.lower()
        return _without_make(name) == _without_make(known)

    def ray(self, dx: float, dy: float, width: int, height: int) -> tuple:
        """Unit direction seen by the pixel at (dx, dy) from the centre."""
        size = max(width, height)
        seen_x = (dx / size - self.centre[0]) / self.focal[0]
        seen_y = (-dy / size - self.centre[1]) / self.focal[1]  # downwards

        if self.is_fisheye:
            radius = math.hypot(seen_x, seen_y)
            if radius == 0.0:
                return 0.0, 0.0, 1.0
            theta = self._angle(radius)
            across = math.sin(theta) / radius
            return across * seen_x, -across * seen_y, math.cos(theta)

        flat_x, flat_y = seen_x, seen_y
        for _ in range(40):
            gain, shift_x, shift_y = self._distortion(flat_x, flat_y)
            if gain <= 0.05:
                break
            flat_x, flat_y = (seen_x - shift_x) / gain, (seen_y - shift_y) / gain
        norm = math.sqrt(flat_x * flat_x + flat_y * flat_y + 1.0)
        return flat_x / norm, -flat_y / norm, 1.0 / norm

    def pixel(self, x: float, y: float, z: float, width: int, height: int):
        """(dx, dy) showing a direction, None when the picture cannot show it."""
        across = math.hypot(x, y)
        theta = math.atan2(across, z)
        corner = self.ray(width / 2.0, height / 2.0, width, height)
        widest = MARGIN * math.atan2(math.hypot(corner[0], corner[1]), corner[2])
        if theta > min(widest, math.pi * 0.95):
            return None

        if self.is_fisheye:
            radius = self._radius(theta)
            seen_x = radius * x / across if across else 0.0
            seen_y = radius * -y / across if across else 0.0
        else:
            if z <= 0.0:
                return None
            flat_x, flat_y = x / z, -y / z
            gain, shift_x, shift_y = self._distortion(flat_x, flat_y)
            seen_x, seen_y = flat_x * gain + shift_x, flat_y * gain + shift_y

        size = max(width, height)
        return (
            (seen_x * self.focal[0] + self.centre[0]) * size,
            -(seen_y * self.focal[1] + self.centre[1]) * size,
        )

    def _radius(self, theta: float) -> float:
        """Distorted radius of a fisheye at an angle from the axis."""
        t2 = theta * theta
        k1, k2, k3, k4 = self.k
        return theta * (1.0 + t2 * (k1 + t2 * (k2 + t2 * (k3 + t2 * k4))))

    def _angle(self, radius: float) -> float:
        """The angle a fisheye shows at a distorted radius."""
        high = 0.0
        while high < 3.0 and self._radius(high + 0.02) > self._radius(high):
            high += 0.02
            if self._radius(high) >= radius:
                break
        low = 0.0
        for _ in range(50):
            middle = (low + high) / 2.0
            if self._radius(middle) < radius:
                low = middle
            else:
                high = middle
        return low

    def _distortion(self, x: float, y: float) -> tuple:
        """Radial gain and tangential shift of a perspective or brown camera."""
        r2 = x * x + y * y
        k1, k2, k3 = self.k[:3]
        p1, p2 = self.p
        return (
            1.0 + r2 * (k1 + r2 * (k2 + r2 * k3)),
            2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x),
            p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y,
        )


@dataclass(frozen=True)
class Warp:
    """A stretched picture: a polynomial, then the camera of the straight one.

    With x and y counted from the centre as fractions of the width and height of
    the picture, y downwards, the straight picture has x' = sum of c x^i y^j
    over the terms (i, j, c) of ``x``, and y' likewise. Same methods as a
    :class:`Lens`.
    """

    key: str
    name: str
    camera: Lens
    x: tuple
    y: tuple
    width: int
    height: int

    def ray(self, dx: float, dy: float, width: int, height: int) -> tuple:
        """Unit direction seen by the pixel at (dx, dy) from the centre."""
        x, y = dx / width, -dy / height
        straight = self.camera
        return straight.ray(
            _value(self.x, x, y) * straight.width,
            -_value(self.y, x, y) * straight.height,
            straight.width,
            straight.height,
        )

    def pixel(self, x: float, y: float, z: float, width: int, height: int):
        """(dx, dy) showing a direction, None when the picture cannot show it."""
        straight = self.camera
        offset = straight.pixel(x, y, z, straight.width, straight.height)
        if offset is None:
            return None
        found = self._stretch(offset[0] / straight.width, -offset[1] / straight.height)
        if found is None:
            return None
        return found[0] * width, -found[1] * height

    def _stretch(self, wanted_x: float, wanted_y: float):
        """Where in the stretched picture a point of the straight one is."""
        x, y = wanted_x, wanted_y
        for _ in range(30):
            error_x = _value(self.x, x, y) - wanted_x
            error_y = _value(self.y, x, y) - wanted_y
            if abs(error_x) < 1e-9 and abs(error_y) < 1e-9:
                break
            a, b = _slopes(self.x, x, y)
            c, d = _slopes(self.y, x, y)
            determinant = a * d - b * c
            if abs(determinant) < 1e-6:
                return None
            x -= (d * error_x - b * error_y) / determinant
            y -= (a * error_y - c * error_x) / determinant
            # the polynomial means nothing far outside the picture
            x, y = max(-0.7, min(0.7, x)), max(-0.7, min(0.7, y))
        else:
            return None
        if max(abs(x), abs(y)) > 0.5 * MARGIN:
            return None
        return x, y


def _value(terms: tuple, x: float, y: float) -> float:
    return sum(c * x**i * y**j for i, j, c in terms)


def _slopes(terms: tuple, x: float, y: float) -> tuple:
    """Derivatives of the polynomial along x and along y."""
    return (
        sum(c * i * x ** (i - 1) * y**j for i, j, c in terms if i),
        sum(c * j * x**i * y ** (j - 1) for i, j, c in terms if j),
    )


def _terms(value, name: str) -> tuple:
    if not isinstance(value, list) or not 0 < len(value) <= WARP_TERMS:
        raise LensError(f"'{name}' is a list of terms [i, j, coefficient]")
    terms = []
    for term in value:
        if not (
            isinstance(term, list)
            and len(term) == 3
            and all(
                type(power) is int and 0 <= power <= WARP_POWER for power in term[:2]
            )
            and type(term[2]) in (int, float)
            and math.isfinite(term[2])
        ):
            raise LensError(f"'{name}' is a list of terms [i, j, coefficient]")
        terms.append((term[0], term[1], float(term[2])))
    return tuple(terms)


def parse_warp(entry: dict, key: str = WARP_TAG) -> Warp:
    """Check the warp of a stretched picture.

    :raises LensError: with the reason, when it cannot be used
    """
    if not isinstance(entry, dict) or entry.get("type", "polynomial") != "polynomial":
        raise LensError("only a polynomial warp is read")
    size = [entry.get("width"), entry.get("height")]
    if not all(type(value) in (int, float) and value > 0 for value in size):
        raise LensError("'width' and 'height' must be positive numbers")
    camera = parse_lens(entry.get("camera"), key)
    warp = Warp(
        key=key,
        name=str(entry.get("name") or f"{camera.name} ({entry.get('field', 'warp')})"),
        camera=camera,
        x=_terms(entry.get("x"), "x"),
        y=_terms(entry.get("y"), "y"),
        width=int(size[0]),
        height=int(size[1]),
    )
    # as for a lens: what is read at a pixel must show up there again
    for share in (0.5, 0.95):
        for sign_x, sign_y in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            dx = sign_x * share * warp.width / 2.0
            dy = sign_y * share * warp.height / 2.0
            ray = warp.ray(dx, dy, warp.width, warp.height)
            back = warp.pixel(*ray, warp.width, warp.height)
            limit = 0.005 * max(warp.width, warp.height)
            if back is None or math.hypot(back[0] - dx, back[1] - dy) > limit:
                raise LensError("this warp cannot be read up to the corners")
    return warp


def from_warp_tag(value: str) -> Warp | None:
    """The warp a stretched picture carries, None when there is none usable."""
    if not value:
        return None
    try:
        return parse_warp(json.loads(value))
    except (ValueError, TypeError, OverflowError):
        return None


def _without_make(name: str) -> str:
    return name.removeprefix("gopro ")


def parse_lens(camera: dict, key: str = "") -> Lens:
    """Check one camera of OpenSfM.

    :raises LensError: with the reason, when it cannot be used
    """
    if not isinstance(camera, dict):
        raise LensError("a camera is a JSON object")
    projection = camera.get("projection_type", "perspective")
    if projection not in PROJECTIONS:
        raise LensError(
            f"projection {projection!r} is not read, only {', '.join(PROJECTIONS)}"
        )
    required, optional = PROJECTIONS[projection]
    numbers = {}
    for name in ("width", "height") + required + optional:
        if name in optional and name not in camera:
            numbers[name] = 0.0
            continue
        value = camera.get(name)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise LensError(f"'{name}' is missing or is not a number")
        if name not in optional and value <= 0:
            raise LensError(f"'{name}' must be positive")
        numbers[name] = float(value)

    fisheye_or_plain = "focal" in numbers
    make = str(camera.get("make", "")).strip()
    model = str(camera.get("camera_model", "")).strip()
    lens = Lens(
        key=key,
        name=str(camera.get("name") or f"{make} {model}".strip() or key or projection),
        projection=projection,
        width=int(numbers["width"]),
        height=int(numbers["height"]),
        focal=(
            (numbers["focal"], numbers["focal"])
            if fisheye_or_plain
            else (numbers["focal_x"], numbers["focal_y"])
        ),
        centre=(numbers.get("c_x", 0.0), numbers.get("c_y", 0.0)),
        k=tuple(numbers.get(name, 0.0) for name in ("k1", "k2", "k3", "k4")),
        p=(numbers.get("p1", 0.0), numbers.get("p2", 0.0)),
        camera_model=model,
        source=str(camera.get("source", "")),
    )
    _check(lens)
    return lens


def _check(lens: Lens) -> None:
    """Refuse a camera which would not make a picture."""
    if not all(0.05 <= value <= 20.0 for value in lens.focal):
        raise LensError("the focal length is a fraction of the largest side")
    # a pixel read as a direction must show up at the same place again, out to
    # the corners
    for share in (0.5, 1.0):
        for sign_x, sign_y in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            dx = sign_x * share * lens.width / 2.0
            dy = sign_y * share * lens.height / 2.0
            ray = lens.ray(dx, dy, lens.width, lens.height)
            back = lens.pixel(*ray, lens.width, lens.height)
            limit = 0.005 * max(lens.width, lens.height)
            if back is None or math.hypot(back[0] - dx, back[1] - dy) > limit:
                raise LensError("this distortion cannot be read up to the corners")


def parse_cameras(content, stem: str = "") -> list:
    """The cameras of a ``cameras.json``, or of a file holding a single one.

    :raises LensError: when the file holds no usable camera
    """
    if not isinstance(content, dict) or not content:
        raise LensError("the file holds no camera")
    if "width" in content or "projection_type" in content:
        content = {stem or "camera": content}
    return [parse_lens(camera, key) for key, camera in content.items()]


def load_lenses(path: str | Path) -> list:
    """Read a camera file.

    :raises LensError: with the reason, when the file cannot be used
    """
    path = Path(path)
    try:
        content = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise LensError(str(error)) from error
    return parse_cameras(content, path.stem)


def from_tag(value: str) -> Lens | None:
    """The lens a picture carries in its tag, None when there is none usable."""
    if not value:
        return None
    try:
        lens = parse_lens(json.loads(value), TAG)
    except (ValueError, TypeError):
        return None  # among others, the format of StreetCam2Panoramax 0.8
    return None if lens.name.lower().endswith(STRETCHED_FIELDS) else lens


def tag_problem(value: str, warp: bool = False) -> str | None:
    """Why the camera a picture carries in a tag cannot be used, None if it can.

    Nothing to say either for an absent tag.
    """
    if not value:
        return None
    try:
        content = json.loads(value)
        if warp:
            parse_warp(content)
        elif parse_lens(content, TAG).name.lower().endswith(STRETCHED_FIELDS):
            return "a stretched picture cannot be read with this model"
    except LensError as error:
        return str(error)
    except (ValueError, TypeError, OverflowError):
        return "not a JSON camera"
    return None
