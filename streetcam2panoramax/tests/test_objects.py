import copy
import time
import unittest

from streetcam2panoramax_cli import catalog, objects, review


def sem(*pairs):
    return [{"key": k, "value": v} for k, v in pairs]


def server(uid, name, value="x", source="auto"):
    return {"annotation": uid, "file": name, "box": [0, 0, 10, 10], "source": source,
            "semantics": sem(("osm|essai", value)), "confidence": None}


class ClassifyTest(unittest.TestCase):
    def setUp(self):
        self.saved = copy.deepcopy(catalog.CATALOG)
        catalog._use(catalog.from_rows([["Mes panneaux", "Interdictions", "traffic_sign=FR:B*", "", "", ""],
                                        ["Mes panneaux", "Stop", "traffic_sign=FR:AB4", "", "", ""]]))

    def tearDown(self):
        catalog._use(self.saved)

    def test_listes_de_l_utilisateur(self):
        self.assertEqual(objects.classify(sem(("osm|traffic_sign", "FR:AB4"))), ("Mes panneaux", "Stop"))
        self.assertEqual(objects.classify(sem(("osm|traffic_sign", "FR:B14"))), ("Mes panneaux", "Interdictions"))

    def test_valeur_inconnue_reste_dans_la_famille(self):
        self.assertEqual(objects.classify(sem(("osm|traffic_sign", "FR:C12"))), ("Mes panneaux", "FR:C12"))

    def test_hors_listes_et_qualificatifs_ignores(self):
        tags = sem(("detection_model[osm|a=b]", "m"), ("osm|a", "b"))
        self.assertEqual(objects.classify(tags), (objects.OTHER, "a=b"))


class ListTest(unittest.TestCase):
    def setUp(self):
        self.items = objects.from_server([server("1", "a.jpg"), server("2", "b.jpg"),
                                          server("3", "c.jpg", source="saisie")], {"2"})

    def test_etats_et_comptes(self):
        self.assertEqual([o["state"] for o in self.items], [objects.TODO, objects.DONE, objects.MINE])
        self.assertEqual(objects.counts(self.items)[objects.OTHER]["essai=x"], [3, 1])
        self.assertEqual(len(objects.select(self.items, families=[])), 0)
        self.assertEqual(len(objects.select(self.items, state=objects.TODO)), 1)

    def test_objet_suivant(self):
        names = ["a.jpg", "b.jpg", "c.jpg"]
        self.assertEqual(objects.following(self.items, names, "b.jpg")["uid"], "2")
        self.assertEqual(objects.following(self.items, names, "c.jpg", "3")["uid"], "1")
        self.assertIsNone(objects.following([], names, "a.jpg"))

    def test_densite(self):
        self.assertEqual(objects.density(self.items, ["a.jpg", "b.jpg", "c.jpg"], 3), [1.0, 0.0, 0.0])

    def test_avancement_des_photos(self):
        status = objects.photo_status(["a.jpg", "b.jpg", "c.jpg", "d.jpg", "e.jpg"], self.items,
                                      tagged=["d.jpg"], checked=["e.jpg"], nothing=["a.jpg", "c.jpg"])
        self.assertEqual(status["a.jpg"], (objects.TO_CHECK, objects.NOTHING))
        self.assertEqual(status["b.jpg"], (objects.CHECKED, objects.NOT_ENTERED))
        self.assertEqual(status["c.jpg"], (objects.NO_DETECTION, objects.ENTERED))  # la saisie l'emporte sur « rien »
        self.assertEqual(status["d.jpg"], (objects.NO_DETECTION, objects.ENTERED))
        self.assertEqual(status["e.jpg"], (objects.CHECKED, objects.NOT_ENTERED))

    def test_corriger_remplace_le_type(self):
        current = [{"key": "osm|barrier", "value": "hedge"}, {"key": "osm|height", "value": "2"}]
        new = [{"key": "osm|natural", "value": "shrub"}]
        changes = review.correction(current, new, {"barrier", "natural"})
        self.assertEqual([(c["action"], c["key"]) for c in changes],
                         [("delete", "osm|barrier"), ("add", "osm|natural")])
        only_attribute = review.correction(current, [{"key": "osm|material", "value": "wood"}], {"barrier", "natural"})
        self.assertEqual([c["action"] for c in only_attribute], ["add"])

    def test_dix_mille_objets(self):
        names = ["%04d.jpg" % i for i in range(300)]
        start = time.time()
        items = objects.from_server([server(str(i), names[i % 300], str(i % 40)) for i in range(9000)], ())
        objects.counts(items)
        objects.density(items, names, 100)
        self.assertLess(time.time() - start, 5.0)


if __name__ == "__main__":
    unittest.main()
