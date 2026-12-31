"""Le numero de serie du boitier ne sort pas du poste, ou que l'appareil l'ait inscrit."""
import io
import os
import struct
import tempfile
import unittest

from PIL import Image

import synth
from streetcam2panoramax_cli import serial
from streetcam2panoramax_cli.panoramax_api import PanoramaxClient

SERIAL = "C000SERIAL4242"


def segment(marker, content):
    return bytes([0xFF, marker]) + struct.pack(">H", len(content) + 2) + content


def photo(exif_serial=True, gopro=True, xmp=True):
    """JPEG comme en ecrit un appareil, avec un apercu joint apres l'image."""
    exif = Image.Exif()
    exif[0x010F] = "GoPro"
    ifd = exif.get_ifd(0x8769)
    ifd[0x9003] = "2026:12:07 09:15:00"
    if exif_serial:
        ifd[0xA431] = SERIAL
        exif[0xC62F] = SERIAL
    ifd[0x9291] = "250"
    data = io.BytesIO()
    Image.new("RGB", (16, 8), (200, 40, 40)).save(data, "JPEG", exif=exif.tobytes())
    data = data.getvalue()
    extra = b""
    if gopro:
        extra += segment(0xE6, b"GoPro\0" + synth.container(b"DEVC", synth.klv(b"CASN", b"c", 1, len(SERIAL), SERIAL.encode())))
    if xmp:
        extra += segment(0xE1, b'http://ns.adobe.com/xap/1.0/\0<x aux:SerialNumber="' + SERIAL.encode()
                         + b'" aux:LensSerialNumber="OBJ1"><exifEX:BodySerialNumber>' + SERIAL.encode() + b"</exifEX:BodySerialNumber></x>")
    return data[:2] + extra + data[2:] + b"apercu:" + SERIAL.encode()


class ScrubTest(unittest.TestCase):
    def check(self, data):
        clean = serial.scrub(data)
        self.assertNotIn(SERIAL.encode(), clean)
        self.assertEqual(len(clean), len(data))
        with Image.open(io.BytesIO(clean)) as im:
            ex = im.getexif()
            self.assertFalse({0xA431, 0xC62F} & (set(ex) | set(ex.get_ifd(0x8769))))
            self.assertEqual((ex[0x010F], ex.get_ifd(0x8769)[0x9003], ex.get_ifd(0x8769)[0x9291]),
                             ("GoPro", "2026:12:07 09:15:00", "250"))
            with Image.open(io.BytesIO(data)) as before:
                self.assertEqual(im.tobytes(), before.tobytes())
        return clean

    def test_every_place(self):
        self.assertIn(b'aux:LensSerialNumber="OBJ1"', self.check(photo()))

    def test_each_place_alone(self):
        for where in ("exif_serial", "gopro", "xmp"):
            with self.subTest(where=where):
                self.check(photo(**dict({"exif_serial": False, "gopro": False, "xmp": False}, **{where: True})))

    def test_untouched_without_serial_or_not_a_jpeg(self):
        data = photo(False, False, False).split(b"apercu:")[0]
        self.assertEqual(serial.scrub(data), data)
        self.assertEqual(serial.scrub(b"pas une image"), b"pas une image")

    def test_what_is_sent_is_clean_and_the_original_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.jpg")
            with open(path, "wb") as f:
                f.write(photo())
            client = PanoramaxClient.__new__(PanoramaxClient)
            sent = {}

            def call(method, url, raw_body=None, content_type=None):
                sent["body"] = raw_body

                class Answer:
                    def json(self):
                        return {}
                return Answer()

            client._call = call
            client.add_file("lot", path)
            self.assertIn(b"a.jpg", sent["body"])
            self.assertNotIn(SERIAL.encode(), sent["body"])
            with open(path, "rb") as f:
                self.assertEqual(f.read(), photo())


if __name__ == "__main__":
    unittest.main()
