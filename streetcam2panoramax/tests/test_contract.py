"""Les cas de reference de `contrat/`, communs avec Panoramax2Vector, passes avec le code de cet outil."""
import hashlib
import json
import math
import os
import tempfile
import unittest
from pathlib import Path

from streetcam2panoramax_cli import attitude, calibration, lens
from streetcam2panoramax_cli.geometry import (calibration_tags, ground_math, height_calibration, lens_math, route,
                                                shift_math)

CONTRACT = Path(__file__).resolve().parents[2] / "contrat"


def content(name):
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


def optional(read):
    """Les cles presentes seulement quand elles sont lues (contrat/README.md)."""
    video, precision, frame, motion = read.video, read.accuracy, read.frame, read.motion
    return {
        "passe": True if read.skipped else None,
        "visees_reperes": {m.id: list(m.pixel) for m in read.landmarks if m.pixel},
        "photos_reperes": {m.id: m.picture for m in read.landmarks if m.picture},
        "photos_passees": list(read.skipped_pictures),
        "video": video and {"largeur": video.width, "hauteur": video.height, "ips": video.fps, "champ": video.field,
                            "stabilisation": video.stabilisation, "lecture_ms": video.readout_ms},
        "precision": precision and {"h_m": precision.meters, "origine": precision.origin, "dop": precision.dop,
                                    "fixe": precision.fix, "residu_m": precision.residual},
        "image_video": frame and {"video": frame.video, "t": frame.seconds},
        "mouvement": motion and {"rotation_dps": motion.rotation_dps, "flou_px": motion.blur_px},
        "cap_etabli": read.heading_source,
    }


