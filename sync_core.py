"""Copie le coeur Python pur (streetcam2panoramax) dans le plugin QGIS : streetcam2panoramax/core.

Exclus : cli.py, __main__.py (interdit dans un plugin), frames.py (PyAV = binaire).
Usage : python sync_core.py
"""
import os
import shutil

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "streetcam2panoramax", "src", "streetcam2panoramax_cli")
DST = os.path.join(ROOT, "qgis_streetcam2panoramax", "streetcam2panoramax", "core")
EXCLUDE = {"cli.py", "__main__.py", "frames.py", "__pycache__"}

if os.path.isdir(DST):
    shutil.rmtree(DST)
os.makedirs(DST)
for name in sorted(os.listdir(SRC)):
    if name in EXCLUDE or not name.endswith((".py", ".json")):
        continue
    shutil.copy2(os.path.join(SRC, name), os.path.join(DST, name))
    print("copie", name)
shutil.copytree(os.path.join(SRC, "geometry"), os.path.join(DST, "geometry"), ignore=shutil.ignore_patterns("__pycache__"))
print("copie geometry/")
