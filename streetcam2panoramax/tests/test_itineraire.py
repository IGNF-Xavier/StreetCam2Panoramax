import json
import unittest
from datetime import date

from streetcam2panoramax_cli import itineraire as it
from streetcam2panoramax_cli import services_velo
from streetcam2panoramax_cli.panoramax_api import Response, Transport

LAT = 48.85
D = 0.001  # environ 73 m en longitude, 110 m en latitude


def grid_osm(oneway_direct=False):
    """Deux rues paralleles (basse : directe ; haute : detour) reliees a leurs extremites."""
    pos = {1: (2.0, LAT), 2: (2.0 + 4 * D, LAT), 3: (2.0, LAT + D), 4: (2.0 + 4 * D, LAT + D)}
    nodes = [{"type": "node", "id": i, "lon": p[0], "lat": p[1]} for i, p in pos.items()]
    direct = {"highway": "residential", "name": "Directe"}
    if oneway_direct:
        direct["oneway"] = "-1"
    ways = [([1, 2], direct), ([1, 3], {"highway": "residential"}), ([3, 4], {"highway": "residential", "name": "Haute"}),
            ([4, 2], {"highway": "residential"})]
    return {"elements": nodes + [{"type": "way", "id": 10 + i, "nodes": n, "tags": t} for i, (n, t) in enumerate(ways)]}


def network(osm, covered=()):
    plane = it.Plane(LAT)
    cov = it.Coverage(plane)
    for line, day in covered:
        cov.add(line, day)
    return it.build_network(osm, cov, date(2024, 1, 1))


DIRECT = [(2.0, LAT), (2.0 + 4 * D, LAT)]


class RouteTest(unittest.TestCase):
    def names(self, net, detour):
        path, direct = it.choose(net, 1, 2, detour)
        return [p["name"] for p in it.path_parts(net, path)]

    def test_detour_through_street_never_photographed(self):
        net = network(grid_osm(), [(DIRECT, date(2026, 1, 1))])
        self.assertIn("Haute", self.names(net, 1.0))
        self.assertEqual(self.names(net, 0.1), ["Directe"])  # detour trop grand : on reste direct

    def test_old_capture_is_collected_again(self):
        net = network(grid_osm(), [(DIRECT, date(2020, 1, 1))])
        self.assertEqual(it.choose(net, 1, 2, 1.0)[0][0][2].status, it.OLD)

    def test_crossing_track_does_not_cover(self):
        across = [(2.0 + 2 * D, LAT - D), (2.0 + 2 * D, LAT + D / 2)]
        net = network(grid_osm(), [(across, date(2026, 1, 1))])
        self.assertEqual({e.status for e in net.edges if e.name == "Directe"}, {it.NEVER})

    def test_oneway_is_respected(self):
        self.assertIn("Haute", self.names(network(grid_osm(oneway_direct=True)), 0.0))

    def test_rules(self):
        self.assertIsNone(it.bike_rules({"highway": "motorway"}))
        self.assertIsNone(it.bike_rules({"highway": "footway"}))
        self.assertEqual(it.bike_rules({"highway": "residential", "oneway": "yes", "oneway:bicycle": "no"})[1:],
                         (True, True))

    def test_tile_decoding(self):
        def field(number, payload):
            return bytes([number << 3 | 2, len(payload)]) + payload

        geometry = bytes([9, 0, 0, 10, 200, 1, 0])  # MoveTo(0,0), LineTo(100,0)
        feature = field(2, bytes([0, 0])) + field(4, geometry)
        layer = field(1, b"sequences") + field(2, feature) + field(3, b"date") + field(4, field(1, b"2023-05-06"))
        (props, lines), = it.decode_tile(field(3, layer))
        self.assertEqual(props, {"date": "2023-05-06"})
        self.assertEqual(lines, [[(0.0, 0.0), (100 / 4096, 0.0)]])

    def test_whole_plan_and_gpx(self):
        class Fake(Transport):
            def request(self, method, url, headers, body, timeout):
                if url.endswith(".mvt"):
                    return Response(204)
                return Response(200, {}, json.dumps(grid_osm()).encode())

        route = it.plan_route((2.0, LAT), (2.0 + 4 * D, LAT), transport=Fake(), today=date(2026, 1, 1))
        self.assertGreater(route.new_length, 200)
        self.assertEqual(it.to_gpx(route).count("<trkpt"), 2)
        with self.assertRaises(ValueError):
            it.plan_route((2.0, LAT), (3.0, LAT), transport=Fake())
        stepped = it.plan_route((2.0, LAT), (2.0 + 4 * D, LAT), transport=Fake(), today=date(2026, 1, 1),
                                steps=[(2.0, LAT + D)])
        self.assertIn((2.0, LAT + D), [p for part in stepped.parts for p in part["points"]])  # passe par l'etape
        with self.assertRaises(it.Cancelled):
            it.plan_route((2.0, LAT), (2.0 + 4 * D, LAT), transport=Fake(), cancelled=lambda: True)

    def test_step_is_inserted_where_it_fits(self):
        start, end = (2.0, LAT), (2.1, LAT)
        first = it.insert_step(start, [], end, (2.07, LAT))
        self.assertEqual(it.insert_step(start, first, end, (2.02, LAT + D)), [(2.02, LAT + D), (2.07, LAT)])
        self.assertEqual(it.insert_step(start, first, end, (2.09, LAT)), [(2.07, LAT), (2.09, LAT)])

    def test_long_corridor_is_cut(self):
        self.assertEqual(len(it.chunks((2.0, LAT), (2.2, LAT))), 3)
        self.assertIn("around:", it.overpass_query((2.0, LAT), (2.01, LAT), 400))

    def test_external_services(self):
        asked = []

        class Fake(Transport):
            def request(self, method, url, headers, body, timeout):
                asked.append((method, url, headers, body))
                if "graphhopper" in url:
                    return Response(200, {}, json.dumps({"paths": [{"points": {"coordinates": [[2.0, LAT], [2.004, LAT]]}}]}).encode())
                if "geovelo" in url:  # polyline precision 6 : (48.85, 2.0) puis (48.85, 2.004)
                    return Response(200, {}, json.dumps([{"sections": [{"geometry": "_dqd|A_gayB?_yF"}]}]).encode())
                if url.endswith(".mvt"):
                    return Response(204)
                return Response(200, {}, json.dumps(grid_osm()).encode())

        for cls in (services_velo.GraphHopper, services_velo.Geovelo):
            route = it.plan_route((2.0, LAT), (2.004, LAT), transport=Fake(), service=cls("CLE", Fake()))
            self.assertEqual(route.engine, cls.label)
            self.assertAlmostEqual(route.length, 293, delta=5)
        self.assertIn("CLE", [a[2].get("Api-Key") for a in asked])
        self.assertEqual(services_velo.decode_polyline("_dqd|A_gayB?_yF"), [(2.0, 48.85), (2.004, 48.85)])
        with self.assertRaises(ValueError):
            services_velo.Geovelo("")


if __name__ == "__main__":
    unittest.main()
