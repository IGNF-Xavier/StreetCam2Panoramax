import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

from PIL import Image

from streetcam2panoramax_cli import precheck
from streetcam2panoramax_cli.exif import build_exif
from streetcam2panoramax_cli.history import UploadHistory, file_digest
from streetcam2panoramax_cli.panoramax_api import ApiError
from streetcam2panoramax_cli.track import GpsPoint

URL = "https://exemple.test"
METRE = 1.0 / 111320.0  # en degres de latitude


def picture(folder, name, second, north_m, heading=0.0):
    path = os.path.join(folder, name)
    point = GpsPoint(float(second), datetime(2026, 1, 1, 8, 0, second, tzinfo=timezone.utc), 48.0 + north_m * METRE, 2.0)
    Image.new("RGB", (16, 9), (second * 10, 0, 0)).save(path, exif=build_exif(point, heading))
    return path


class Client:
    def __init__(self, answer):
        self.answer = answer

    def configuration(self):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class PrecheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.files = [picture(d, "a.jpg", 1, 0), picture(d, "b.jpg", 2, 5), picture(d, "c.jpg", 3, 5.4),
                      picture(d, "d.jpg", 4, 5.8), picture(d, "e.jpg", 5, 6.6)]
        self.history = UploadHistory(os.path.join(d, "journal", "uploads.json"))

    def test_pictures_too_close_to_the_last_kept_one(self):
        # c et d restent a moins d'un metre de b (la derniere gardee) ; e en est a 1,6 m
        self.assertEqual(precheck.too_close(self.files, 1.0, 60.0), ["c.jpg", "d.jpg"])

    def test_a_turn_is_not_a_duplicate(self):
        turned = picture(self.tmp.name, "f.jpg", 6, 6.6, heading=90.0)
        self.assertNotIn("f.jpg", precheck.too_close(self.files + [turned], 1.0, 60.0))

    def test_a_described_picture_is_kept_instead_of_its_neighbour(self):
        self.assertEqual(precheck.too_close(self.files, 1.0, 60.0, keep={"c.jpg"}), ["b.jpg", "d.jpg"])
        with open(os.path.join(self.tmp.name, "panoramax_tags.json"), "w", encoding="utf-8") as f:
            json.dump({"c.jpg": {"annotations": [{"shape": [0, 0, 1, 1], "semantics": []}]}}, f)
        self.assertEqual(sorted(precheck.refused(self.files, URL, (1.0, 60.0), self.history)), ["b.jpg", "d.jpg"])

    def test_two_described_neighbours_are_both_kept(self):
        self.assertEqual(precheck.too_close(self.files, 1.0, 60.0, keep={"b.jpg", "c.jpg"}), ["d.jpg"])
        with open(os.path.join(self.tmp.name, "panoramax_tags.json"), "w", encoding="utf-8") as f:
            json.dump({n: {"semantics": [{"key": "k", "value": "v"}]} for n in ("b.jpg", "c.jpg")}, f)
        kept = [p for p in self.files if os.path.basename(p) != "d.jpg"]
        self.assertTrue(precheck.close_described(kept, 1.0, 60.0))
        self.assertFalse(precheck.close_described(self.files, 1.0, 60.0))  # liste non filtree
        self.assertFalse(precheck.close_described(self.files[:2], 1.0, 60.0))

    def test_picture_without_position_is_kept(self):
        plain = os.path.join(self.tmp.name, "z.jpg")
        Image.new("RGB", (16, 9)).save(plain)
        self.assertNotIn("z.jpg", precheck.too_close([plain], 1.0, 60.0))

    def test_already_sent_pictures_until_the_lot_is_deleted(self):
        self.history.add_sent(URL, "lot-1", [file_digest(self.files[0])])
        found = precheck.refused(self.files, URL, (1.0, 60.0), self.history)
        self.assertEqual(found["a.jpg"], precheck.SENT)
        self.assertEqual(precheck.describe(found), "2 trop proches de la précédente, 1 déjà envoyée")
        self.assertNotIn("a.jpg", precheck.refused(self.files, URL, (1.0, 60.0), self.history, current_lot="lot-1"))
        self.history.forget_sent(URL, "lot-1")
        self.assertNotIn("a.jpg", precheck.refused(self.files, URL, (1.0, 60.0), self.history))

    def test_close_pictures_stay_refused_once_their_neighbours_are_sent(self):
        self.history.add_sent(URL, "lot-1", [file_digest(self.files[i]) for i in (0, 1, 4)])
        found = precheck.refused(self.files, URL, (1.0, 60.0), self.history)
        self.assertEqual(precheck.describe(found), "2 trop proches de la précédente, 3 déjà envoyées")

    def test_rules_come_from_the_instance(self):
        self.assertEqual(precheck.server_rules(Client({"defaults": {"duplicate_distance": 2, "duplicate_rotation": 30}})),
                         (2.0, 30.0))
        self.assertIsNone(precheck.server_rules(Client({"defaults": {"duplicate_distance": None}})))
        self.assertEqual(precheck.server_rules(Client(ApiError(500, "x"))), precheck.DEFAULT_RULES)


if __name__ == "__main__":
    unittest.main()
