import json
import unittest

from streetcam2panoramax_cli import geocodage as geo
from streetcam2panoramax_cli.panoramax_api import Response, Transport


class Fake(Transport):
    def __init__(self, score, nominatim=()):
        self.score, self.nominatim, self.urls = score, list(nominatim), []

    def request(self, method, url, headers, body, timeout):
        self.urls.append(url)
        if "nominatim" in url:
            data = self.nominatim
        else:
            data = {"features": [{"geometry": {"coordinates": [2.44, 48.86]},
                                  "properties": {"toponym": "Mairie", "city": ["Montreuil"], "score": self.score}}]}
        return Response(200, {}, json.dumps(data).encode())


class GeocodingTest(unittest.TestCase):
    def test_chosen_suggestion_needs_no_network(self):
        text = geo.encode("Gare de Lyon, 75012 Paris", 2.374677, 48.844162)
        self.assertEqual(geo.resolve(text, transport=None)[:3], ("Gare de Lyon, 75012 Paris", 2.374677, 48.844162))

    def test_geoplateforme_then_nominatim(self):
        good = Fake(0.9)
        self.assertEqual(geo.resolve("mairie", (2.4, 48.8), good).label, "Mairie, Montreuil")
        self.assertEqual(len(good.urls), 1)
        self.assertIn("lat=48.80000", good.urls[0])
        abroad = Fake(0.2, [{"display_name": "Big Ben", "lon": "-0.12", "lat": "51.50"}])
        self.assertTrue(geo.resolve("big ben", transport=abroad).source.startswith("Nominatim"))
        self.assertEqual(geo.resolve("vague", transport=Fake(0.2)).source, "Géoplateforme")

    def test_suggestions(self):
        places = geo.suggestions({"results": [{"fulltext": "Gare, Paris", "x": 2.3, "y": 48.8, "kind": "gare",
                                               "country": "PositionOfInterest"}]})
        self.assertEqual(places[0].label, "Gare, Paris (gare)")


if __name__ == "__main__":
    unittest.main()
