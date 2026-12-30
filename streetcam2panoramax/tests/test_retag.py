import json
import tempfile
import unittest

from streetcam2panoramax_cli import retag, service
from streetcam2panoramax_cli.history import UploadHistory
from streetcam2panoramax_cli.panoramax_api import PanoramaxClient
from test_manage import FakeServer


def picture(pid, name, semantics=(), size=(1920, 1080)):
    return {"id": pid, "properties": {"original_file:name": name, "semantics": list(semantics), "annotations": [],
                                      "pers:interior_orientation": {"camera_manufacturer": "GoPro",
                                                                    "camera_model": "HERO11 Black",
                                                                    "sensor_array_dimensions": list(size)}}}


class RetagTest(unittest.TestCase):
    def setUp(self):
        self.server = FakeServer()
        self.client = PanoramaxClient("https://pano.test", transport=self.server)
        self.client.token = "TOK"
        self.server.cols["C1"] = {"id": "C1", "title": "ancienne", "geovisio:visibility": "anyone",
                                  "semantics": [{"key": "transport", "value": "car"}]}
        self.server.items["C1"] = [picture("p1", "a.jpg", [{"key": "weather", "value": "rain"}]), picture("p2", "b.jpg")]

    def tags(self, i):
        return {(t["key"], t["value"]) for t in self.server.items["C1"][i]["properties"]["semantics"]}

    def test_only_differences_are_sent_and_an_empty_list_removes(self):
        current = [{"key": "a", "value": "1"}, {"key": "b", "value": "2"}]
        self.assertEqual(retag.changes(current, {"a": ["1"]}), [])
        self.assertEqual(retag.changes(current, {"a": ["3"], "b": []}),
                         [{"key": "a", "value": "1", "action": "delete"}, {"key": "a", "value": "3", "action": "add"},
                          {"key": "b", "value": "2", "action": "delete"}])

    def test_campaign_sent_without_this_tool(self):
        wanted = {"transport": ["bike"], "weather": ["clouds"]}
        self.assertEqual(retag.campaign(self.client, "C1", wanted, dry_run=True), 3)
        self.assertEqual(self.server.cols["C1"]["semantics"], [{"key": "transport", "value": "car"}])
        retag.campaign(self.client, "C1", wanted)
        self.assertEqual(retag.campaign(self.client, "C1", wanted), 0)

    def test_height_and_tag_on_chosen_photos(self):
        found = retag.pictures(self.client, "C1")
        self.assertEqual(retag.device(found), {"make": "GoPro", "model": "HERO11 Black", "width": 1920, "height": 1080})
        todo = retag.plan(found, dict(retag.height_wanted(1.234), weather=["sun"]), only=["a.jpg"])
        self.assertEqual(retag.apply(self.client, todo), 1)
        self.assertIn(("weather", "sun"), self.tags(0))
        self.assertNotIn(("weather", "rain"), self.tags(0))
        height = [v for k, v in self.tags(0) if k == "camera:height"]
        self.assertEqual(json.loads(height[0])["m"], 1.23)
        self.assertEqual(self.tags(1), set())

    def test_height_out_of_range(self):
        with self.assertRaises(ValueError):
            retag.height_wanted(40)

    def test_sequences_without_upload_set_are_listed(self):
        rows = service.list_rows(self.client, UploadHistory(tempfile.mktemp()))
        self.assertEqual([(r["id"], r["etat"]) for r in rows], [("C1", "sequence")])


if __name__ == "__main__":
    unittest.main()
