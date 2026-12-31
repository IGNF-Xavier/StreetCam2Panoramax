"""De la video a l'envoi : ce que les nouveaux tags disent, relu comme Panoramax2Vector le lira."""
import math
import os
import struct
import tempfile
import unittest
from datetime import datetime, timezone

from PIL import Image

import synth
from streetcam2panoramax_cli import calibration, capture, objects, retag, service
from streetcam2panoramax_cli.geometry import calibration_tags
from streetcam2panoramax_cli.history import UploadHistory
from streetcam2panoramax_cli.panoramax_api import PanoramaxClient
from streetcam2panoramax_cli.track import FramePlan, GpsPoint
from test_core import FakeTransport

ROWS = [(48.8478, 2.4272, 60.0, 4.0, 9837, 33300.0, 1.2, 3)]


def gyro(samples):
    """Flux GYRO : (z, x, y) bruts en rad/s, echelle 1000."""
    data = b"".join(struct.pack(">3h", *(round(v * 1000) for v in s)) for s in samples)
    return synth.container(b"STRM", synth.klv(b"SCAL", b"s", 2, 1, struct.pack(">h", 1000))
                           + synth.klv(b"GYRO", b"s", 6, len(samples), data))


class CaptureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name

    def photo(self, name, lat):
        exif = Image.Exif()
        ifd = exif.get_ifd(0x8769)
        ifd[0x9003], ifd[0x9011] = "2026:12:07 09:15:0%s" % name[0], "+00:00"
        gps = exif.get_ifd(0x8825)
        from streetcam2panoramax_cli.exif import add_gps

        add_gps(exif, GpsPoint(t=0, utc=datetime(2026, 12, 7, 9, 15, int(name[0]), tzinfo=timezone.utc), lat=lat,
                               lon=2.4272, dop=1.2, fix=3), 0.0)
        path = os.path.join(self.folder, name)
        Image.new("RGB", (1920, 1080)).save(path, "JPEG", exif=exif.tobytes())
        return path

    def test_rotation_and_axes(self):
        video = os.path.join(self.folder, "v.mp4")
        synth.make_mp4(video, [synth.gps9_payload(ROWS, extra=gyro([(-1.0, 0.0, 0.0)] * 200))])
        from streetcam2panoramax_cli import gpmf

        times, rates = gpmf.read_gyroscope(video)
        self.assertEqual(len(times), 200)
        self.assertEqual(rates[0], [0.0, 1.0, 0.0])  # autour de la verticale de l'image
        found = capture.rotation(times, rates, 0.5, 0.02, 957.0, 1920)
        self.assertEqual(found, {"v": 1, "rotation_dps": 57.3, "flou_px": round(957 * 0.02, 1)})
        roll = [[0.0, 0.0, 1.0]] * 200
        self.assertEqual(capture.rotation(times, roll, 0.5, 0.02, 957.0, 1920)["flou_px"], round(0.26 * 1920 * 0.02, 1))
        self.assertIsNone(capture.rotation(times, rates, 0.5, 0.02, 0.0, 1920))

    def test_motion_only_from_a_checked_camera(self):
        video = os.path.join(self.folder, "v.mp4")
        synth.make_mp4(video, [synth.gps9_payload(ROWS, extra=gyro([(-1.0, 0.0, 0.0)] * 200))])
        path = self.photo("1.jpg", 48.8478)
        frames = [(FramePlan(t=0.5, point=GpsPoint(0, datetime.now(timezone.utc), 48.8, 2.4, dop=1.2, fix=3),
                             heading=0.0), path)]
        for name, value in (("_focal", lambda _video: (957.0, 1920)),):
            self.addCleanup(setattr, capture, name, getattr(capture, name))
            setattr(capture, name, value)
        for target, name, value in ((capture.gpmf, "read_exposure", lambda _video: {"SHUT": ([0.0], [0.02])}),
                                    (capture.attitude, "supported", lambda _video: True)):
            self.addCleanup(setattr, target, name, getattr(target, name))
            setattr(target, name, value)
        self.assertIn("camera:motion", capture.of_video(video, frames, {})["1.jpg"])
        capture.attitude.supported = lambda _video: False
        self.assertNotIn("camera:motion", capture.of_video(video, frames, {})["1.jpg"])

    def test_accuracy_follows_the_gps(self):
        self.assertEqual(capture.accuracy(1.1, 3), {"v": 1, "dop": 1.1, "h_m": 3.3, "origine": "gps", "fixe": 3})
        for dop, fix in ((None, 3), (99.9, 0), (40.0, 3)):
            self.assertIsNone(capture.accuracy(dop, fix))

    def upload(self, files):
        transport = FakeTransport()
        client = PanoramaxClient("https://pano.test", token="TOK", transport=transport)
        sent, log = {}, []

        def add_file(lot, path, semantics=None, annotations=None, fields=None, **_kw):
            sent[os.path.basename(path)] = (semantics or [], annotations or [], fields or {})

        client.add_file = add_file
        service.upload_folder(client, self.folder, files, "t", "owner-only",
                              history=UploadHistory(os.path.join(self.folder, "h.json")), log=log.append)
        return sent, log

    def test_what_is_sent_is_read_back(self):
        files = [self.photo("%d.jpg" % i, 48.8478 + i * 0.00006) for i in range(1, 4)]
        video = os.path.join(self.folder, "v.mp4")
        synth.make_mp4(video, [synth.gps9_payload(ROWS)])
        frames = [(FramePlan(t=1.5, point=GpsPoint(0, datetime.now(timezone.utc), 48.8, 2.4, dop=1.2, fix=3),
                             heading=0.0), p) for p in files]
        capture.remember(self.folder, capture.of_video(video, frames, {"width": 1920, "height": 1080, "fps": 29.97}),
                         [os.path.basename(p) for p in files])
        calibration.set_height(files, 1.2)
        calibration.set_skipped(self.folder, "3.jpg", True)
        import json

        path = os.path.join(self.folder, calibration.FILE)
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        taken = calibration.positions(files)["1.jpg"]["t"]
        doc["reperes"] = [{"id": "r1", "photo": "1.jpg", "heure": "2026-12-07T09:15:01Z", "t": taken, "lon": 2.4272,
                           "lat": 48.84786, "e": 1.0, "n": 0.0, "calcule": [2.4272, 48.8479],
                           "vrai": [2.427213, 48.8479], "ref": "", "u": 960.0, "v": 800.0, "objectif": ""}]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        calibration.apply_shifts(files)
        sent, log = self.upload(files)
        ids = {name: fields["picture_id"] for name, (_s, _a, fields) in sent.items()}
        self.assertEqual(len(set(ids.values())), 3)
        read = {name: calibration_tags.read({"semantics": s}) for name, (s, _a, _f) in sent.items()}
        for name, found in read.items():
            self.assertEqual(found.problems, (), name)
            self.assertEqual((found.video.width, found.frame.video, found.frame.seconds), (1920, "v.mp4", 1.5))
            self.assertEqual((found.accuracy.meters, found.accuracy.origin), (3.6, "gps"))  # un seul arret
        self.assertEqual(read["2.jpg"].landmarks[0].picture, ids["1.jpg"])
        self.assertEqual(read["2.jpg"].landmarks[0].pixel, (0.5, 0.7407))
        self.assertEqual(read["3.jpg"].skipped_pictures, (ids["3.jpg"],))
        (annotation,) = sent["1.jpg"][1]
        self.assertEqual(calibration_tags.annotation_role(annotation), ("landmark", "r1"))
        self.assertEqual(annotation["shape"], [951, 791, 970, 810])
        self.assertEqual(objects.from_folder({"1.jpg": {"annotations": [annotation]}}), [])
        self.assertTrue(any("celle du GPS" in line for line in log), log)
        # une reprise garde les identifiants
        again, _log = self.upload(files)
        self.assertEqual({n: f["picture_id"] for n, (_s, _a, f) in again.items()}, ids)

    def test_accuracy_after_a_measurable_fix(self):
        original = calibration.shift_math.check
        self.addCleanup(setattr, calibration.shift_math, "check", original)
        calibration.shift_math.check = lambda marks: ([(0.2, None), (1.4, None), (2.0, None)], 0)
        self.assertEqual(calibration.fixed_accuracy(self.folder), {"h_m": 1.4, "residu_m": 1.4})
        calibration.shift_math.check = lambda marks: ([(0.1, None)] * 3, 0)
        self.assertEqual(calibration.fixed_accuracy(self.folder)["h_m"], 0.5)

    def test_values_corrected_elsewhere_are_accepted(self):
        current = [{"key": "p2v|camera:height", "value": '{"m": 1.3, "v": 1}'},
                   {"key": "camera:height", "value": '{"v":1,"m":1.2}'}, {"key": "note", "value": "a"}]
        actions = retag.changes(current, {"camera:height": ['{"v":1,"m":1.3}'], "note": ["a"]})
        self.assertEqual(actions, [{"key": "camera:height", "value": '{"v":1,"m":1.2}', "action": "delete"}])


if __name__ == "__main__":
    unittest.main()
