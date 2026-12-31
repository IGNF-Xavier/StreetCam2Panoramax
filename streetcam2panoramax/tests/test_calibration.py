import json
import math
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from streetcam2panoramax_cli import calibration, service, terrain
from streetcam2panoramax_cli.geometry import calibration_tags, shift_math
from streetcam2panoramax_cli.history import UploadHistory
from streetcam2panoramax_cli.panoramax_api import PanoramaxClient

from test_manage import FakeServer


class CalibrationTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, terrain, "altitudes", terrain.altitudes)
        terrain.altitudes = lambda points, transport=None: [50.0] * len(points)  # sol plat, sans reseau
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.files = [self.photo("a.jpg"), self.photo("b.jpg")]

    def photo(self, name, content=b"jpeg", folder=None):
        path = os.path.join(folder or self.folder, name)
        with open(path, "wb") as f:
            f.write(content)
        return path

    def test_height_is_kept_and_removed(self):
        self.assertEqual(calibration.set_height(self.files, 1.2), 2)
        self.assertEqual(calibration.height(self.files), (1.2, 2))
        self.assertEqual(json.loads(calibration.tags(self.files)["a.jpg"][0]["value"]),
                         {"v": 1, "m": 1.2, "methode": "ruban", "statut": "saisie"})
        with open(self.files[0], "rb") as f:
            self.assertEqual(f.read(), b"jpeg")  # la photo n'est pas touchee
        calibration.remove_height(self.files)
        self.assertFalse(os.path.exists(os.path.join(self.folder, calibration.FILE)))

    def test_implausible_height_is_refused(self):
        for meters in (0.2, 6.0, float("nan")):
            with self.assertRaises(ValueError):
                calibration.set_height(self.files, meters)

    def test_new_picture_of_the_same_name_has_no_value(self):
        calibration.set_height(self.files, 1.2)
        self.photo("a.jpg", b"another picture")
        self.assertEqual(calibration.height(self.files), (1.2, 1))

    def test_unreadable_file_stops_instead_of_being_replaced(self):
        path = self.photo(calibration.FILE, b"{oups")
        with self.assertRaises(ValueError):
            calibration.set_height(self.files, 1.2)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"{oups")

    def test_values_follow_the_geotagged_copy(self):
        dst = os.path.join(self.folder, "dst")
        os.mkdir(dst)
        calibration.set_height(self.files, 1.2)
        copy = self.photo("a.jpg", b"jpeg plus gps", folder=dst)
        calibration.carry(self.folder, dst, ["a.jpg", "b.jpg"])
        self.assertEqual(calibration.height([copy]), (1.2, 1))

    def test_upload_sends_the_height(self):
        calibration.set_height(self.files, 1.2)
        server, bodies = FakeServer(), []
        original = server.request

        def spy(method, url, headers, body, timeout):
            if url.endswith("/files") and method == "POST":
                bodies.append(body)
            return original(method, url, headers, body, timeout)

        server.request = spy
        client = PanoramaxClient("https://pano.test", token="TOK", transport=server)
        history = UploadHistory(os.path.join(self.folder, "uploads.json"))
        service.upload_folder(client, self.folder, self.files[:1], "lot", history=history)
        self.assertIn(b"camera:height", bodies[0])


