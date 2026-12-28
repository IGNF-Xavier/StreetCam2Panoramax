import json
import math
import os
import struct
import tempfile
import unittest

from PIL import Image

from streetcam2panoramax_cli import lens


def klv(key, kind, size, payload):
    repeat = len(payload) // size if size else 0
    return struct.pack(">4scBH", key, kind, size, repeat) + payload + b"\0" * (-len(payload) % 4)


def box(name, payload):
    return struct.pack(">I4s", 8 + len(payload), name) + payload


def gopro_video(path, poly=(0.0, 1.815, 0.106, -0.655, 0.35, 0.0)):
    data = (klv(b"MINF", b"c", 1, b"HERO11 Black") + klv(b"VFOV", b"c", 1, b"W")
            + klv(b"VRES", b"L", 8, struct.pack(">2I", 1920, 1080))
            + klv(b"POLY", b"f", 4, struct.pack(">%df" % len(poly), *poly))
            + klv(b"ZMPL", b"f", 4, struct.pack(">f", 0.6314)))
    with open(path, "wb") as f:
        f.write(box(b"ftyp", b"mp41") + box(b"moov", box(b"udta", box(b"GPMF", data))))


def photo(folder, name, size=(1920, 1080), make="GoPro", model="HERO11 Black"):
    exif = Image.Exif()
    exif[0x010F], exif[0x0110] = make, model
    path = os.path.join(folder, name)
    Image.new("RGB", size).save(path, exif=exif.tobytes())
    return path


class LensTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = self.tmp.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def test_video_settings(self):
        gopro_video(self.path("v.mp4"))
        model = lens.from_video(self.path("v.mp4"))
        self.assertEqual(model["match"], {"camera_model": ["HERO11 Black"], "image_ratio": 1.7778})
        self.assertEqual(len(model["coefficients"]), 5)
        self.assertNotIn("v.mp4", json.dumps(model))

    def test_video_without_lens(self):
        with open(self.path("v.mp4"), "wb") as f:
            f.write(box(b"ftyp", b"mp41"))
        self.assertIsNone(lens.from_video(self.path("v.mp4")))

    def test_extracted_pictures_get_the_tag(self):
        gopro_video(self.path("v.mp4"))
        a, b = photo(self.folder, "a.jpg"), photo(self.folder, "b.jpg")
        lens.remember(self.folder, lens.from_video(self.path("v.mp4")), ["a.jpg"])
        tags = lens.tags([a, b])
        self.assertEqual(list(tags), ["a.jpg"])  # 16:9 sans reglages : pas de modele Lensfun
        self.assertEqual(tags["a.jpg"][0]["key"], lens.TAG)
        self.assertLessEqual(len(tags["a.jpg"][0]["value"]), 2048)
        self.assertIn("(1 photos sur 2)", lens.summary([a, b]))

    def test_new_extraction_without_lens_forgets_the_old_one(self):
        lens.remember(self.folder, {"name": "x"}, ["a.jpg"])
        lens.remember(self.folder, None, ["a.jpg"])
        self.assertFalse(os.path.exists(self.path(lens.FILE)))

    def test_lensfun_only_at_the_calibrated_ratio(self):
        model = lens.from_lensfun("GoPro", "HERO10 Black", 4000, 3000)
        self.assertIn("CC BY-SA 3.0", model["source"])
        self.assertIsNone(lens.from_lensfun("GoPro", "HERO10 Black", 1920, 1080))
        self.assertIsNone(lens.from_lensfun("Canon", "EOS", 4000, 3000))

    def test_lensfun_conversion(self):
        # au milieu du grand cote court (u = 1), Hugin laisse le rayon inchange : angle = atan(h / f)
        model = lens.from_lensfun("GoPro", "HERO10 Black", 4000, 3000)
        x = 1 / math.hypot(4 / 3, 1)
        angle = sum(c * x ** i for i, c in enumerate(model["coefficients"]))
        half_side = math.hypot(36, 24) / 5.5 / math.hypot(4 / 3, 1) / 2
        self.assertAlmostEqual(angle, math.atan(half_side / 2.7), delta=0.01)  # ajustement : 0,6 degre au pire

    def test_every_lensfun_entry_gives_a_growing_angle(self):
        for (make, name), entry in lens.LENSFUN.items():
            size = (4000, 3000)
            model = lens.from_lensfun(make, name, *size)
            self.assertIsNotNone(model, name)
            values = [sum(c * (i / 50) ** p for p, c in enumerate(model["coefficients"])) for i in range(51)]
            self.assertEqual(values, sorted(values), name)


if __name__ == "__main__":
    unittest.main()
