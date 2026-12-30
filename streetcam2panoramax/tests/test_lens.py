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


def gopro_video(path, poly=(0.0, 1.815, 0.106, -0.655, 0.35, 0.0), field=b"W", mapx=(1.0,), terms=None):
    data = (klv(b"MINF", b"c", 1, b"HERO11 Black") + klv(b"VFOV", b"c", 1, field)
            + klv(b"MAPX", b"f", 4, struct.pack(">%df" % len(mapx), *mapx))
            + klv(b"VRES", b"L", 8, struct.pack(">2I", 1920, 1080))
            + klv(b"POLY", b"f", 4, struct.pack(">%df" % len(poly), *poly))
            + klv(b"ZMPL", b"f", 4, struct.pack(">f", 0.6314)))
    if terms:  # etirement complet : noms des termes (cases de 4 octets) et coefficients de y
        x_names, y_names, mapy, aspect = terms
        data += (klv(b"MXCF", b"c", 4, b"".join(n.ljust(4, b"\0") for n in x_names))
                 + klv(b"MYCF", b"c", 4, b"".join(n.ljust(4, b"\0") for n in y_names))
                 + klv(b"MAPY", b"f", 4, struct.pack(">%df" % len(mapy), *mapy))
                 + klv(b"ARUW", b"f", 4, struct.pack(">f", aspect)))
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

    def test_models_a_reader_would_refuse(self):
        self.assertTrue(lens.check(self.brown()))
        for bad in (self.brown(focal_x=1500.0, focal_y=1500.0),  # en pixels
                    {"projection_type": "perspective", "width": 4000, "height": 3000, "focal": 0.8, "k1": -2.0},
                    {"projection_type": "equirectangular", "width": 4000, "height": 2000}):
            with self.assertRaises(ValueError):
                lens.check(bad)
        self.assertTrue(lens.check(self.brown(width=1920.5)))

    def test_warps_a_reader_would_refuse(self):
        warp = {"type": "polynomial", "width": 1920, "height": 1080, "camera": self.brown(),
                "x": [[1, 0, 1.0]], "y": [[0, 1, 1.0]]}
        self.assertTrue(lens.check(warp))
        for bad in ([[11, 0, 1.0]], [[1, 0, 1.0]] * 41, [[1, 0, 1.0], [3, 0, -3.0]]):  # replie sur lui-meme
            with self.assertRaises(ValueError):
                lens.check(dict(warp, x=bad))

    def test_reason_of_a_refusal_is_given(self):
        files = [photo(self.folder, "a.jpg", size=(4000, 3000))]
        long = self.brown(source="x" * 2100)
        refused = {}
        self.assertEqual(lens.tags(files, self.write({"cam": long}), refused), {})
        self.assertIn("trop long", refused["a.jpg"])
        with self.assertRaisesRegex(ValueError, "caméra « bad »"):
            lens.load_cameras(self.write({"good": self.brown(), "bad": self.brown(focal_x=1500.0)}))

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

    def test_warp_without_settings_is_left_aside(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "warp.json")
            good = {"projection_type": "brown", "width": 1920, "height": 1080, "focal_x": 0.8, "focal_y": 0.8}
            for data, expected in (({"a": good, "b": {"field": "SuperView", "images": ["x.jpg"]}}, ["a"]),
                                   ({"b": {"field": "SuperView"}}, None), ({"field": "HyperView"}, None)):
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                if expected:
                    self.assertEqual(list(lens.load_cameras(path)), expected)
                else:
                    with self.assertRaisesRegex(ValueError, "sans réglages"):
                        lens.load_cameras(path)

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
        self.assertEqual(len(cameras), 11)
        self.assertTrue(all("CC BY-SA 3.0" in c["source"] for c in cameras.values()))
        self.assertIsNotNone(lens.pick(cameras, "HERO10 Black", 4000, 3000))
        self.assertIsNone(lens.pick({k: c for k, c in cameras.items() if not c.get("manual")}, "HERO10 Black", 1920, 1080))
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
        self.assertEqual(len(entries), 11)  # 6 en 4:3, et les 5 GoPro recadrees en 16:9
        chosen = lens.as_file(entries[0])
        picture = photo(self.folder, "a.jpg", (4000, 3000), model="Inconnu")
        self.assertEqual(lens.detect([picture], chosen)["a.jpg"][1], lens.CHOSEN)
        self.assertEqual(lens.library(), [])  # choisir n'ajoute rien aux objectifs importes

    def test_16_9_stock_is_offered_but_never_applied_alone(self):
        wide = [e for e in lens.stock() if lens.format_of(e["camera"]["width"], e["camera"]["height"]) == "16:9"]
        self.assertEqual(len(wide), 6)
        hero11 = next(e for e in wide if e["camera"]["camera_model"] == "HERO11 Black")
        picture = photo(self.folder, "a.jpg")
        self.assertEqual(lens.detect([picture]), {})
        self.assertEqual(lens.detect([picture], lens.as_file(hero11))["a.jpg"][1], lens.CHOSEN)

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

    SUPERVIEW = ((b"x1", b"x3", b"x5"), (b"y1", b"y3", b"y5", b"y1x2", b"y3x2", b"yx4"),
                 (0.9364505, 0.4465308, -0.7683315, -0.3574087, 1.1584653, 0.3529348), 4 / 3)
    MAPX = (1.2100393, -1.2758402, 1.7751845)

    def test_stretched_field_gives_a_warp_tag(self):
        gopro_video(self.path("v.mp4"), field=b"S", mapx=self.MAPX, terms=self.SUPERVIEW)
        warp = lens.from_video(self.path("v.mp4"))
        self.assertEqual([t[:2] for t in warp["x"]], [[1, 0], [3, 0], [5, 0]])
        self.assertEqual([t[:2] for t in warp["y"]], [[0, 1], [0, 3], [0, 5], [2, 1], [2, 3], [4, 1]])
        self.assertEqual((warp["width"], warp["camera"]["width"], warp["camera"]["height"]), (1920, 1440, 1080))
        # le coin de l'image etiree tombe sur le coin de l'image non etiree
        for terms in (warp["x"], warp["y"]):
            self.assertAlmostEqual(sum(c * 0.5 ** (i + j) for i, j, c in terms), 0.5, delta=0.005)
        picture = photo(self.folder, "a.jpg")
        lens.remember(self.folder, warp, ["a.jpg"])
        self.assertFalse(os.path.exists(self.path(lens.FILE)))
        self.assertEqual(lens.warped_pictures([picture]), {"a.jpg": "SuperView"})
        tag = lens.tags([picture])["a.jpg"][0]
        self.assertEqual(tag["key"], "camera:warp")
        self.assertLess(len(tag["value"]), 2048)
        self.assertEqual(json.loads(tag["value"])["camera"]["projection_type"], "fisheye_opencv")

    def test_imported_warp_applies_only_to_the_same_stretched_field(self):
        gopro_video(self.path("v.mp4"), field=b"S", mapx=self.MAPX, terms=self.SUPERVIEW)
        lens.import_lens(self.path("v.mp4"))
        picture = photo(self.folder, "a.jpg")
        self.assertEqual(lens.detect([picture]), {})  # photo non etiree
        lens.remember(self.folder, {"field": "HyperView"}, ["a.jpg"])
        self.assertEqual(lens.detect([picture]), {})
        lens.remember(self.folder, {"field": "SuperView"}, ["a.jpg"])
        self.assertEqual(lens.detect([picture])["a.jpg"][1], lens.LIBRARY)

    def test_warp_of_any_camera_can_be_imported(self):
        entry = {"width": 4000, "height": 3000, "x": [[1, 0, 1.1]], "y": [[0, 1, 1.0]], "camera_model": "Autre",
                 "camera": self.brown()}
        lens.import_lens(self.write(entry))
        picture = photo(self.folder, "a.jpg", (4000, 3000), make="X", model="Autre")
        self.assertEqual(lens.tags([picture])["a.jpg"][0]["key"], "camera:warp")
        with self.assertRaises(ValueError):
            lens.import_lens(self.write(dict(entry, x=[[1, 0]]), "bad.json"))

    def test_incomplete_settings_give_no_model(self):
        lens.import_lens(self.write({"m": self.brown(width=1920, height=1080, camera_model="HERO11 Black")}))
        picture = photo(self.folder, "a.jpg")
        gopro_video(self.path("v.mp4"), field=b"H", mapx=self.MAPX)  # sans MXCF
        self.assertIsNone(lens.from_video(self.path("v.mp4")))
        with self.assertRaises(ValueError):
            lens.import_lens(self.path("v.mp4"))
        lens.remember(self.folder, {"field": lens.video_warp(self.path("v.mp4"))}, ["a.jpg"])
        self.assertEqual(lens.warped_pictures([picture]), {"a.jpg": "HyperView"})
        self.assertEqual(lens.detect([picture]), {})  # pas de repli sur un modele importe

    def test_wrong_model_written_by_an_earlier_version_is_dropped(self):
        old = self.brown(width=1920, height=1080, source=lens.CAMERA_SOURCE, name="GoPro X, vidéo 1920x1080, champ SuperView")
        lens.remember(self.folder, old, ["a.jpg"])
        picture = photo(self.folder, "a.jpg")
        self.assertEqual(lens.warped_pictures([picture]), {"a.jpg": "SuperView"})
        self.assertEqual(lens.detect([picture]), {})
        with self.assertRaises(ValueError):
            lens.load_cameras(self.path(lens.FILE))

    def test_lenses_follow_the_copies_of_the_pictures(self):
        lens.remember(self.folder, self.brown(), ["a.jpg", "b.jpg"])
        out = self.path("copies")
        os.makedirs(out)
        lens.carry(self.folder, out, ["b.jpg"])
        with open(os.path.join(out, lens.FILE), encoding="utf-8") as f:
            self.assertEqual([e["images"] for e in json.load(f).values()], [["b.jpg"]])

if __name__ == "__main__":
    unittest.main()
