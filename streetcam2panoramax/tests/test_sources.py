"""Positions hors GoPro : piste CAMM, bloc Insta360, fichier FIT. Fichiers synthetiques d'apres les formats."""
import os
import struct
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from streetcam2panoramax_cli import service  # noqa: E402
from streetcam2panoramax_cli.embedded import INSTA360_MAGIC, MP4_EPOCH, read_video  # noqa: E402
from streetcam2panoramax_cli.fit import FIT_EPOCH, read_fit  # noqa: E402

START = datetime(2026, 5, 1, 10, 0, 0, tzinfo=timezone.utc)


def box(name, payload):
    return struct.pack(">I4s", 8 + len(payload), name.encode("latin1")) + payload


def mp4(samples=(), position=None, seconds=20, start=START):
    """MP4 minimal : un echantillon par seconde dans une piste `camm` facultative."""
    mdat = box("mdat", b"".join(samples))
    ftyp = box("ftyp", b"isom\0\0\0\0")
    created = int((start - MP4_EPOCH).total_seconds())
    moov = box("mvhd", struct.pack(">IIIII", 0, created, created, 1000, seconds * 1000) + b"\0" * 80)
    if position:
        text = "%+.4f%+.4f/" % position
        moov += box("udta", box("\xa9xyz", struct.pack(">HH", len(text), 0) + text.encode()))
    if samples:
        offset = len(ftyp) + 8
        offsets = []
        for s in samples:
            offsets.append(offset)
            offset += len(s)
        stbl = (box("stsd", struct.pack(">II", 0, 1) + box("camm", b"\0" * 8))
                + box("stts", struct.pack(">IIII", 0, 1, len(samples), 1000))
                + box("stsc", struct.pack(">IIIII", 0, 1, 1, 1, 1))
                + box("stsz", struct.pack(">III", 0, 0, len(samples)) + b"".join(struct.pack(">I", len(s)) for s in samples))
                + box("stco", struct.pack(">II", 0, len(offsets)) + b"".join(struct.pack(">I", o) for o in offsets)))
        mdia = box("mdhd", struct.pack(">IIIII", 0, 0, 0, 1000, 0)) + box("minf", box("stbl", stbl))
        moov += box("trak", box("mdia", mdia))
    return ftyp + mdat + box("moov", moov)


def insta360(times, table=False):
    gps = b"".join(struct.pack("<QHcdcdcddd", int(t), 500, b"A", 48.0 + i * 0.0001, b"N", 2.0, b"E", 10.0, 90.0, 35.0)
                   for i, t in enumerate(times))
    meta = b"m" * 40
    body = meta + struct.pack("<BBI", 1, 1, len(meta)) + gps + struct.pack("<BBI", 0, 7, len(gps))
    if table:  # table des positions en dernier, sans descripteurs exploitables entre les enregistrements
        body = meta + gps
        entries = struct.pack("<BBII", 1, 1, len(meta), 0) + struct.pack("<BBII", 7, 0, len(gps), len(meta))
        body += entries + struct.pack("<BBI", 0, 0, len(entries))
    return body + b"\0" * 32 + struct.pack("<II", len(body) + 72, 3) + INSTA360_MAGIC


def fit_file(rows, message=20):
    fields = [(253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85)] if message == 20 else \
        [(253, 4, 0x86), (0, 2, 0x84), (1, 4, 0x85), (2, 4, 0x85)]
    data = struct.pack("<BBBHB", 0x40, 0, 0, message, len(fields)) + b"".join(struct.pack("BBB", *f) for f in fields)
    for seconds, lat, lon in rows:
        stamp = int((START - FIT_EPOCH).total_seconds()) + seconds
        semi = (int(lat * 2 ** 31 / 180), int(lon * 2 ** 31 / 180))
        data += b"\0" + (struct.pack("<Iii", stamp, *semi) if message == 20 else struct.pack("<IHii", stamp, 250, *semi))
    return struct.pack("<BBHI4s", 12, 16, 100, len(data), b".FIT") + data + b"\0\0"


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = os.path.join(self.tmp.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_camm_positions_and_gps_time(self):
        s5 = [struct.pack("<HHddd", 0, 5, 48.0 + i * 0.0001, 2.0, 30.0) for i in range(10)]
        r = service.resolve_track(self.write("a.mp4", mp4(s5)))
        self.assertEqual((r.device, r.make, len(r.points)), ("CAMM", "", 10))
        self.assertAlmostEqual(r.points[3].t, 3.0)
        self.assertEqual(r.points[0].utc, START)
        gps = (START - datetime(1980, 1, 6, tzinfo=timezone.utc)).total_seconds() + 18
        s6 = [struct.pack("<HHdiddfffffff", 0, 6, gps + i, 3, 48.0 + i * 0.0001, 2.0, 30, 1, 1, 3, 4, 0, 0)
              for i in range(3)]
        info = read_video(self.write("b.mp4", mp4(s6)))
        self.assertEqual(info.gps[0].utc, START)
        self.assertAlmostEqual(info.gps[0].speed, 5.0)

    def test_insta360_trailer_both_layouts(self):
        times = [START.timestamp() + i for i in range(10)]
        for table in (False, True):
            path = self.write("v.mp4", mp4() + insta360(times, table))
            r = service.resolve_track(path)
            self.assertEqual((r.device, len(r.points)), ("Insta360", 10), table)
            self.assertAlmostEqual(r.points[0].t, 0.5)
            self.assertAlmostEqual(r.points[9].lat, 48.0009)

    def test_insta360_local_time_clock(self):
        local = START.replace(hour=12)  # horloge du fichier en heure locale (UTC+2)
        info = read_video(self.write("v.mp4", mp4(start=local) + insta360([START.timestamp() + i for i in range(5)])))
        self.assertAlmostEqual(info.gps[0].t, 0.5)

    def test_no_position_asks_for_a_track(self):
        with self.assertRaises(service.TrackError) as cm:
            service.resolve_track(self.write("n.mp4", mp4()))
        self.assertIn("--gpx", str(cm.exception))
        with self.assertRaises(service.TrackError) as cm:
            service.resolve_track(self.write("x.mp4", mp4(position=(35.5323, 139.7315))))
        self.assertIn("position fixe (35.53230, 139.73150)", str(cm.exception))

    def test_gpx_and_fit_for_any_camera(self):
        video = self.write("n.mp4", mp4())
        gpx = self.write("t.gpx", ('<gpx><trk><trkseg>%s</trkseg></trk></gpx>' % "".join(
            '<trkpt lat="%f" lon="2"><time>2026-05-01T10:00:%02dZ</time></trkpt>' % (48 + i * 0.0001, i)
            for i in range(20))).encode())
        r = service.resolve_track(video, gpx=gpx)
        self.assertEqual((r.source, r.make), ("GPX", ""))
        self.assertGreater(len(r.points), 19)
        for message in (20, 160):
            fit = self.write("t%d.fit" % message, fit_file([(i, 48 + i * 0.0001, 2.0) for i in range(20)], message))
            pts = read_fit(fit)
            self.assertAlmostEqual(pts[5].lat, 48.0005, places=5)
            r = service.resolve_track(video, gpx=fit)
            self.assertAlmostEqual(r.points[0].t, 0.0 if message == 20 else 0.25)

    def test_damaged_files(self):
        self.assertEqual(read_video(self.write("z.mp4", b"\0\0\0\x10moov garbage!!")).gps, [])
        with self.assertRaises(ValueError):
            read_fit(self.write("bad.fit", b"not a fit file at all"))


if __name__ == "__main__":
    unittest.main()
