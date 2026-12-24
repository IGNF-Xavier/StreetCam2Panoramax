"""Construit streetcam2panoramax.zip (coeur synchronise, sans __pycache__)."""
import os
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
subprocess.check_call([sys.executable, os.path.join(ROOT, "sync_core.py")])
src = os.path.join(ROOT, "qgis_streetcam2panoramax", "streetcam2panoramax")
out = os.path.join(ROOT, "streetcam2panoramax.zip")
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for base, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in files:
            p = os.path.join(base, f)
            z.write(p, os.path.relpath(p, os.path.dirname(src)))
print("ecrit", out)
