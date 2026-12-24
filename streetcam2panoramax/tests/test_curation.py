import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from streetcam2panoramax_cli import curation
from streetcam2panoramax_cli.track import GpsPoint

T0 = datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc)


def line(n=11, step=0.0009):  # environ 100 m entre deux points
    return [GpsPoint(t=float(i), utc=T0 + timedelta(seconds=i), lat=48.0 + i * step, lon=2.0) for i in range(n)]


class TrimTest(unittest.TestCase):
    def test_rien_a_couper(self):
        self.assertEqual(len(curation.trim_ends(line())), 11)

    def test_depart_et_arrivee(self):
        kept = curation.trim_ends(line(), 250, 150)
        self.assertEqual([int(p.t) for p in kept], [3, 4, 5, 6, 7, 8])

    def test_retour_devant_le_depart(self):
        aller_retour = line() + [GpsPoint(t=20.0 + i, utc=T0, lat=48.0 + (10 - i) * 0.0009, lon=2.0001)
                                 for i in range(11)]
        kept = curation.trim_ends(aller_retour, 250, 0)
        self.assertNotIn(30, [int(p.t) for p in kept])


class RemoveTest(unittest.TestCase):
    def test_retirer_puis_remettre(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("a.jpg", "b.jpg"):
                open(os.path.join(d, name), "wb").close()
            self.assertEqual(curation.remove_photos(d, ["a.jpg", "absent.jpg"]), ["a.jpg"])
            self.assertEqual(curation.removed_photos(d), ["a.jpg"])
            self.assertEqual(curation.restore_photos(d), ["a.jpg"])
            self.assertTrue(os.path.exists(os.path.join(d, "a.jpg")))


class SyncTest(unittest.TestCase):
    def test_closest_point_wins_over_small_offset(self):
        """Points tous les 4,5 m : le voisin, plus proche du decalage nul, ne doit pas l'emporter."""
        pts = [GpsPoint(t=i, utc=T0 + timedelta(seconds=i), lat=48.0 + i * 4.5 / 111320.0, lon=2.0) for i in range(30)]
        p = pts[5]
        self.assertEqual(curation.sync_offset(pts, T0 + timedelta(seconds=17), p.lat, p.lon), 12000)

    def test_decalage(self):
        p = line()[4]
        # la photo dit 08:00:09 mais a ete prise au point de 08:00:04
        self.assertEqual(curation.sync_offset(line(), T0 + timedelta(seconds=9), p.lat, p.lon), 5000)

    def test_point_trop_loin(self):
        with self.assertRaises(ValueError):
            curation.sync_offset(line(), T0, 49.0, 2.0)


if __name__ == "__main__":
    unittest.main()
