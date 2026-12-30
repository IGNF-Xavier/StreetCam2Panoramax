import json
import os
import tempfile
import unittest

from streetcam2panoramax_cli import calibration, service
from streetcam2panoramax_cli.history import UploadHistory
from streetcam2panoramax_cli.panoramax_api import PanoramaxClient

from test_manage import FakeServer


class CalibrationTest(unittest.TestCase):
    def setUp(self):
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


if __name__ == "__main__":
    unittest.main()
