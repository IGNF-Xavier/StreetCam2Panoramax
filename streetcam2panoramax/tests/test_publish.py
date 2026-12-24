import unittest

from streetcam2panoramax_cli import service
from streetcam2panoramax_cli.panoramax_api import PanoramaxClient

from test_manage import FakeServer


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.server = FakeServer()
        self.client = PanoramaxClient("https://pano.test", token="TOK", transport=self.server)
        self.lot = self.client.create_upload_set("lot", estimated_nb_files=3, visibility="owner-only")["id"]
        self.col = self.server.sets[self.lot]["associated_collections"][0]["id"]
        self.server.items[self.col] = [{"id": p, "properties": {"geovisio:visibility": "anyone", "annotations": []}}
                                       for p in ("A", "B", "C")]

    def flags(self):
        return [i["properties"]["geovisio:visibility"] for i in self.server.items[self.col]]

    def lot_visibility(self):
        return self.server.sets[self.lot]["visibility"]

    def test_selection_hides_the_others_first(self):
        state = service.publish(self.client, self.lot, ["B"])
        self.assertEqual(self.flags(), ["owner-only", "anyone", "owner-only"])
        self.assertEqual((self.lot_visibility(), state["public"], state["total"]), ("anyone", 1, 3))
        service.publish(self.client, self.lot, ["C"])  # lot deja public : on ajoute, sans rien masquer
        self.assertEqual(self.flags(), ["owner-only", "anyone", "anyone"])
        service.publish(self.client, self.lot, ["B"], public=False)
        self.assertEqual(self.flags(), ["owner-only", "owner-only", "anyone"])
        service.publish(self.client, self.lot)  # tout le lot
        self.assertEqual(self.flags(), ["anyone"] * 3)
        state = service.publish(self.client, self.lot, public=False)
        self.assertEqual((self.lot_visibility(), state["public"]), ("owner-only", 0))

    def test_nothing_is_published_when_hiding_fails(self):
        self.server.stuck = ("C",)
        with self.assertRaises(RuntimeError):
            service.publish(self.client, self.lot, ["A"])
        self.assertEqual(self.lot_visibility(), "owner-only")

    def test_unknown_picture(self):
        with self.assertRaises(ValueError):
            service.publish(self.client, self.lot, ["Z"])
        self.assertEqual(self.lot_visibility(), "owner-only")


if __name__ == "__main__":
    unittest.main()
