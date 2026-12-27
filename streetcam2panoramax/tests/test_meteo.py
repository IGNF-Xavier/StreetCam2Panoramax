import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

from PIL import Image

from streetcam2panoramax_cli import meteo
from streetcam2panoramax_cli.exif import build_exif
from streetcam2panoramax_cli.panoramax_api import Response
from streetcam2panoramax_cli.track import GpsPoint


class Service:
    def __init__(self, codes):  # heure UTC -> code meteo
        self.codes, self.urls = codes, []

    def request(self, method, url, headers, body, timeout):
        self.urls.append(url)
        day = url.split("start_date=")[1][:10]
        hours = ["%sT%02d:00" % (day, h) for h in range(24)]
        data = {"time": hours, "weather_code": [self.codes.get(h, 3) for h in range(24)],
                "temperature_2m": [7.2] * 24, "precipitation": [0.0] * 24}
        return Response(200, {}, json.dumps({"hourly": data}).encode())


def photo(folder, name, hour, lat=48.85, day=20):
    point = GpsPoint(t=0, utc=datetime(2026, 12, day, hour, 5, tzinfo=timezone.utc), lat=lat, lon=2.35, alt=40,
                     speed=4, dop=1, fix=3)
    path = os.path.join(folder, name)
    Image.new("RGB", (8, 8)).save(path, exif=build_exif(point).tobytes())
    return path


class MeteoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.today = date(2026, 12, 27)

    def test_temps_constant_sur_la_sequence(self):
        files = [photo(self.tmp.name, "a.jpg", 9), photo(self.tmp.name, "b.jpg", 10)]
        service = Service({})
        w = meteo.observe(files, service, self.today)
        self.assertIn({"key": "weather", "value": "clouds"}, w.sequence)
        self.assertIn({"key": "source[weather=clouds]", "value": "Open-Meteo.com"}, w.sequence)
        self.assertIn({"key": "temperature", "value": "7"}, w.sequence)
        self.assertEqual(w.pictures, {})
        self.assertEqual(len(service.urls), 1)
        self.assertIn("nuageux, 7 °C", w.summary)

    def test_changement_de_temps_photo_par_photo(self):
        files = [photo(self.tmp.name, "a.jpg", 9), photo(self.tmp.name, "b.jpg", 12)]
        w = meteo.observe(files, Service({9: 0, 12: 61}), self.today)
        self.assertEqual(w.pictures["a.jpg"][0], {"key": "weather", "value": "sun"})
        self.assertEqual(w.pictures["b.jpg"][0], {"key": "weather", "value": "rain"})
        self.assertNotIn("weather", [t["key"] for t in w.sequence])
        self.assertIn({"key": "temperature", "value": "7"}, w.sequence)

    def test_secteurs_et_archives(self):
        files = [photo(self.tmp.name, "a.jpg", 9), photo(self.tmp.name, "b.jpg", 9, lat=49.3)]
        service = Service({})
        meteo.observe(files, service, self.today)
        self.assertEqual(len(service.urls), 2)
        meteo.observe(files[:1], service, self.today + timedelta(days=200))
        self.assertIn("archive-api", service.urls[-1])

    def test_photo_sans_position(self):
        path = os.path.join(self.tmp.name, "x.jpg")
        Image.new("RGB", (8, 8)).save(path)
        w = meteo.observe([photo(self.tmp.name, "a.jpg", 9), path], Service({}), self.today)
        self.assertEqual(w.missing, 1)
        self.assertEqual(w.sequence, [])  # pas de tag global si une photo est inconnue
        self.assertEqual(list(w.pictures), ["a.jpg"])

    def test_la_saisie_l_emporte(self):
        files = [photo(self.tmp.name, "a.jpg", 9), photo(self.tmp.name, "b.jpg", 12)]
        w = meteo.observe(files, Service({9: 0, 12: 61}), self.today)
        sequence, extra = meteo.merge(w, [{"key": "weather", "value": "fog"}], {})
        self.assertEqual([t["value"] for t in sequence if t["key"] == "weather"], ["fog"])
        self.assertEqual(extra, {})
        _, extra = meteo.merge(w, [], {"a.jpg": {"semantics": [{"key": "weather", "value": "snow"}]}})
        self.assertEqual(list(extra), ["b.jpg"])
