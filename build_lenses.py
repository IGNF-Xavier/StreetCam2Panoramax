"""Convertit des modeles Lensfun en cameras OpenSfM : streetcam2panoramax/.../lensfun_cameras.json.

Coefficients repris de data/db/actioncams.xml de Lensfun (https://github.com/lensfun/lensfun), base diffusee
sous licence CC BY-SA 3.0 : le fichier produit l'est aussi. La HERO11 en est absente, son etalonnage (photo 8:7)
donne des angles impossibles dans les coins.

Usage : python build_lenses.py
"""
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "streetcam2panoramax", "src"))
from streetcam2panoramax_cli import lens  # noqa: E402

SOURCE = ("Lensfun (https://lensfun.github.io), base sous licence CC BY-SA 3.0, convertie au modèle "
          "fisheye_opencv ; approximatif, surtout dans les coins")
# marque, modele, projection Lensfun, coefficient de recadrage, focale, modele de distorsion, termes (tous en 4:3)
CAMERAS = (
    ("GoPro", "HD2", "fisheye", 6.4, 2.5, "ptlens", (-0.07664, 0.21934, -0.10671)),
    ("GoPro", "HERO4 Silver", "equisolid", 7.66, 3.0, "ptlens", (0.03183, -0.11592, 0.0)),
    ("GoPro", "HERO4 Black", "stereographic", 5.0, 3.0, "poly3", (-0.03012,)),
    ("GoPro", "HERO5 Black", "stereographic", 5.0, 3.0, "poly3", (-0.03012,)),
    ("GoPro", "HERO10 Black", "rectilinear", 5.5, 2.7, "ptlens", (0.04608, -0.13007, -0.21816)),
    ("GitUp", "Git2", "equisolid", 5.57, 3.0, "poly3", (0.01419,)),
)


def angle_of(projection, radius):
    return {"fisheye": lambda u: u, "rectilinear": math.atan, "stereographic": lambda u: 2 * math.atan(u / 2),
            "equisolid": lambda u: 2 * math.asin(u / 2)}[projection](radius)


def distort(model, terms, u):
    """Rayon observe d'un rayon corrige u (convention Hugin : unite = demi petit cote)."""
    if model == "poly3":
        return u * (1 - terms[0] + terms[0] * u * u)
    a, b, c = terms
    return u * (((a * u + b) * u + c) * u + 1 - a - b - c)


def convert(make, name, projection, crop, focal, model, terms, width=4000, height=3000):
    half_side = math.hypot(36, 24) / crop / math.hypot(width / height, 1) / 2  # mm, sur le capteur
    corner = math.hypot(width, height) / 2
    samples = []
    for i in range(1, 201):
        observed = i / 200 * corner / (height / 2)
        low, high = 0.0, 0.0
        while distort(model, terms, high) < observed:
            assert distort(model, terms, high + 0.01) > distort(model, terms, high), (name, "non monotone")
            high += 0.01
        for _ in range(50):
            middle = (low + high) / 2
            low, high = (middle, high) if distort(model, terms, middle) < observed else (low, middle)
        samples.append((angle_of(projection, low * half_side / focal), i / 200 * corner))
    camera = lens.fisheye_camera(samples, width, height)
    camera.update(make=make, camera_model=name, source=SOURCE, name="%s %s, photo (Lensfun)" % (make, name))
    return camera


if __name__ == "__main__":
    cameras = {lens.camera_id(c): c for c in (convert(*entry) for entry in CAMERAS)}
    # 16:9 : ces GoPro recadrent le haut et le bas du 4:3, la focale rapportee a la largeur ne change pas
    for camera in [c for c in cameras.values() if c["make"] == "GoPro"]:
        wide = dict(camera, height=2250, manual=True, source=SOURCE + " ; recadrage 16:9 du modèle 4:3",
                    name="GoPro %s, 16:9 recadré (Lensfun)" % camera["camera_model"])
        cameras[lens.camera_id(wide)] = wide
    with open(lens.BUNDLED, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cameras, f, ensure_ascii=False, indent=1)
    print(len(cameras), "cameras ->", lens.BUNDLED)