class ContractTest(unittest.TestCase):
    def test_the_manifest_matches_the_files(self):
        found = {p.relative_to(CONTRACT).as_posix(): hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                 for p in CONTRACT.rglob("*")
                 if p.is_file() and p.name != "MANIFESTE.json" and "__pycache__" not in p.parts}
        self.assertEqual(found, content("MANIFESTE.json")["sha256"], "relancer sync_geometry.py")

    def test_tags(self):
        for name in ("attitude", "hauteur", "recalage", "video", "precision", "image_video", "mouvement", "cap",
                     "identifiants"):
            for case in content("tags/%s.json" % name)["cas"]:
                with self.subTest("%s : %s" % (name, case["nom"])):
                    read = calibration_tags.read(case["properties"])
                    tilt, height, shift = read.attitude, read.height, read.shift
                    found = {
                        "attitude": tilt and {"tangage": tilt.pitch, "roulis": tilt.roll, "origine": tilt.origin,
                                              "source": tilt.source, "incertitude": tilt.uncertainty},
                        "hauteur": height and {"m": height.meters, "verifiee": height.checked},
                        "recalage": shift and [shift.east, shift.north],
                        "reperes": [mark.id for mark in read.landmarks],
                        "ignores": [[p.key, p.reason] for p in read.problems],
                    }
                    found.update({k: v for k, v in optional(read).items() if k in case["attendu"] or v})
                    self.assertEqual(found, case["attendu"])

    def test_annotations_and_attachment(self):
        reference = content("annotations/cas.json")
        for case in reference["lecture"]:
            with self.subTest(case["nom"]):
                found = calibration_tags.annotation_role(case["annotation"])
                self.assertEqual(found and {"role": found[0], "repere": found[1]}, case["attendu"])
        for case in reference["carres"]:
            with self.subTest(case["nom"]):
                self.assertEqual(calibration_tags.landmark_square(tuple(case["pixel"]), case["largeur"],
                                                                  case["hauteur"]), case["attendu"])
        reference = content("recalage/rattachement.json")
        pictures = [tuple(p) for p in reference["photos"]]
        for case in reference["cas"]:
            with self.subTest(case["nom"]):
                index, found = calibration_tags.pointed_picture(case["picture"], case["heure_s"], pictures)
                self.assertEqual({"rang": index, "trouvee": found}, case["attendu"])

    def test_accuracy_after_a_fix(self):
        reference = content("recalage/precision.json")
        for case in reference["cas"]:
            with self.subTest(case["nom"]):
                marks = [shift_math.Landmark(m["lon"], m["lat"], m["e"], m["n"], "", m["t"]) for m in case["reperes"]]
                expected = case["attendu"]
                self.same(shift_math.fixed_accuracy(marks), expected and (expected["h_m"], expected["residu_m"]),
                          reference["tolerance_m"])

    def test_point_on_the_ground(self):
        reference = content("sol/cas.json")
        self.assertEqual((reference["pas_m"], reference["portee_m"]),
                         (ground_math.PROFILE_STEP_M, ground_math.MAX_GROUND_DISTANCE_M))
        for case in reference["distances"]:
            with self.subTest(case["nom"]):
                shape, ground = case["terrain"], []
                if shape is not None:
                    for d in ground_math.profile_distances():
                        step = shape.get("marche")
                        ground.append(50.0 + shape["pente"] * d + (step[1] if step and d >= step[0] else 0.0))
                if "erreur" in case:
                    with self.assertRaises(ground_math.GroundError) as raised:
                        ground_math.ground_distance(case["hauteur_m"], case["site"], ground)
                    self.assertEqual(raised.exception.reason, case["erreur"])
                else:
                    self.assertAlmostEqual(ground_math.ground_distance(case["hauteur_m"], case["site"], ground),
                                           case["distance_m"], delta=reference["tolerance_distance_m"])
        for case in reference["croisements"]:
            with self.subTest(case["nom"]):
                aims = (tuple(case["premiere"]), case["azimuts"][0], tuple(case["seconde"]), case["azimuts"][1])
                if "erreur" in case:
                    with self.assertRaises(ground_math.GroundError) as raised:
                        ground_math.cross(*aims)
                    self.assertEqual(raised.exception.reason, case["erreur"])
                else:
                    found = ground_math.cross(*aims)
                    east, north = shift_math.offset(found, tuple(case["attendu"]))
                    self.assertLess(math.hypot(east, north), reference["tolerance_position_m"])

    def test_accepted_milestones(self):
        for case in content("route/cas.json")["jalons_passes"]:
            with self.subTest(case["nom"]):
                marks = [shift_math.Landmark(case["photos"][m["photo"]][0], case["photos"][m["photo"]][1], m["e"],
                                             m["n"], "p%d" % m["photo"], case["photos"][m["photo"]][2], id="r%d" % n)
                         for n, m in enumerate(case["reperes"])]
                steps = route.walk([route.Shot("p%d" % i, lon, lat, time=t, skipped=i in case["passes"])
                                    for i, (lon, lat, t) in enumerate(case["photos"])])
                found = route.milestones(steps, route.coverage(steps, marks), marks)
                self.assertEqual([m.number for m in found if m.passed], case["passes_attendus"])

    def test_optics_verdicts(self):
        for case in content("optique/verdicts.json")["cas"]:
            with self.subTest(case["fichier"]):
                try:  # la lecture des fichiers de l'outil, pas celle du module commun
                    lens.load_cameras(str(CONTRACT / "optique" / case["fichier"]))
                    verdict = "accepte"
                except ValueError:
                    verdict = "refuse"
                self.assertEqual(verdict, case["verdict"])

    def test_directions(self):
        reference = content("optique/directions.json")
        for case in reference["cas"]:
            path = CONTRACT / "optique" / case["fichier"]
            if case["fichier"].endswith("warp.json"):
                model = lens_math.parse_warp(content("optique/" + case["fichier"]))
            else:
                model = lens_math.load_lenses(path)[0]
            width, height = case["photo"]["largeur"], case["photo"]["hauteur"]
            for point in case["points"]:
                with self.subTest("%s %s,%s" % (case["fichier"], point["u"], point["v"])):
                    x, y, z = model.ray(point["u"] - width / 2, height / 2 - point["v"], width, height)
                    limit = reference["tolerance_deg"]
                    self.assertAlmostEqual(math.degrees(math.atan2(x, z)), point["azimut"], delta=limit)
                    self.assertAlmostEqual(math.degrees(math.atan2(y, math.hypot(x, z))), point["site"], delta=limit)

    def test_camera_heights(self):
        reference = content("hauteur/cas.json")
        for case in reference["cas"]:
            with self.subTest(case["nom"]):
                if "erreur" in case:
                    with self.assertRaises(height_calibration.CalibrationError) as refused:
                        height_calibration.camera_height(*case["visees"], case["largeur_m"])
                    self.assertEqual(refused.exception.reason, case["erreur"])
                    continue
                if case["type"] == "objet":
                    found = height_calibration.camera_height_from_object(
                        case["pied"], case["sommet"], case["hauteur_objet_m"], case["sol_m"])
                else:
                    found = height_calibration.camera_height(*case["visees"], case["largeur_m"])
                self.assertAlmostEqual(found, case["attendu_m"], delta=reference["tolerance_m"])

    def same(self, found, expected, tolerance):
        if expected is None:
            self.assertIsNone(found)
            return
        self.assertIsNotNone(found)
        for value, wanted in zip(found, expected):
            self.assertAlmostEqual(value, wanted, delta=tolerance)

    def test_position_fix(self):
        reference = content("recalage/cas.json")
        limit = reference["tolerance_m"]
        marks = lambda found: [shift_math.Landmark(m["lon"], m["lat"], m["e"], m["n"], "", m["t"]) for m in found]
        for case in reference["decalages"]:
            with self.subTest(case["nom"]):
                self.same(shift_math.shift_at(marks(case["reperes"]), tuple(case["position"]), case["t"]),
                          case["attendu"], limit)
        for case in reference["mesures"]:
            with self.subTest(case["nom"]):
                mark = shift_math.measure(tuple(case["calcule"]), tuple(case["calcule"]), tuple(case["vrai"]))
                self.same((mark.east, mark.north), case["attendu"], limit)
        for case in reference["priorites"]:
            with self.subTest(case["nom"]):
                self.same(shift_math.shift_for(tuple(case["position"]), case["t"], marks(case["reperes"]),
                                               case["tag"], case["rtk"]), case["attendu"], limit)

    def test_route(self):
        reference = content("route/cas.json")
        limit = reference["tolerance_m"]
        self.assertEqual(
            (route.MILESTONE_M, route.FRAME_M, route.CUT_M, route.CUT_S),
            tuple(
                reference[key]
                for key in ("jalons_m", "encadrement_m", "coupure_m", "coupure_s")
            ),
        )

        def walked(case: dict) -> list:
            rtk, tags = case.get("rtk", []), case.get("tags", {})
            return route.walk(
                [
                    route.Shot(
                        f"p{index}",
                        lon,
                        lat,
                        time=time,
                        rtk=index in rtk,
                        tagged=str(index) in tags,
                        tag_marks=tags.get(str(index), 0),
                    )
                    for index, (lon, lat, time) in enumerate(case["photos"])
                ]
            )

        def marks(case: dict) -> list:
            return [
                shift_math.Landmark(
                    case["photos"][mark["photo"]][0],
                    case["photos"][mark["photo"]][1],
                    mark["e"],
                    mark["n"],
                    f"p{mark['photo']}",
                    case["photos"][mark["photo"]][2],
                    id=f"r{number}",
                )
                for number, mark in enumerate(case["reperes"])
            ]

        for case in reference["parcours"]:
            with self.subTest(case["nom"]):
                steps = walked(case)
                self.assertEqual(
                    [len(part) for part in route.sections(steps)], case["portions"]
                )
                states = route.coverage(steps, [])
                found = route.milestones(steps, states, [])
                self.assertEqual(
                    [(m.step.section, m.after_turn) for m in found],
                    [(m["portion"], m["apres_virage"]) for m in case["jalons"]],
                )
                for stone, wanted in zip(found, case["jalons"]):
                    self.assertAlmostEqual(
                        stone.along, wanted["distance_m"], delta=limit
                    )
        for case in reference["couverture"]:
            with self.subTest(case["nom"]):
                states = route.coverage(walked(case), marks(case))
                self.assertEqual(
                    {index: states[int(index)] for index in case["etats"]},
                    case["etats"],
                )
        for case in reference["reperes_douteux"]:
            with self.subTest(case["nom"]):
                self.assertEqual(
                    [i for i, (_, bad) in enumerate(route.review(marks(case))) if bad],
                    case["a_verifier"],
                )


