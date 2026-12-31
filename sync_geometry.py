"""Copie, depuis Panoramax2Vector, les calculs communs et les cas de reference du contrat d'interface.

Les fichiers copies (`streetcam2panoramax_cli/geometry/` et `contrat/`) sont versionnes et ne se modifient
pas ici : ils se corrigent dans Panoramax2Vector, puis se recopient.
Usage : python sync_geometry.py <depot Panoramax2Vector>
"""
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
GEOMETRY = os.path.join(ROOT, "streetcam2panoramax", "src", "streetcam2panoramax_cli", "geometry")
MODULES = ("calibration_tags.py", "lens_math.py", "shift_math.py", "tilt.py", "height_calibration.py", "route.py", "ground_math.py")
INIT = '"""Calculs communs avec Panoramax2Vector, copies par sync_geometry.py : ne pas modifier ici."""\n'


def main(source: str) -> None:
    logic = os.path.join(source, "panoramax2vector", "logic")
    contract = os.path.join(source, "contrat")
    for path in [os.path.join(logic, name) for name in MODULES] + [contract]:
        if not os.path.exists(path):
            raise SystemExit("introuvable : %s" % path)
    os.makedirs(GEOMETRY, exist_ok=True)
    with open(os.path.join(GEOMETRY, "__init__.py"), "w", encoding="utf-8", newline="\n") as f:
        f.write(INIT)
    for name in MODULES:
        shutil.copyfile(os.path.join(logic, name), os.path.join(GEOMETRY, name))
        print("copie", name)
    target = os.path.join(ROOT, "contrat")
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(contract, target, ignore=shutil.ignore_patterns("__pycache__"))
    print("copie contrat/")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
