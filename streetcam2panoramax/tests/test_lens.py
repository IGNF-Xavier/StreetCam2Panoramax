import json
import math
import os
import struct
import tempfile
import unittest
from unittest import mock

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
        # la reserve d'objectifs de l'utilisateur ne doit ni compter ni etre modifiee
        patcher = mock.patch.object(lens, "library_dir", lambda: os.path.join(self.folder, "reserve"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def path(self, name):
        return os.path.join(self.folder, name)

    def write(self, data, name="mine.json"):
        with open(self.path(name), "w", encoding="utf-8") as f:
            json.dump(data, f)
        return self.path(name)

    def brown(self, **more):
        return dict({"projection_type": "brown", "width": 4000, "height": 3000, "focal_x": 0.8, "focal_y": 0.8,
                     "k1": -0.1}, **more)

    def test_video_settings_give_the_same_angles(self):
        gopro_video(self.path("v.mp4"))
        camera = lens.from_video(self.path("v.mp4"))
        self.assertEqual((camera["projection_type"], camera["camera_model"]), ("fisheye_opencv", "HERO11 Black"))
        self.assertNotIn("v.mp4", json.dumps(camera))
        half = math.hypot(1920, 1080) / 2
        for part in (0.25, 0.6, 1.0):
            x = 0.6314 * part
            angle = sum(c * x ** i for i, c in enumerate((0.0, 1.815, 0.106, -0.655, 0.35)))
            a2 = angle * angle
            distorted = angle * (1 + a2 * (camera["k1"] + a2 * (camera["k2"] + a2 * (camera["k3"] + a2 * camera["k4"]))))
            self.assertAlmostEqual(camera["focal_x"] * 1920 * distorted, half * part, delta=0.5)

    def test_video_without_lens(self):
        with open(self.path("v.mp4"), "wb") as f:
            f.write(box(b"ftyp", b"mp41"))
        self.assertIsNone(lens.from_video(self.path("v.mp4")))

    def test_extracted_pictures_get_the_tag(self):
        gopro_video(self.path("v.mp4"))
        a, b = photo(self.folder, "a.jpg"), photo(self.folder, "b.jpg")
        lens.remember(self.folder, lens.from_video(self.path("v.mp4")), ["a.jpg"])
        tags = lens.tags([a, b])
        self.assertEqual(list(tags), ["a.jpg"])
        value = json.loads(tags["a.jpg"][0]["value"])
        self.assertNotIn("images", value)
        self.assertLessEqual(len(tags["a.jpg"][0]["value"]), 2048)
        self.assertIn("(1 photos sur 2)", lens.summary([a, b]))

    def test_a_cameras_file_of_the_user_is_not_touched(self):
        self.write({"leur": self.brown()}, lens.FILE)
        lens.remember(self.folder, None, ["a.jpg"])
        self.assertIn("leur", lens.load_cameras(self.path(lens.FILE)))

    def test_new_extraction_without_lens_forgets_the_old_one(self):
        gopro_video(self.path("v.mp4"))
        lens.remember(self.folder, lens.from_video(self.path("v.mp4")), ["a.jpg"])
        lens.remember(self.folder, None, ["a.jpg"])
        self.assertFalse(os.path.exists(self.path(lens.FILE)))

    def test_imported_file_wins(self):
        picture = photo(self.folder, "a.jpg", size=(1600, 1200))
        value = json.loads(lens.tags([picture], self.write({"ma camera": self.brown()}))["a.jpg"][0]["value"])
        self.assertEqual((value["projection_type"], value["width"], value["k1"]), ("brown", 1600, -0.1))

    def test_imported_file_with_several_cameras_needs_the_model(self):
        picture = photo(self.folder, "a.jpg", size=(1600, 1200))
        path = self.write({"v2 gopro hero11 black 4000 3000 brown": self.brown(k1=-0.2), "autre": self.brown()})
        self.assertIn('"k1":-0.2', lens.tags([picture], path)["a.jpg"][0]["value"])

    def test_imported_file_must_be_usable(self):
        for data in ({"x": {"projection_type": "dual", "width": 4, "height": 3, "focal": 1}},
                     {"x": {"projection_type": "brown", "width": 4, "height": 3}}, []):
            with self.assertRaises(ValueError):
                lens.load_cameras(self.write(data))

    def test_bundled_lensfun_cameras(self):
        cameras = lens.load_cameras(lens.BUNDLED)
        self.assertEqual(len(cameras), 6)
        self.assertTrue(all("CC BY-SA 3.0" in c["source"] for c in cameras.values()))
        self.assertIsNotNone(lens.pick(cameras, "HERO10 Black", 4000, 3000))
        self.assertIsNone(lens.pick(cameras, "HERO10 Black", 1920, 1080))
        self.assertIsNone(lens.pick(cameras, "EOS", 4000, 3000))

    def test_imported_lens_is_kept_and_applied_to_the_same_camera(self):
        mine = self.write({"m": self.brown(camera_model="HERO11 Black")})
        kept = lens.import_lens(mine)
        os.remove(mine)
        self.assertEqual(lens.import_lens(self.write({"m": self.brown(camera_model="HERO11 Black")})), kept)
        same = photo(self.folder, "a.jpg", (4000, 3000))
        other = photo(self.folder, "b.jpg", (4000, 3000), model="Autre")
        found = lens.detect([same, other])
        self.assertEqual({n: o for n, (_c, o) in found.items()}, {"a.jpg": lens.LIBRARY})
        lens.forget(kept[0])
        self.assertEqual(lens.detect([same]), {})

    def test_two_different_lenses_with_the_same_name_are_both_kept(self):
        first = lens.import_lens(self.write({"m": self.brown()}))
        second = lens.import_lens(self.write({"m": self.brown(k1=-0.2)}))
        self.assertNotEqual(first, second)
        self.assertEqual(len(lens.library()), 2)

    def test_import_from_a_video(self):
        gopro_video(self.path("v.mp4"))
        kept = lens.import_lens(self.path("v.mp4"))
        found = lens.detect([photo(self.folder, "a.jpg")])
        self.assertEqual(found["a.jpg"][1], lens.LIBRARY)
        self.assertEqual(found["a.jpg"][0]["camera_model"], "HERO11 Black")
        self.assertEqual(lens.detect([self.path("a.jpg")], kept[0])["a.jpg"][1], lens.CHOSEN)
        with open(self.path("x.mp4"), "wb") as f:
            f.write(box(b"ftyp", b"mp41"))
        with self.assertRaises(ValueError):
            lens.import_lens(self.path("x.mp4"))

    def test_lensfun_stock_can_be_chosen(self):
        entries = [e for e in lens.stock() if e["origin"] == lens.LENSFUN]
        self.assertEqual(len(entries), 6)
        chosen = lens.as_file(entries[0])
        picture = photo(self.folder, "a.jpg", (4000, 3000), model="Inconnu")
        self.assertEqual(lens.detect([picture], chosen)["a.jpg"][1], lens.CHOSEN)
        self.assertEqual(lens.library(), [])  # choisir n'ajoute rien aux objectifs importes

    def test_settings_written_in_a_photo(self):
        path = photo(self.folder, "a.jpg")
        data = (klv(b"MINF", b"c", 1, b"HERO11 Black") + klv(b"VFOV", b"c", 1, b"W")
                + klv(b"POLY", b"f", 4, struct.pack(">6f", 0.0, 1.815, 0.106, -0.655, 0.35, 0.0))
                + klv(b"ZMPL", b"f", 4, struct.pack(">f", 0.6314)))
        segment = b"GoPro\0" + data
        with open(path, "rb") as f:
            jpeg = f.read()
        with open(path, "wb") as f:
            f.write(jpeg[:2] + b"\xff\xe6" + struct.pack(">H", len(segment) + 2) + segment + jpeg[2:])
        camera, origin = lens.detect([path])["a.jpg"]
        self.assertEqual((origin, camera["width"], camera["camera_model"]), (lens.PHOTO, 1920, "HERO11 Black"))

    def test_lenses_follow_the_copies_of_the_pictures(self):
        lens.remember(self.folder, self.brown(), ["a.jpg", "b.jpg"])
        out = self.path("copies")
        os.makedirs(out)
        lens.carry(self.folder, out, ["b.jpg"])
        with open(os.path.join(out, lens.FILE), encoding="utf-8") as f:
            self.assertEqual([e["images"] for e in json.load(f).values()], [["b.jpg"]])

if __name__ == "__main__":
    unittest.main()