class WhatIsWrittenIsReadTest(unittest.TestCase):
    """Les tags de cet outil, relus comme Panoramax2Vector les lira."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name

    def photo(self, name, data=b"jpeg"):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_height_and_tilt(self):
        photo = self.photo("a.jpg")
        calibration.set_height([photo], 1.23)
        attitude.remember(self.folder, {"a.jpg": {"pitch": 4.1, "roll": -0.8, "octets": 4}}, ["a.jpg"])
        read = calibration_tags.read({"semantics": attitude.tags([photo])["a.jpg"] + calibration.tags([photo])["a.jpg"]})
        self.assertEqual(read.problems, ())
        self.assertEqual((read.height.meters, read.height.checked), (1.23, True))
        self.assertEqual((read.attitude.pitch, read.attitude.roll, read.attitude.source, read.attitude.uncertainty),
                         (4.1, -0.8, "gopro", 2.0))

    def test_fields_of_a_photo_are_read_as_in_the_cases(self):
        for case in content("tags/attitude.json")["cas"]:
            fields, expected = case["properties"].get("exif"), case["attendu"]["attitude"]
            if not fields or "semantics" in case["properties"] or "pers:pitch" in case["properties"]:
                continue
            names = {k: v for k, v in fields.items() if k.startswith("Xmp.")}
            xmp = "<x:xmpmeta %s></x:xmpmeta>" % " ".join('%s="%s"' % (k[4:].replace(".", ":"), v) for k, v in names.items())
            found = attitude.of_photo(self.photo("b.jpg", xmp.encode()))
            both = any(k in names for k in calibration_tags.EXIF_PITCH) and any(
                k in names for k in calibration_tags.EXIF_ROLL)
            with self.subTest(case["nom"]):
                if found is None:  # il faut les deux angles pour ecrire le tag
                    self.assertTrue(expected is None or not both or 0.0 in (expected["tangage"], expected["roulis"]))
                else:
                    self.assertAlmostEqual(found[0], expected["tangage"], places=2)
                    self.assertAlmostEqual(found[1], expected["roulis"], places=2)


if __name__ == "__main__":
    unittest.main()