class MeasureTest(unittest.TestCase):
    """Scene calculee : camera 360 a 1,5 m, cap au nord, sol plat."""

    def setUp(self):
        self.addCleanup(setattr, terrain, "altitudes", terrain.altitudes)
        terrain.altitudes = lambda points, transport=None: [50.0] * len(points)  # sol plat, sans reseau
        from PIL import Image

        from streetcam2panoramax_cli.exif import build_exif
        from streetcam2panoramax_cli.track import GpsPoint

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder, self.files = tmp.name, []
        start = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
        for i in range(9):  # une photo tous les 50 m vers le nord
            point = GpsPoint(float(i), start + timedelta(seconds=10 * i), 48.0 + 50 * i / 111195.0, 2.0)
            path = os.path.join(self.folder, "img_%d.jpg" % i)
            Image.new("RGB", (720, 360)).save(path, exif=build_exif(point, 0.0).tobytes())
            self.files.append(path)

    def pixel(self, east, north, up):
        azimuth = math.degrees(math.atan2(east, north))
        elevation = math.degrees(math.atan2(up, math.hypot(east, north)))
        return (azimuth / 360 + 0.5) * 720, (0.5 - elevation / 180) * 360

    def test_height_from_a_stripe(self):
        points = [self.pixel(-1, 4, -1.5), self.pixel(1, 4, -1.5), self.pixel(0, 4.5, -1.5)]
        meters = calibration.measure_height(self.files[0], calibration.BANDE, points, 0.5)
        self.assertAlmostEqual(meters, 1.5, places=2)
        self.assertEqual(calibration.add_measure(self.files, "img_0.jpg", calibration.BANDE, meters), 1.5)
        value = json.loads(calibration.tags(self.files)["img_3.jpg"][0]["value"])
        self.assertEqual((value["methode"], value["statut"], value["mesures"]), ("bande_pietonne", "etalonnee", 1))
        calibration.remove_measure(self.files, 0)
        self.assertEqual(calibration.height(self.files), (None, 0))

    def test_refused_measure_says_why(self):
        with self.assertRaisesRegex(ValueError, "horizon"):
            calibration.measure_height(self.files[0], calibration.OBJET, [(360, 180), (360, 100)], 1.0)

    def test_landmark_shifts_the_pictures_it_reaches(self):
        calibration.set_height(self.files, 1.5)
        shot = calibration.positions(self.files)["img_2.jpg"]
        seen = shift_math.moved((shot["lon"], shot["lat"]), (0.0, 5.0))
        true = shift_math.moved(seen, (1.4, -0.8))
        entry = calibration.add_landmark(self.files, self.files[2], *self.pixel(0, 5, -1.5), true, "PCRS" + "x" * 3000)
        self.assertAlmostEqual(entry["e"], 1.4, delta=0.05)
        self.assertAlmostEqual(entry["n"], -0.8, delta=0.05)
        self.assertTrue(all(len(t["value"]) <= calibration_tags.MAX_CHARS
                            for found in calibration.tags(self.files).values() for t in found))
        read = calibration_tags.read({"semantics": calibration.tags(self.files)["img_3.jpg"]})
        self.assertEqual(read.problems, ())
        self.assertEqual([m.id for m in read.landmarks], ["r1"])
        self.assertAlmostEqual(read.shift.east, 1.4, delta=0.05)
        state = calibration.status(self.files)
        self.assertEqual(state["trace"][3]["etat"], calibration.PROLONGE)
        self.assertEqual(state["jalons"][1]["reperes"], ["r1"])
        self.assertEqual(state["jalons"][1]["etat"], "cale")
        self.assertEqual(sum(len(s["reperes"]) for s in state["jalons"]), len(state["reperes"]))
        todo = [s for s in state["jalons"] if s["etat"] == "a_faire"]
        if todo:
            folder = os.path.dirname(self.files[0])
            calibration.set_skipped(folder, todo[0]["photo"], True)
            after = [s for s in calibration.status(self.files)["jalons"] if s["photo"] == todo[0]["photo"]][0]
            self.assertEqual((after["etat"], after["accepte"]), ("passe", todo[0]["photo"]))
            calibration.set_skipped(folder, todo[0]["photo"], False)
            self.assertNotIn("a_faire_absent", [s["etat"] for s in calibration.status(self.files)["jalons"]])
        calibration.set_height(self.files, 3.0)  # la meme visee porte alors deux fois plus loin
        self.assertAlmostEqual(calibration.landmarks(self.folder)[0]["n"], -5.8, delta=0.05)
        calibration.remove_landmark(self.files, "r1")
        self.assertNotIn("position:shift", str(calibration.tags(self.files)))


if __name__ == "__main__":
    unittest.main()
