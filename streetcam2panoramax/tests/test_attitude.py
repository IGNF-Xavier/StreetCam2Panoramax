import json
import math
import os
import struct
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from streetcam2panoramax_cli import attitude, gpmf, service
from streetcam2panoramax_cli.history import UploadHistory
from streetcam2panoramax_cli.panoramax_api import PanoramaxClient
from streetcam2panoramax_cli.track import FramePlan, GpsPoint

from synth import container, gps9_payload, klv, make_mp4
from test_manage import FakeServer

LEVEL = (0.0, 1.0, 0.0)
NO_TURN = (1.0, 0.0, 0.0, 0.0)
NOON = datetime(2026, 12, 7, 11, 16, tzinfo=timezone.utc)
NIGHT = datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)


def tilted(pitch, roll):
    p, r = math.radians(pitch), math.radians(roll)
    return (math.cos(p) * math.sin(r), math.cos(p) * math.cos(r), -math.sin(p))


def sensors(grav, iori=NO_TURN, rep=4):
    def stream(key, values):
        data = b"".join(struct.pack(">%dh" % len(values), *[round(v * 32767) for v in values]) for _ in range(rep))
        return container(b"STRM", klv(key, b"s", 2 * len(values), rep, data))

    return gps9_payload([], with_gps=False, extra=stream(b"GRAV", grav) + stream(b"IORI", iori))


class AttitudeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name

    def photo(self, name, content=b"jpeg"):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as f:
            f.write(content)
        return path

    def assertAngles(self, found, pitch, roll):
        self.assertAlmostEqual(found[0], pitch, places=1)
        self.assertAlmostEqual(found[1], roll, places=1)

    def test_signs(self):
        self.assertAngles(attitude.angles(LEVEL, NO_TURN), 0, 0)
        self.assertAngles(attitude.angles(tilted(6, 0), NO_TURN), 6, 0)  # vise vers le haut
        self.assertAngles(attitude.angles(tilted(0, 20), NO_TURN), 0, 20)  # cote droit descendu
        half = math.radians(5)  # rotation de l'image de 10 degres autour de l'axe droit
        self.assertAngles(attitude.angles(LEVEL, (math.cos(half), math.sin(half), 0, 0)), -10, 0)

    def test_sun(self):
        self.assertAlmostEqual(attitude.sun_elevation(NOON, 48.85, 2.43), 18.4, delta=1)
        self.assertLess(attitude.sun_elevation(NIGHT, 48.85, 2.43), -20)

    def video(self, gravities):
        path = os.path.join(self.folder, "v.mp4")
        make_mp4(path, [sensors(g) for g in gravities])
        return path

    def frames(self, count, when=NOON):
        return [(FramePlan(t=float(i), point=GpsPoint(t=float(i), utc=when, lat=48.85, lon=2.43, alt=50), heading=0),
                 self.photo("img_%d.jpg" % i)) for i in range(count)]

    def test_values_of_a_video(self):
        video = self.video([tilted(4, 1), tilted(5, 21), tilted(4, 0), tilted(16, 2)])
        with mock.patch.object(attitude, "supported", return_value=True):
            values, without = attitude.of_video(video, self.frames(4))
        self.assertEqual(sorted(values), ["img_0.jpg", "img_1.jpg", "img_2.jpg"])  # 16 degres : ecarte
        self.assertEqual(without, 1)
        self.assertEqual((values["img_1.jpg"]["pitch"], values["img_1.jpg"]["roll"]), (5.0, 21.0))

    def test_nothing_at_night_or_for_an_unchecked_camera(self):
        video = self.video([tilted(4, 1)])
        with mock.patch.object(attitude, "supported", return_value=True):
            self.assertEqual(attitude.of_video(video, self.frames(1, NIGHT)), ({}, 1))
        self.assertEqual(attitude.of_video(video, self.frames(1)), ({}, 1))

    def test_fields_only_for_the_noted_photo(self):
        kept, other = self.photo("a.jpg"), self.photo("b.jpg")
        attitude.remember(self.folder, {"a.jpg": {"pitch": 4.1, "roll": -0.8, "octets": 4},
                                        "b.jpg": {"pitch": 1, "roll": 1, "octets": 999}}, ["a.jpg", "b.jpg"])
        self.assertEqual(attitude.upload_fields([kept, other]),
                         {"a.jpg": {attitude.PITCH_FIELD: "4.1", attitude.ROLL_FIELD: "-0.8"}})
        attitude.remember(self.folder, {}, ["a.jpg", "b.jpg"])  # reextraction sans capteurs
        self.assertFalse(os.path.exists(os.path.join(self.folder, attitude.FILE)))

    XMP = (b'\xff\xd8<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:Description GPano:PosePitchDegrees="9.0" '
           b'GPano:PoseRollDegrees="348.5"><Camera:Pitch>123/10</Camera:Pitch></rdf:Description></x:xmpmeta>')

    def test_fields_of_another_camera(self):
        both = self.photo("both.jpg", self.XMP)  # Camera passe avant GPano, comme sur le serveur
        self.assertEqual(attitude.of_photo(both), (12.3, -11.5))
        self.assertIsNone(attitude.of_photo(self.photo("pitch.jpg", self.XMP.replace(b"PoseRoll", b"Other"))))
        self.assertIsNone(attitude.of_photo(self.photo("steep.jpg", self.XMP.replace(b"123/10", b"80"))))
        self.assertIsNone(attitude.of_photo(self.photo("plain.jpg")))
        value = json.loads(attitude.tags([both])["both.jpg"][0]["value"])
        self.assertEqual(value, {"v": 1, "tangage": 12.3, "roulis": -11.5, "source": "exif"})
        self.assertEqual(attitude.upload_fields([both]), {})  # le serveur les lit deja

    def test_tag_matches_the_fields_sent(self):
        photo = self.photo("a.jpg", self.XMP)
        attitude.remember(self.folder, {"a.jpg": {"pitch": 4.1, "roll": -0.8, "octets": len(self.XMP)}}, ["a.jpg"])
        value = json.loads(attitude.tags([photo])["a.jpg"][0]["value"])
        self.assertEqual(value, {"v": 1, "tangage": 4.1, "roulis": -0.8, "source": "gopro", "incertitude": 2.0})

    def test_values_follow_the_geotagged_copy(self):
        src, dst = os.path.join(self.folder, "src"), os.path.join(self.folder, "dst")
        os.mkdir(src), os.mkdir(dst)
        self.photo(os.path.join("src", "a.jpg"))
        copy = self.photo(os.path.join("dst", "a.jpg"), b"jpeg plus gps")
        attitude.remember(src, {"a.jpg": {"pitch": 4.1, "roll": 1.2, "octets": 4}}, ["a.jpg"])
        attitude.carry(src, dst, ["a.jpg"])
        self.assertEqual(attitude.upload_fields([copy])["a.jpg"][attitude.PITCH_FIELD], "4.1")

    def test_unreadable_file_is_left_alone(self):
        path = self.photo(attitude.FILE, b"{oups")
        attitude.remember(self.folder, {"a.jpg": {}}, ["a.jpg"])
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"{oups")

    def test_upload_sends_the_angles(self):
        photo = self.photo("img_000001.jpg")
        attitude.remember(self.folder, {"img_000001.jpg": {"pitch": 4.1, "roll": 1.2, "octets": 4}},
                          ["img_000001.jpg"])
        server, bodies = FakeServer(), []
        original = server.request

        def spy(method, url, headers, body, timeout):
            if url.endswith("/files") and method == "POST":
                bodies.append(body)
            return original(method, url, headers, body, timeout)

        server.request = spy
        client = PanoramaxClient("https://pano.test", token="TOK", transport=server)
        history = UploadHistory(os.path.join(self.folder, "uploads.json"))
        service.upload_folder(client, self.folder, [photo], "lot", history=history)
        self.assertIn(b'name="override_Xmp.GPano.PosePitchDegrees"\r\n\r\n4.1\r\n', bodies[0])
        self.assertIn(b'name="override_Xmp.GPano.PoseRollDegrees"\r\n\r\n1.2\r\n', bodies[0])
        self.assertIn(b'camera:attitude', bodies[0])


if __name__ == "__main__":
    unittest.main()
