"""Le terrain sous une visee : quel modele repond, et ce que la visee en fait."""
import math
import os
import tempfile
import unittest
from datetime import datetime, timezone

from PIL import Image

from streetcam2panoramax_cli import calibration, terrain
from streetcam2panoramax_cli.exif import add_gps
from streetcam2panoramax_cli.geometry import shift_math
from streetcam2panoramax_cli.panoramax_api import Response
from streetcam2panoramax_cli.track import GpsPoint


class Service:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def request(self, method, url, headers, body, timeout):
        model = url.split("resource=")[1].split("&")[0]
        count = len(url.split("&lon=")[1].split("&")[0].split("|"))
        self.asked.append((model, count))
        answer = self.answers[model]
        if answer is None:
            raise OSError("hors ligne")
        return Response(200, {}, ('{"elevations": %s}' % answer(count)).encode())


class TerrainTest(unittest.TestCase):
    def setUp(self):
        terrain._KEPT.clear()
        self.addCleanup(terrain._KEPT.clear)
        self.points = [(2.0, 48.0 + i * 1e-6) for i in range(120)]
        self.lidar, self.rge = terrain.MODELS

    def test_one_model_when_it_covers_the_profile(self):
        service = Service({self.lidar: lambda n: [10.0] * n})
        self.assertEqual(terrain.altitudes(self.points, service), [10.0] * 120)
        self.assertEqual(service.asked, [(self.lidar, 100), (self.lidar, 20)])
        terrain.altitudes(self.points, service)
        self.assertEqual(len(service.asked), 2)  # garde

    def test_the_other_model_takes_the_whole_profile(self):
        service = Service({self.lidar: lambda n: [-99999] * n, self.rge: lambda n: [20.0] * n})
        self.assertEqual(terrain.altitudes(self.points, service), [20.0] * 120)

    def test_no_answer_is_no_altitude_and_is_asked_again(self):
        service = Service({self.lidar: None, self.rge: None})
        self.assertEqual(terrain.altitudes(self.points, service), [None] * 120)
        terrain.altitudes(self.points, service)
        self.assertEqual(len(service.asked), 4)


class AimTest(unittest.TestCase):
    """Deux photos 360 (chaque pixel est une direction), cap au nord, a 8 m l'une de l'autre."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.files = []
        for i in range(2):
            moment = datetime(2026, 12, 7, 9, 0, i, 250000 * i, tzinfo=timezone.utc)
            exif = Image.Exif()
            add_gps(exif, GpsPoint(t=float(i), utc=moment, lat=48.0 + i * 8 / 111195.0, lon=2.0), 0.0)
            exif.get_ifd(0x8769)[0x9003] = "2026:12:07 09:00:0%d" % i
            exif.get_ifd(0x8769)[0x9291] = "%03d" % (250 * i)
            path = os.path.join(tmp.name, "img_%d.jpg" % i)
            Image.new("RGB", (720, 360)).save(path, "JPEG", exif=exif.tobytes())
            self.files.append(path)

    @staticmethod
    def pixel(east, north, up=-1.5):
        azimuth = math.degrees(math.atan2(east, north))
        elevation = math.degrees(math.atan2(up, math.hypot(east, north)))
        return (azimuth / 360 + 0.5) * 720, (0.5 - elevation / 180) * 360

    def test_times_keep_the_fraction_of_a_second(self):
        first, second = (calibration.positions(self.files)[n] for n in ("img_0.jpg", "img_1.jpg"))
        self.assertAlmostEqual(second["t"] - first["t"], 1.25, delta=0.001)
        self.assertTrue(second["heure"].endswith(":01Z"), second["heure"])

    def north_of(self, where):
        return shift_math.offset((2.0, 48.0), tuple(where))[1]

    def test_the_slope_moves_the_point(self):
        calibration.set_height(self.files, 1.5)
        flat = calibration.locate(self.files[0], *self.pixel(0, 6), fetch=lambda p: [50.0] * len(p))
        uphill = calibration.locate(self.files[0], *self.pixel(0, 6),
                                    fetch=lambda p: [50.0 + 0.04 * i for i in range(len(p))])  # 8 %
        self.assertAlmostEqual(self.north_of(flat["vise"]), 6.0, delta=0.05)
        self.assertAlmostEqual(self.north_of(uphill["vise"]), 4.55, delta=0.05)
        with self.assertRaisesRegex(ValueError, "autre photo"):
            calibration.locate(self.files[0], *self.pixel(0, 6), fetch=lambda p: [None] * len(p))

    def test_two_photos_cross_without_terrain_nor_height(self):
        def never(points):
            raise AssertionError("le terrain n'a pas a etre demande")

        first = ("img_0.jpg",) + self.pixel(3, 12)
        found = calibration.locate(self.files[1], *self.pixel(3, 4), first=first, fetch=never)
        self.assertTrue(found["croise"])
        self.assertEqual(found["photo"], "img_0.jpg")  # le repere se rattache a la premiere
        self.assertAlmostEqual(self.north_of(found["vise"]), 12.0, delta=0.1)
        true = shift_math.direct(tuple(found["vise"]), 1.0, math.pi / 2)
        entry = calibration.add_landmark(self.files, self.files[1], *self.pixel(3, 4), true, first=first, fetch=never)
        calibration.set_height(self.files, 1.2)  # un croisement ne depend pas de la hauteur
        self.assertEqual(calibration.landmarks(os.path.dirname(self.files[0]))[0]["calcule"], entry["calcule"])

    def test_object_height_counts_the_step_at_its_foot(self):
        points = [self.pixel(0, 5), self.pixel(0, 5, -0.5)]  # pied, sommet : objet de 1 m
        level = calibration.measure_height(self.files[0], calibration.OBJET, points, 1.0,
                                           fetch=lambda p: [50.0] * len(p))
        raised = calibration.measure_height(self.files[0], calibration.OBJET, points, 1.0,
                                            fetch=lambda p: [50.0] + [50.15] * (len(p) - 1))
        self.assertAlmostEqual(level, 1.5, delta=0.01)
        self.assertAlmostEqual(raised, 1.65, delta=0.01)


if __name__ == "__main__":
    unittest.main()
