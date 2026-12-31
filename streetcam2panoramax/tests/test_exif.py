"""Ce que les EXIF des images extraites disent de la prise de vue : precision, pose, sensibilite ; jamais le boitier."""
import io
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime, timezone

from PIL import Image

import synth
from streetcam2panoramax_cli import frames, geotag
from streetcam2panoramax_cli.exif import add_gps, build_exif
from streetcam2panoramax_cli.track import FramePlan, GpsPoint


def point(dop=None, fix=None):
    return GpsPoint(t=0.0, utc=datetime(2026, 12, 7, 9, 15, tzinfo=timezone.utc), lat=48.8478, lon=2.4272,
                    dop=dop, fix=fix)


def reread(exif):
    """Les EXIF tels qu'un autre logiciel les lira dans le JPEG."""
    data = io.BytesIO()
    Image.new("RGB", (8, 8)).save(data, "JPEG", exif=exif.tobytes())
    found = Image.open(data).getexif()
    return found, found.get_ifd(0x8825), found.get_ifd(0x8769)


class DopTest(unittest.TestCase):
    def test_written_with_a_fix(self):
        for fix in (2, 3, None):
            with self.subTest(fix=fix):
                self.assertAlmostEqual(float(reread(build_exif(point(1.17, fix)))[1][11]), 1.17, places=2)

    def test_absent_without_fix_or_value(self):
        for dop, fix in ((99.99, 0), (2.0, 1), (None, 3), (0.0, 3)):
            with self.subTest(dop=dop, fix=fix):
                self.assertNotIn(11, reread(build_exif(point(dop, fix)))[1])

    def test_a_new_position_drops_the_old_value(self):
        exif = build_exif(point(1.5, 3))
        add_gps(exif, point(None, 3))
        self.assertNotIn(11, reread(exif)[1])


class CameraTest(unittest.TestCase):
    def test_exposure_and_iso(self):
        sub = reread(build_exif(point(), exposure=0.0333, iso=803))[2]
        self.assertAlmostEqual(float(sub[0x829A]), 0.0333, places=4)
        self.assertEqual(sub[0x8827], 803)

    def test_nothing_invented(self):
        sub = reread(build_exif(point()))[2]
        self.assertFalse({0x829A, 0x8827, 0xA431} & set(sub))


class VideoTest(unittest.TestCase):
    SERIAL = "C000SERIAL42"

    def video(self, payloads, **kwargs):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "v.mp4")
        synth.make_mp4(path, payloads, **kwargs)
        return path

    def test_readings_follow_the_video(self):
        rows = [(48.8478, 2.4272, 60.0, 4.0, 9837, 33300.0, 1.2, 3)]
        path = self.video([synth.gps9_payload(rows, extra=synth.exposure_streams([0.01, 0.02], [100, 200])),
                           synth.gps9_payload(rows, extra=synth.exposure_streams([0.03, 0.033], [400, 1600]))],
                          serial=self.SERIAL)
        exposure = frames.camera_readings(path)
        self.assertEqual(exposure["SHUT"][0], [0.0, 0.5, 1.0, 1.5])
        self.assertEqual(exposure["ISOE"][1], [100, 200, 400, 1600])
        self.assertEqual(frames._at(exposure, "ISOE", 1.1), 400)
        self.assertAlmostEqual(frames._at(exposure, "SHUT", 0.4), 0.02, places=5)

    def test_video_saying_nothing(self):
        exposure = frames.camera_readings(self.video([synth.gps9_payload([])]))
        self.assertIsNone(frames._at(exposure, "SHUT", 0.0))

    def test_not_a_video(self):
        self.assertEqual(frames.camera_readings(__file__), {})

    def assert_no_serial(self, path):
        with Image.open(path) as im:
            ex = im.getexif()
            self.assertFalse({0xA431, 0xC62F} & (set(ex) | set(ex.get_ifd(0x8769))))
        with open(path, "rb") as f:
            self.assertNotIn(self.SERIAL.encode(), f.read())

    def test_the_serial_of_the_video_is_never_written(self):
        """L'extraction entiere, avec un decodeur video factice : le numero est dans la video, pas dans l'image."""
        path = self.video([synth.gps9_payload([], extra=synth.exposure_streams([0.01], [100]))], serial=self.SERIAL)
        frame = types.SimpleNamespace(pts=0, to_image=lambda: Image.new("RGB", (16, 8)))
        stream = types.SimpleNamespace(time_base=1.0, start_time=0, average_rate=30)
        class Container:
            streams = types.SimpleNamespace(video=[stream])
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def seek(self, *a, **k): pass
            def decode(self, _stream): return iter([frame])
        sys.modules["av"], before = types.SimpleNamespace(open=lambda _p: Container()), sys.modules.get("av")
        try:
            written = frames.extract_frames(path, [FramePlan(t=0.0, point=point(), heading=None)],
                                            os.path.join(os.path.dirname(path), "out"), model="HERO11 Black")
        finally:
            sys.modules.pop("av")
            if before:
                sys.modules["av"] = before
        self.assertEqual(len(written), 1)
        self.assert_no_serial(written[0][1])

    def test_geotagging_drops_a_serial_the_photo_had(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src, dst = os.path.join(tmp.name, "in"), os.path.join(tmp.name, "out")
        os.makedirs(src)
        exif = Image.Exif()
        exif.get_ifd(0x8769)[0x9003] = "2026:12:07 09:15:00"
        exif.get_ifd(0x8769)[0x9011] = "+00:00"
        exif.get_ifd(0x8769)[0xA431] = self.SERIAL
        Image.new("RGB", (16, 8)).save(os.path.join(src, "a.jpg"), exif=exif.tobytes())
        track = [point(), point()]
        track[0].utc, track[1].utc = (datetime(2026, 12, 7, 9, 14, 59, tzinfo=timezone.utc),
                                      datetime(2026, 12, 7, 9, 15, 1, tzinfo=timezone.utc))
        for p in track:
            p.t = (p.utc - geotag.EPOCH).total_seconds()
        geotag.geotag_folder(src, dst, track)
        self.assert_no_serial(os.path.join(dst, "a.jpg"))

    def test_a_copy_of_a_photo_already_located_loses_the_serial(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src, dst = os.path.join(tmp.name, "in"), os.path.join(tmp.name, "out")
        os.makedirs(src)
        exif = build_exif(point())
        exif.get_ifd(0x8769)[0xA431] = self.SERIAL
        Image.new("RGB", (16, 8)).save(os.path.join(src, "a.jpg"), exif=exif.tobytes())
        result = geotag.geotag_folder(src, dst, [point(), point()])
        self.assertEqual(result.already_gps, ["a.jpg"])
        self.assert_no_serial(os.path.join(dst, "a.jpg"))


if __name__ == "__main__":
    unittest.main()
