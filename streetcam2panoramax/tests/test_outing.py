import os
import tempfile
import unittest

from streetcam2panoramax_cli import outing, service


class OutingTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()

    def write(self, name, text="x"):
        with open(os.path.join(self.folder, name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_steps_and_next_action(self):
        self.assertEqual(outing.status(self.folder, [])["action"], "video")
        self.write("a.jpg")
        self.write("b.jpg")
        self.assertEqual(outing.status(self.folder, [])["action"], "send")
        self.write(service.SHARPNESS_CSV, "file;score;verdict\nb.jpg;3;flou\n")
        fuzzy = outing.status(self.folder, [])
        self.assertEqual((fuzzy["action"], fuzzy["steps"][1][2]), ("photos", False))
        os.remove(os.path.join(self.folder, "b.jpg"))
        lot = {"folder": self.folder, "status": "envoi en cours", "nb_files": 1}
        self.assertEqual(outing.status(self.folder, [lot])["button"], "Reprendre l'envoi")
        lot["status"] = "envoye"
        self.assertEqual(outing.status(self.folder, [lot])["action"], "uploads")
        lot["visibility"] = "anyone"
        self.assertTrue(all(step[2] for step in outing.status(self.folder, [lot])["steps"]))
        lot["status"] = "supprime"
        self.assertFalse(outing.status(self.folder, [lot])["steps"][2][2])


if __name__ == "__main__":
    unittest.main()
