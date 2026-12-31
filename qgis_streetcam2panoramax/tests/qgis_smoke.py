"""Test de fumee dans un vrai QGIS (sans interface graphique) : transport, jeton, taches, fenetre.

Lancer avec le Python de QGIS :
    "C:\\Program Files\\QGIS 3.44.8\\bin\\python-qgis-ltr.bat" qgis_smoke.py
Un faux serveur Panoramax local (celui des tests du coeur) repond ; aucun appel reseau externe.
"""
import json
import os
import time
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(os.path.dirname(ROOT), "streetcam2panoramax", "tests"))
sys.path.insert(0, os.path.join(os.path.dirname(ROOT), "streetcam2panoramax", "src"))

tmp = tempfile.mkdtemp(prefix="pano_smoke_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(tmp, "profile")
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from qgis.core import QgsApplication, QgsProject  # noqa: E402
from qgis.PyQt.QtCore import QEventLoop, QTimer  # noqa: E402

app = QgsApplication([], False)
app.initQgis()
am = QgsApplication.authManager()
assert am.setMasterPassword("test-only", True) or True

sys.path.append(os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402
from qgis.core import QgsProcessingFeedback  # noqa: E402

from streetcam2panoramax.provider import PanoramaxProvider  # noqa: E402
from streetcam2panoramax import external  # noqa: E402

_exe = external.command("python")
assert not _exe or not external.qgis_root() or not os.path.normcase(_exe[0]).startswith(external.qgis_root()), _exe
print("python de l'outil :", _exe[:1])

Processing.initialize()
provider = PanoramaxProvider()
QgsApplication.processingRegistry().addProvider(provider)
provider.refreshAlgorithms()  # comme l'extension
from test_manage import FakeServer  # noqa: E402

fake = FakeServer()


DELAY = [0]
bodies = []


class H(BaseHTTPRequestHandler):
    def _go(self):
        __import__("time").sleep(DELAY[0])
        if self.path.startswith("/pic/"):
            return self._picture()
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else None
        if body and self.command == "POST":
            bodies.append(body)
        from streetcam2panoramax_cli.panoramax_api import Response  # noqa: F401

        r = fake.request(self.command, "http://127.0.0.1:%d%s" % (self.server.server_port, self.path),
                         {k: v for k, v in self.headers.items()}, body, 5)
        self.send_response(r.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(r.body)))
        self.end_headers()
        self.wfile.write(r.body)

    def _picture(self):
        with open(os.path.join(tmp, "serveur.jpg"), "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PATCH = do_DELETE = _go

    def log_message(self, *a):
        pass


srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d" % srv.server_port

from streetcam2panoramax.core import service  # noqa: E402
from streetcam2panoramax.core.history import UploadHistory  # noqa: E402
from streetcam2panoramax.core.panoramax_api import ApiError, PanoramaxClient  # noqa: E402
from streetcam2panoramax.qgis_io import QgisTokenStore, QgisTransport  # noqa: E402
from streetcam2panoramax.tasks import FuncTask, start  # noqa: E402

results = []


def wait(cond, seconds):
    import time

    t0 = time.time()
    while not cond() and time.time() - t0 < seconds:
        QgsApplication.processEvents()
        time.sleep(0.02)


def check(name, cond, extra=""):
    results.append(cond)
    print(("OK   " if cond else "FAIL ") + name + (" " + str(extra) if extra and not cond else ""))


# 1) jeton dans le QgsAuthManager
store = QgisTokenStore()
store.save(BASE, "TOK", user="test")
check("jeton relu depuis QgsAuthManager", store.load(BASE) == "TOK", store.load(BASE))
store.save(BASE, "TOK2")
check("jeton mis a jour", store.load(BASE) == "TOK2")
store.save(BASE, "TOK")

# 2) transport : verbes GET/POST/PATCH/DELETE + erreurs HTTP
client = PanoramaxClient(BASE, token=store.load(BASE), transport=QgisTransport())
us = client.create_upload_set("smoke", estimated_nb_files=1, visibility="owner-only")
check("POST via QgsNetworkAccessManager", us["id"] == "US1", us)
client.patch_upload_set(us["id"], visibility="logged-only")
check("PATCH", client.get_upload_set(us["id"])["visibility"] == "logged-only")
try:
    PanoramaxClient(BASE, token="mauvais", transport=QgisTransport()).me()
    check("401 leve ApiError", False)
except ApiError as e:
    check("401 leve ApiError", e.status == 401)
client.delete_upload_set(us["id"])
try:
    client.get_upload_set(us["id"])
    check("DELETE puis 404", False)
except ApiError as e:
    check("DELETE puis 404", e.status == 404)

# 3) envoi complet dans une QgsTask
folder = os.path.join(tmp, "lot")
os.makedirs(folder)
for n in ("a.jpg", "b.jpg", "c.jpg"):
    with open(os.path.join(folder, n), "wb") as f:
        f.write(b"\xff\xd8x")
hist = UploadHistory(os.path.join(tmp, "uploads.json"))
out = {}
loop = QEventLoop()


def work(task):
    return service.upload_folder(client, folder, service.jpeg_files(folder), "lot", history=hist, log=task.log,
                                 progress=task.report)


def done(result, error):
    out["r"], out["e"] = result, error
    loop.quit()


logs = []
t = FuncTask("smoke", work, done, on_message=logs.append)
start(t)
QTimer.singleShot(20000, loop.quit)
loop.exec() if hasattr(loop, "exec") else loop.exec_()
check("envoi dans une QgsTask", out.get("e") is None and out.get("r") == "US2", out)
check("fichiers recus par le serveur", fake.files.get("US2") == ["a.jpg", "b.jpg", "c.jpg"], fake.files)
rows = service.list_rows(client, hist)
check("liste des envois", [r["id"] for r in rows] == ["US2"] and rows[0]["etat"] == "pret", rows)

# 4) fenetre complete, creee et detruite sans erreur
from streetcam2panoramax.dialog import PanoramaxDialog  # noqa: E402

dlg = PanoramaxDialog(None)
dlg.instance.setCurrentText(BASE)
check("fenetre : connecte", "Connecté" in dlg.who.text(), dlg.who.text())
dlg.refresh_uploads()
wait(lambda: dlg.table.rowCount() == 1, 20)
check("fenetre : tableau rempli", dlg.table.rowCount() == 1 and dlg.table.item(0, 6).text() == "US2", dlg.table.rowCount())

# 5) couches
from streetcam2panoramax import layers  # noqa: E402

gj = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"file": "a.jpg", "heading": 90.0},
      "geometry": {"type": "Point", "coordinates": [2.0, 48.0, 0]}}]}
with open(os.path.join(folder, "images.geojson"), "w") as f:
    json.dump(gj, f)
check("couches chargees", layers.load_folder(folder) == ["images"] and len(QgsProject.instance().mapLayers()) == 1)

# 6) nettete QImage ~ Pillow (memes seuils)
from streetcam2panoramax import qt_sharpness  # noqa: E402
from streetcam2panoramax.core.sharpness import sharpness_of_file  # noqa: E402

NIGHT = os.environ.get("PANO_TEST_IMAGES", "")  # dossier de JPEG reels (facultatif)
if os.path.isdir(NIGHT):
    names = sorted(n for n in os.listdir(NIGHT) if n.endswith(".jpg"))[::40][:10]
    pairs = [(sharpness_of_file(NIGHT + "/" + n), qt_sharpness.qt_sharpness_of_file(NIGHT + "/" + n)) for n in names]
    worst = max(abs(a - b) / a for a, b in pairs)
    print("   ecart relatif max Pillow/QImage : %.1f %%" % (100 * worst))
    check("nettete QImage proche de Pillow (<15 %)", worst < 0.15, pairs)

# 7) positionnement d'images par GPX (Pillow de QGIS)
from datetime import datetime, timedelta, timezone  # noqa: E402

from PIL import Image  # noqa: E402

from streetcam2panoramax.core.geotag import geotag_folder, load_track  # noqa: E402

src = os.path.join(tmp, "photos")
os.makedirs(src)
start = datetime(2026, 12, 3, 8, 0, 0, tzinfo=timezone.utc)
gpx = os.path.join(tmp, "t.gpx")
with open(gpx, "w") as f:
    f.write('<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>' + "".join(
        '<trkpt lat="48.0" lon="%.6f"><time>%s</time></trkpt>' % (2 + i * 0.00005, (start + timedelta(seconds=i)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        for i in range(60)) + "</trkseg></trk></gpx>")
for i, s in enumerate((10, 20)):
    im = Image.new("RGB", (32, 32), (200, 100, 50))
    ex = Image.Exif()
    ex.get_ifd(0x8769)[0x9003] = (datetime(2026, 12, 3, 9, 0, 0) + timedelta(seconds=s)).strftime("%Y:%m:%d %H:%M:%S")
    im.save(os.path.join(src, "p%d.jpg" % i), exif=ex.tobytes())
res = geotag_folder(src, src + "_geotagues", load_track(gpx), tz_hours=1.0)
check("positionnement par GPX dans QGIS", len(res.tagged) == 2 and not res.outside_track, res)

# 8) fournisseur Processing : les algorithmes tournent comme dans la boite a outils / le modeleur / qgis_process
ids = sorted(a.id() for a in provider.algorithms())
MODELS = ["streetcam2panoramax:%s_vers_panoramax" % m for m in ("dossier", "photos_gpx", "video")]
ROUTE_MODEL = "streetcam2panoramax:itineraire_de_collecte"
check("29 algorithmes et 4 modeles enregistres", len(ids) == 33 and all(m in ids for m in MODELS + [ROUTE_MODEL]), ids)


def run(alg, params, feedback=None):
    return processing.run("streetcam2panoramax:" + alg, params, feedback=feedback)


api = {"INSTANCE": BASE, "TOKEN": "TOK"}

# itineraire de collecte : rues et couverture simulees
import json as _json
from streetcam2panoramax import algorithms as algs, layers as lay_mod
from streetcam2panoramax.core.panoramax_api import Response


class Streets:
    def request(self, method, url, headers, body, timeout):
        if url.endswith(".mvt"):
            return Response(204)
        if "geocodage" in url:
            return Response(200, {}, _json.dumps({"features": [{"geometry": {"coordinates": [2.004, 48.85]},
                            "properties": {"label": "Rue test", "score": 0.9}}]}).encode())
        nodes = [{"type": "node", "id": i, "lon": 2.0 + 0.002 * i, "lat": 48.85} for i in range(3)]
        way = {"type": "way", "id": 9, "nodes": [0, 1, 2], "tags": {"highway": "residential", "name": "Rue test"}}
        return Response(200, {}, _json.dumps({"elements": nodes + [way]}).encode())


real_transport, algs.QgisTransport = algs.QgisTransport, Streets
gpx_out = os.path.join(tmp, "collecte.gpx")
r = run("plan_route", {"START": "2.0,48.85 [EPSG:4326]", "END": "2.004,48.85 [EPSG:4326]", "DETOUR": 30, "YEARS": 2,
                       "INSTANCES": "ign", "ENGINE": 0, "BASEMAP": 0, "OUTPUT": "TEMPORARY_OUTPUT", "GPX": gpx_out})
t = run("plan_route", {"START_TEXT": "Depart @2.000000,48.850000", "END_TEXT": "rue test", "DETOUR": 30, "YEARS": 2,
                       "INSTANCES": "ign", "ENGINE": 0, "BASEMAP": 0, "OUTPUT": "TEMPORARY_OUTPUT"})
check("itineraire : depart et arrivee saisis en texte", 280 < t["LENGTH"] < 310, t)
model = QgsApplication.processingRegistry().algorithmById(ROUTE_MODEL)
outputs = [d.name() for d in model.destinationParameterDefinitions()]
check("modele itineraire : champs de sortie", len(outputs) == 2 and "trace_gpx" in outputs, outputs)
model_gpx = os.path.join(tmp, "modele.gpx")
params = {"depart": "Depart @2.000000,48.850000", "arrivee": "rue test", "detour": 30, "annees": 2, "instances": "ign"}
params.update({name: model_gpx if "gpx" in name.lower() else "TEMPORARY_OUTPUT" for name in outputs})
before = set(QgsProject.instance().mapLayers())
processing.runAndLoadResults(ROUTE_MODEL, params)
new = [QgsProject.instance().mapLayer(k) for k in set(QgsProject.instance().mapLayers()) - before]
line = [l for l in new if l.customProperty(algs.ROUTE_PROPERTY)]
check("modele itineraire : couche stylee, recalculable, et GPX",
      len(line) == 1 and line[0].renderer().type() == "categorizedSymbol" and os.path.getsize(model_gpx) > 100,
      [(l.name(), l.renderer().type() if hasattr(l, "renderer") and l.renderer() else None) for l in new])
params = dict(params, **{name: "TEMPORARY_OUTPUT" for name in outputs if "gpx" not in name.lower()})
params = {k: v for k, v in params.items() if "gpx" not in k.lower()}
res = processing.run(ROUTE_MODEL, params)
check("modele itineraire sans GPX", any(hasattr(v, "featureCount") or v for v in res.values()), res)
QgsProject.instance().removeMapLayers([k for k in set(QgsProject.instance().mapLayers()) - before
                                      if QgsProject.instance().mapLayer(k).customProperty(algs.ROUTE_PROPERTY)])  # la suite repart de l'itineraire precedent
algs.QgisTransport = real_transport
traces = [l for l in QgsProject.instance().mapLayers().values() if l.customProperty(lay_mod.TRACES_PROPERTY)]
check("traces Panoramax affichees avec l'itineraire", len(traces) == 1 and len(traces[0].renderer().styles()) == 2, traces)
check("itineraire de collecte : couche, longueur, GPX",
      r["OUTPUT"].featureCount() == 1 and 280 < r["LENGTH"] < 310 and r["NEW"] == r["LENGTH"]
      and os.path.getsize(gpx_out) > 100, r)
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtWidgets import QMainWindow
from streetcam2panoramax import route_editor


class Iface:
    def __init__(self):
        self.window, self.canvas = QMainWindow(), QgsMapCanvas()

    def mainWindow(self):
        return self.window

    def mapCanvas(self):
        return self.canvas


kept = QgsProject.instance().addMapLayer(t["OUTPUT"])
editor = route_editor.RouteTab(Iface())
editor.add_step(2.002, 48.85)
algs.QgisTransport = Streets
editor.calculate()
end = time.time() + 40
while editor.running and time.time() < end:
    QgsApplication.processEvents()
    time.sleep(0.05)
algs.QgisTransport = real_transport
again = route_editor.route_layer()
check("etape ajoutee puis recalcul : l'itineraire est remplace",
      editor.running is None and again is not None and editor.steps == [(2.002, 48.85)]
      and len([l for l in QgsProject.instance().mapLayers().values() if l.customProperty(route_editor.ROUTE_PROPERTY)]) == 1,
      editor.info.text())
editor.clicked(__import__("qgis").core.QgsPointXY(1.0, 1.0))
editor.save_gpx(os.path.join(tmp, "panneau.gpx"))
check("onglet Itineraire : GPX enregistre", os.path.getsize(os.path.join(tmp, "panneau.gpx")) > 100)

param = QgsApplication.processingRegistry().algorithmById("streetcam2panoramax:plan_route").parameterDefinition("DETOUR")
check("nombres sans decimales inutiles", param.metadata().get("widget_wrapper", {}).get("decimals") == 0, param.metadata())
check("cartes cyclables : CyclOSM sans cle, OpenCycleMap avec cle",
      "cyclosm" in lay_mod.basemap_uri("cyclosm") and set(lay_mod.CYCLE_MAPS) <= set(lay_mod.BASEMAPS))
folder2 = os.path.join(tmp, "lot2")
os.makedirs(folder2)
for n in ("x.jpg", "y.jpg"):
    with open(os.path.join(folder2, n), "wb") as f:
        f.write(b"\xff\xd8x")
r = run("upload", dict(api, FOLDER=folder2, TITLE="via processing", VISIBILITY=1))
check("processing : envoi", r["UPLOAD_SET"] in fake.sets and fake.sets[r["UPLOAD_SET"]]["visibility"] == "owner-only", r)
us2 = r["UPLOAD_SET"]
r = run("list_uploads", dict(api, OUTPUT="TEMPORARY_OUTPUT"))
lay = r["OUTPUT"]
n_rows = lay.featureCount() if hasattr(lay, "featureCount") else QgsProject.instance().mapLayer(lay).featureCount()
check("processing : liste des envois (table)", n_rows >= 2, n_rows)
run("set_visibility", dict(api, UPLOAD_SET=us2, VISIBILITY=1))  # logged-only
check("processing : visibilite", fake.sets[us2]["visibility"] == "logged-only")
try:
    run("set_visibility", dict(api, UPLOAD_SET=us2, VISIBILITY=2))  # anyone sans confirmation
    check("processing : public refuse sans confirmation", False)
except Exception:
    check("processing : public refuse sans confirmation", fake.sets[us2]["visibility"] == "logged-only")
try:
    run("delete_upload", dict(api, UPLOAD_SET=us2))
    check("processing : suppression refusee sans confirmation", False)
except Exception:
    check("processing : suppression refusee sans confirmation", us2 in fake.sets)
run("delete_upload", dict(api, UPLOAD_SET=us2, CONFIRM=True))
check("processing : suppression confirmee", us2 not in fake.sets)
r = run("filter_blur", {"FOLDER": src, "MIN_SCORE": 0, "RATIO": 0.5, "DRY_RUN": True})
check("processing : nettete (simulation)", r["TOTAL"] == 2 and r["REJECTED"] == 0, r)
r = run("geotag", {"FOLDER": src, "GPX": gpx, "TZ": 1.0, "CLOCK_OFFSET": 0.0, "OVERWRITE": False,
                   "OUTPUT_FOLDER": os.path.join(tmp, "geo_out"), "IMAGES": "TEMPORARY_OUTPUT"})
check("processing : positionnement GPX", r["TAGGED"] == 2 and "IMAGES" in r, r)

# 8 bis) modeles livres : executes comme dans la boite a outils, deux fois de suite (traitement par lots)
from streetcam2panoramax import algorithms as algs  # noqa: E402

real_load = algs.QgisTokenStore.load
algs.QgisTokenStore.load = lambda self, url: "TOK"
reg = QgsApplication.processingRegistry()
for mid in MODELS:
    ok, msg = reg.algorithmById(mid).canExecute()
    check("modele executable : %s" % mid.split(":")[1], ok, msg)


def noise_folder(name, seed):
    folder = os.path.join(tmp, name)
    os.makedirs(folder)
    for i, s in enumerate((10, 20)):
        im = Image.frombytes("RGB", (256, 256), os.urandom(256 * 256 * 3))
        ex = Image.Exif()
        ex.get_ifd(0x8769)[0x9003] = (datetime(2026, 12, 3, 9, 0, 0) + timedelta(seconds=s)).strftime("%Y:%m:%d %H:%M:%S")
        ex.get_ifd(0x8825).update({1: "N", 2: (48.0, 0.0, float(seed + i)), 3: "E", 4: (2.0, 0.0, float(i))})
        im.save(os.path.join(folder, "n%d_%d.jpg" % (seed, i)), exif=ex.tobytes())
    return folder


def run_model(name, params):
    base = {"instance": BASE, "visibilite": 1, "deplacement": 0, "titre": name,
            "sequence": "TEMPORARY_OUTPUT"}  # nom tire du libelle de la sortie
    before = set(fake.sets)
    res = processing.run("streetcam2panoramax:" + name, dict(base, **params))
    new = set(fake.sets) - before
    key = next((k for k in res if k.lower().endswith("sequence")), None)
    return res, new, key


for seed in (1, 5):
    res, new, key = run_model("dossier_vers_panoramax", {"dossier": noise_folder("m%d" % seed, seed)})
    check("modele dossier (lot %d) : envoi, attente, sequence" % seed,
          len(new) == 1 and fake.sets[new.pop()]["visibility"] == "owner-only" and key is not None, res)
res, new, key = run_model("photos_gpx_vers_panoramax", {
    "dossier": noise_folder("m9", 9), "gpx": gpx, "fuseau": 1.0,
    "dossier_des_copies": os.path.join(tmp, "m9_out")})
check("modele photos + GPX", len(new) == 1 and key is not None, res)
if os.path.exists(os.environ.get("PANO_TEST_VIDEO", "")):
    res, new, key = run_model("video_vers_panoramax", {
        "video": os.environ["PANO_TEST_VIDEO"], "gpx": os.environ.get("PANO_TEST_GPX", ""), "pas": 100.0,
        "dossier_des_images": os.path.join(tmp, "m_video")})
    check("modele video : extraction, envoi, sequence", len(new) == 1 and key is not None, res)
r = run("load_folder", {"FOLDER": noise_folder("m12", 12), "IMAGES": "TEMPORARY_OUTPUT"})
check("processing : chargement d'un dossier", r["COUNT"] == 2 and "IMAGES" in r, r)
r = run("upload", dict(api, FOLDER=r["OUTPUT_FOLDER"], TITLE="attente", VISIBILITY=1))
r = run("wait_upload", dict(api, UPLOAD_SET=r["UPLOAD_SET"], TIMEOUT=30))
check("processing : attente du serveur", r["STATE"] == "pret", r)
algs.QgisTokenStore.load = real_load

# 8 ter) video sans GPS : l'assistant propose de choisir une trace puis relance
from test_sources import mp4  # noqa: E402
from qgis.PyQt.QtWidgets import QFileDialog  # noqa: E402
from streetcam2panoramax.dialog import PanoramaxDialog as _Dialog  # noqa: E402

novid = os.path.join(tmp, "sans_gps.mp4")
with open(novid, "wb") as f:
    f.write(mp4(start=datetime(2026, 12, 3, 8, 0, 0, tzinfo=timezone.utc)))
try:
    run("inspect_video", {"VIDEO": novid, "OFFSET_MS": 0, "TRACK": "TEMPORARY_OUTPUT"})
    check("video sans GPS : trace demandee", False)
except Exception as e:
    check("video sans GPS : trace demandee", "--gpx" in str(e), e)
asker, retried = _Dialog(None), []
saved = QFileDialog.getOpenFileName
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (gpx, ""))
asker.ask_track("x.mp4 : aucune position GPS.\nFournissez la trace : --gpx <fichier>.", lambda: retried.append(1))
check("assistant : trace demandee dans l'onglet, sans fenetre", not asker.ask_box.isHidden() and not retried)
asker.ask_button.click()
check("assistant : choix d'une trace puis relance", retried == [1] and asker.gpx.filePath() == gpx
      and asker.ask_box.isHidden())
asker.ask_track("x.mp4 : pas d'heure, ajoutez --start.", lambda: retried.append(2))
asker.ask_start.setText("2026-12-03T08:00:00Z")
asker.ask_button.click()
check("assistant : heure de debut demandee puis relance", retried == [1, 2] and asker.start_utc.startswith("2026-12-03"))
asker.warn("Aucune trace.\nVous pouvez fournir une trace de secours : --gpx <fichier.gpx>.")
from streetcam2panoramax.dialog import _brief  # noqa: E402

trace = 'Traceback (most recent call last):\n  File "a.py", line 1, in f\n    g()\n    ^^^\nOSError: image illisible : x.jpg'
check("assistant : une erreur imprevue sans pile Python", _brief(trace) == "image illisible : x.jpg (détail dans le journal)",
      _brief(trace))
check("assistant : pas d'option de ligne de commande dans les messages",
      "--gpx" not in asker.notice.text() and "Trace GPX de secours" in asker.notice.text(), asker.notice.text())
QFileDialog.getOpenFileName = saved
asker.close()
r = run("inspect_video", {"VIDEO": novid, "GPX": gpx, "OFFSET_MS": 0, "TRACK": "TEMPORARY_OUTPUT"})
check("video sans GPS + GPX : trace produite", r["DISTANCE_M"] > 50 and "GPX" in r["REPORT"], r)

VID = os.environ.get("PANO_TEST_VIDEO", "")  # video GoPro reelle (facultatif)
GPX = os.environ.get("PANO_TEST_GPX", "")  # trace GPX couvrant la video (facultatif)
if os.path.exists(VID) and os.path.exists(GPX):
    r = run("inspect_video", {"VIDEO": VID, "GPX": GPX, "OFFSET_MS": 0, "TRACK": "TEMPORARY_OUTPUT"})
    check("processing : verification du GPS", r["DISTANCE_M"] > 1000 and "TRACK" in r, r)
    diag = external.diagnose("")
    check("outil externe pret", diag["ready"], diag)
    if diag["ready"]:
        out = os.path.join(tmp, "extract_out")
        r = run("extract_video", {"VIDEOS": [VID], "GPX": GPX, "EVERY": 50.0, "OFFSET_MS": 0, "BLUR_FILTER": True,
                                  "PYTHON": "", "OUTPUT_FOLDER": out, "IMAGES": "TEMPORARY_OUTPUT"})
        check("processing : extraction video", r["COUNT"] > 20 and os.path.exists(os.path.join(out, "images.geojson")), r)
        import threading

        fb = QgsProcessingFeedback()
        threading.Timer(4.0, fb.cancel).start()
        try:
            run("extract_video", {"VIDEOS": [VID], "GPX": GPX, "EVERY": 5.0, "OFFSET_MS": 0, "BLUR_FILTER": True,
                                  "PYTHON": "", "OUTPUT_FOLDER": os.path.join(tmp, "x2")}, feedback=fb)
            check("processing : annulation de l'extraction", False)
        except Exception as e:
            check("processing : annulation de l'extraction", "annul" in str(e).lower(), e)

# 9) l'assistant lance les memes algorithmes (resultats charges dans le projet)
dlg.folder.setFilePath(src)
dlg.tag_gpx.setFilePath(gpx)
dlg.tag_tz.setValue(1.0)
dlg.do_geotag()
wait(lambda: "job" not in dlg._jobs and dlg.folder.filePath().endswith("_geotagues"), 30)
check("assistant : positionnement GPX", dlg.folder.filePath().endswith("_geotagues")
      and bool(QgsProject.instance().mapLayersByName("Images positionnées (photos_geotagues)")), dlg.folder.filePath())
if os.path.exists(VID) and os.path.exists(GPX):
    dlg.tool = external.diagnose("")
    dlg.video.setFilePath(VID)
    dlg.gpx.setFilePath(GPX)
    dlg.every.setValue(50)
    dlg.out_dir.setFilePath(os.path.join(tmp, "dlg_extract"))
    dlg.do_extract()
    wait(lambda: "job" not in dlg._jobs, 240)
    lyrs = QgsProject.instance().mapLayersByName("Images (dlg_extract)")
    check("assistant : extraction video + couche chargee", bool(lyrs) and lyrs[0].featureCount() > 20
          and dlg.folder.filePath().endswith("dlg_extract"), dlg.folder.filePath())

# 9bis) tags : photo, cadre, sequence ; recus par le serveur avec l'envoi
from streetcam2panoramax.core import tags as pano_tags  # noqa: E402
from streetcam2panoramax.workshop import Workshop  # noqa: E402

lot3 = os.path.join(tmp, "lot3")
os.makedirs(lot3)
for n in ("p.jpg", "q.jpg"):
    Image.new("RGB", (200, 100), (90, 90, 90)).save(os.path.join(lot3, n))
run("tag_pictures", {"FOLDER": lot3, "FILES": "q.jpg", "TAGS": "osm|amenity=bench", "CLEAR": False})
tagger = Workshop(lot3)
tagger.form.tag.setText("osm|highway=street_lamp")
tagger.add_to_photo()
check("formulaire : autres tags vides apres l'ajout", tagger.form.tag.text() == "")
tagger.form.tag.setText("osm|highway=street_lamp")
tagger.form.keep_tag.setChecked(True)
tagger.view.resize(800, 400)
tagger.add_box([10, 10, 60, 80])
check("formulaire : autres tags gardes sur demande", tagger.form.tag.text() == "osm|highway=street_lamp")
tagger.form.keep_tag.setChecked(False)
tagger.form.tag.setText("")
tagger.form.category.setCurrentText("Mobilier urbain")
tagger.form.object.setCurrentText("Banc")
tagger.form.inputs["backrest"].setCurrentText("oui")
tagger.form.inputs["seats"].setCurrentText("3")
tagger.add_box([100, 10, 150, 60])
got = pano_tags.load(lot3)["p.jpg"]["annotations"]
check("formulaire : tags de l'objet", pano_tags.format_tags(got[1]["semantics"])
      == "osm|amenity=bench ; osm|backrest=yes ; osm|seats=3", got)
kinds = {o["kind"] for o in tagger.items}
check("fenetre objets : types ranges par famille", "Banc" in kinds and tagger.tree.topLevelItemCount() >= 1, kinds)
tagger.pick(120, 30)
check("fenetre objets : un clic choisit le cadre", tagger.current()["kind"] == "Banc", tagger.current())
tagger.show_view(1)
tagger.grid.selectAll()
tagger.load_thumbnails()
check("fenetre objets : grille du type et vignette", tagger.grid.count() == 1 and not tagger.grid.item(0).icon().isNull())
tagger.remove()
check("retrait d'un seul cadre", len(pano_tags.load(lot3)["p.jpg"]["annotations"]) == 1)
tagger.show_view(0)
tagger.show_photo(1)
check("avancement : photo pas saisie", tagger.status_of_photos()["q.jpg"][1] == "saisie"
      and "Saisie" in tagger.photo_state.text(), tagger.status_of_photos())
tagger.form.category.setCurrentText("Voirie et circulation")
names = [tagger.form.object.itemText(i) for i in range(tagger.form.object.count())]
check("panneaux non proposes avant envoi", "Panneau de signalisation" not in names, names)
tagger.form.category.setCurrentIndex(0)
tagger.form.tag.setText("osm|highway=street_lamp")
tagger.show_photo(0)
tagger.grab()
saved = pano_tags.load(lot3)
check("tags et cadre enregistres", saved["p.jpg"]["annotations"][0]["shape"] == [10, 10, 60, 80]
      and saved["q.jpg"]["semantics"][0]["value"] == "bench", saved)
check("cadre : coordonnees ecran -> image", abs(tagger.view.to_image(tagger.view.to_widget(100, 50))[0] - 100) < 2)
bodies[:] = []
r = run("upload", dict(api, FOLDER=lot3, TITLE="tags", VISIBILITY=1, TRANSPORT=2, TAGS="osm|highway=cycleway"))
sent = b"".join(bodies)
check("envoi : tag de sequence", b'"transport"' in sent and b'"bike"' in sent and b"cycleway" in sent)
check("envoi : tags et cadres des photos", b'name="semantics"' in sent and b'name="annotations"' in sent
      and b"street_lamp" in sent and b"bench" in sent and b"application/json" in sent)

# envoi avec la meteo (service simule)
real_fetch = algs.meteo._fetch
algs.meteo._fetch = lambda lat, lon, day, transport, today: {
    datetime(day.year, day.month, day.day, h, tzinfo=timezone.utc): {"weather": "rain", "temperature": "6"}
    for h in range(24)}
bodies[:] = []
meteo_folder = noise_folder("meteo", 7)
run("upload", dict(api, FOLDER=meteo_folder, TITLE="meteo", VISIBILITY=1, WEATHER=True))
sent = b"".join(bodies)
check("envoi avec meteo : tags du lot", b'"weather"' in sent and b'"rain"' in sent and b"Open-Meteo" in sent)
check("meteo : fichier de tags de l'utilisateur non modifie",
      not os.path.exists(os.path.join(meteo_folder, pano_tags.PICTURE_FILE)))
bodies[:] = []
checked = json.loads(run("check_upload", dict(api, FOLDER=noise_folder("verif", 9), WEATHER=True))["RESULT"])
check("verification avant envoi : meteo et objectif, sans rien envoyer", "pluie" in checked.get("weather", "")
      and checked["files"] == 2 and not bodies, checked)
algs.meteo._fetch = real_fetch

# objectif : le modele note a l'extraction part avec chaque photo
from streetcam2panoramax.core import lens as pano_lens  # noqa: E402

_reserve = tempfile.mkdtemp()
pano_lens.library_dir = lambda: _reserve  # la reserve de l'utilisateur n'est pas touchee
lens_folder = noise_folder("objectif", 9)
names = [n for n in os.listdir(lens_folder) if n.endswith(".jpg")]
pano_lens.remember(lens_folder, {"projection_type": "brown", "width": 256, "height": 256, "focal_x": 0.8,
                                 "focal_y": 0.8, "make": "essai"}, names)
bodies[:] = []
run("upload", dict(api, FOLDER=lens_folder, TITLE="objectif", VISIBILITY=1))
check("envoi : modele de l'objectif sur les photos", pano_lens.TAG.encode() in b"".join(bodies))
from PIL import Image as _Image  # noqa: E402
import json as _json  # noqa: E402

with _Image.open(os.path.join(lens_folder, names[0])) as _im:
    _w, _h = _im.size
imported = os.path.join(lens_folder, "import.json")
with open(imported, "w", encoding="utf-8") as _f:
    _json.dump({"m": {"projection_type": "perspective", "width": _w, "height": _h, "focal": 0.9, "k1": -0.123}}, _f)
import_folder = noise_folder("import", 11)
bodies[:] = []
run("upload", dict(api, FOLDER=import_folder, TITLE="import", VISIBILITY=1, LENS=imported))
check("envoi : modele d'objectif importe", b"-0.123" in b"".join(bodies))

from streetcam2panoramax.dialog import PanoramaxDialog as _LensDialog  # noqa: E402

lens_dlg = _LensDialog(None)
chooser = lens_dlg.lens_choice
check("objectif : la reserve est proposee, en 4:3 et en 16:9", chooser.count() == 13
      and any("16:9" in chooser.itemText(i) for i in range(chooser.count())))
lens_dlg.folder.setFilePath(import_folder)
lens_dlg.refresh_send_summary()
wait(lambda: not lens_dlg._jobs, 30)
check("objectif : non reconnu, l'onglet Envoi renvoie a la video", "Objectif non reconnu" in lens_dlg.send_summary.text()
      and "vidéo d'origine" in lens_dlg.send_summary.text())
check("objectif : sur des photos carrees, les formats incompatibles sont grises",
      not any(chooser.model().item(i).isEnabled() for i in range(1, chooser.count()))
      and "vos images : 1:1" in chooser.itemText(1), chooser.itemText(1))
check("objectif : import", lens_dlg.import_lens(imported) and chooser.currentIndex() == 1
      and chooser.itemText(1).endswith("importé") and not lens_dlg.btn_lens_forget.isHidden(), chooser.itemText(1))
wait(lambda: not lens_dlg._jobs, 30)
check("objectif : l'import choisi est annonce", "[choisi]" in lens_dlg.send_summary.text(), lens_dlg.send_summary.text())
again = _LensDialog(None)
check("objectif : conserve pour la fois suivante", again.lens_choice.count() == 14)
chooser.setCurrentIndex(2)  # un modele Lensfun 4:3 sur des photos carrees
wait(lambda: not lens_dlg._jobs, 30)
check("objectif : proportions differentes signalees", "ne convient pas" in lens_dlg.send_summary.text())
again.close()
chooser.setCurrentIndex(0)
_names = [n for n in os.listdir(import_folder) if n.endswith(".jpg")]
pano_lens.remember(import_folder, {"field": "SuperView"}, _names)
lens_dlg.refresh_send_summary()
wait(lambda: not lens_dlg._jobs, 30)
check("objectif : SuperView, aucun modele et pas de demande d'import",
      "étirées" in lens_dlg.send_summary.text() and "non reconnu" not in lens_dlg.send_summary.text(),
      lens_dlg.send_summary.text())
warp_folder = noise_folder("etire", 13)  # dossier neuf : un dossier deja envoye reprend son lot sans rien renvoyer
pano_lens.remember(warp_folder, {"type": "polynomial", "width": _w, "height": _h, "x": [[1, 0, 1.21]],
                                 "y": [[0, 1, 0.94]], "field": "SuperView",
                                 "camera": {"projection_type": "perspective", "width": _w, "height": _h,
                                            "focal": 0.9}},
                   [n for n in os.listdir(warp_folder) if n.endswith(".jpg")])
bodies[:] = []
run("upload", dict(api, FOLDER=warp_folder, TITLE="warp", VISIBILITY=1))
check("envoi : tag camera:warp sur une image etiree",
      pano_lens.WARP_TAG.encode() in b"".join(bodies) and pano_lens.TAG.encode() not in b"".join(bodies))
lens_dlg.close()

# 9ter) relecture des objets du serveur, sans doublon
us3 = r["UPLOAD_SET"]
col = fake.sets[us3]["associated_collections"][0]["id"]
B1 = {"key": "osm|traffic_sign", "value": "FR:B1"}
fake.items[col] = [{"id": "PIC1", "geometry": {"type": "Point", "coordinates": [2.0, 48.0]}, "properties": {
    "original_file:name": "p.jpg", "annotations": [{"id": "A1", "shape": [20, 20, 60, 60], "semantics": [
        B1, {"key": "detection_model[osm|traffic_sign=FR:B1]", "value": "m/1"}]}]}}]
DELAY[0] = 0
asked = []


def run_now(name, params, title, on_done=None, load=True, on_error=None):
    asked.append(name)
    ctx = __import__("qgis.core").core.QgsProcessingContext()
    alg = QgsApplication.processingRegistry().algorithmById("streetcam2panoramax:" + name).create()
    res, ok = alg.run(dict(params, TOKEN="TOK"), ctx, QgsProcessingFeedback())  # comme la tache de l'assistant
    assert ok, (name, params)
    if on_done:
        on_done(res, ctx)


rev = Workshop(lot3, None, BASE, us3, run_now)
check("avancement : detection a verifier", rev.status_of_photos()["p.jpg"][0] == "a verifier")
rev.show_photo(0)
rev.mark_checked()
check("avancement : photo declaree verifiee", rev.status_of_photos()["p.jpg"][0] == "verifiee" and bool(rev._seen()))
rev.undo()
rev.mark_checked()
rev.mark_checked()
rev.undo()
rev.show_photo(1)
if rev.status_of_photos()["q.jpg"][1] == "pas saisie":
    rev.mark_nothing()
    check("avancement : rien a saisir", rev.status_of_photos()["q.jpg"][1] == "rien a saisir")
    rev.mark_nothing()
rev.photo_filter.setCurrentIndex(1)  # a verifier
rev.show_photo(1)
rev.step(-1)
check("avancement : navigation filtree", rev.index == 0, rev.index)
rev.photo_filter.setCurrentIndex(0)
rev.loupe_on.setChecked(True)
rev.show_photo(0)
check("loupe : zone autour de l'objet", not rev.view.loupe_source().isEmpty(), rev.view.current)
rev.grab()
rev.loupe_on.setChecked(False)
check("relecture : detection lue", len(rev.items) == 1 and rev.items[0]["state"] == "a relire", rev.items)
annots = lambda: fake.items[col][0]["properties"]["annotations"]  # noqa: E731
rev.form.tag.setText("osm|traffic_sign=FR:B6d")
rev.add_box([22, 22, 62, 62])
check("relecture : ajout superpose = cadre complete", len(annots()) == 1
      and annots()[0]["semantics"] == [{"key": "osm|traffic_sign", "value": "FR:B6d"}], annots())
rev.form.tag.setText("osm|natural=tree")
rev.add_box([120, 20, 170, 90])
check("relecture : objet oublie ajoute", len(annots()) == 2 and len(rev.items) == 2, annots())

# tags d'une campagne deja envoyee : photo, puis campagne
from qgis.PyQt.QtWidgets import QPushButton  # noqa: E402

ph = lambda: fake.items[col][0]["properties"].get("semantics") or []  # noqa: E731
rev.show_photo(0)
rev.form.tag.setText("surface=asphalt")
rev.add_to_photo()
check("apres envoi : tag ajoute a la photo", {"key": "surface", "value": "asphalt"} in ph(), ph())
rev.tag_choice.setCurrentIndex(rev.tag_choice.findData("surface"))
rev.untag()
rev.ask_bar.findChildren(QPushButton)[0].click()
check("apres envoi : tag retire de la photo", not any(t["key"] == "surface" for t in ph()), ph())
questions = []
from qgis.PyQt.QtWidgets import QPushButton  # noqa: E402
from streetcam2panoramax.tags_panel import TagsPanel  # noqa: E402

panneau = TagsPanel(lambda p, cb: run_now("edit_tags", dict(p, INSTANCE=BASE), "Tags", lambda res, ctx: cb(res)),
                    lambda question, choices: questions.append((question, choices)))
fake.cols[col]["semantics"] = [{"key": "transport", "value": "car"}]
panneau.open(us3, "lot3", "")
check("tags de campagne : etat lu sur le serveur", panneau.transport.currentData() == "car", panneau.before)
panneau.transport.setCurrentIndex(panneau.transport.findData("bike"))
panneau.weather.setCurrentIndex(panneau.weather.findData("clouds"))
panneau.height.setValue(1.2)
panneau.check()
check("tags de campagne : rien n'est ecrit avant confirmation",
      fake.cols[col]["semantics"] == [{"key": "transport", "value": "car"}] and len(questions) == 1 and bool(questions[0][1]), questions)
questions[0][1][0][1]()
check("tags de campagne : envoyes avec la hauteur",
      {(t["key"], t["value"]) for t in fake.cols[col]["semantics"]} == {("transport", "bike"), ("weather", "clouds")}
      and any(t["key"] == "camera:height" for t in ph()), (fake.cols[col]["semantics"], ph()))
rev._loaded_once = False  # comme a la reouverture du lot
rev.state.setCurrentIndex(0)
rev.reload()
wait(lambda: rev._loaded_once, 30)
check("relecture : les objets saisis ne sont pas caches par « A relire »", rev.state.currentData() is None,
      rev.state.currentText())
rev.state.setCurrentIndex(1)  # tous les etats
tree_obj = next(o for o in rev.items if "natural" in pano_tags.format_tags(o["semantics"]))
rev.open_object(tree_obj["uid"])
rev.confirm()
check("relecture : confirmation memorisee", tree_obj["uid"] in rev._seen(), rev._seen())
rev.undo()
check("relecture : confirmation annulee", not rev._seen(), rev._seen())
rev.open_object(tree_obj["uid"])
rev.form.tag.setText("osm|natural=shrub")
rev.correct()
check("relecture : correction sur place", len(annots()) == 2 and annots()[1]["semantics"][0]["value"] == "shrub",
      annots())
rev.kind = None
rev.show_view(1)
rev.open_object(tree_obj["uid"], view=1)
rev.grid.selectAll()
rev.remove()
if not rev.ask_bar.isHidden():
    check("relecture : suppression demandee dans la vue, rien avant la reponse", len(annots()) == 2
          and "Supprimer" in rev.ask_bar.label.text(), rev.ask_bar.label.text())
    rev.ask_bar.buttons[0].click()
check("relecture : suppression depuis la grille", len(annots()) == 1 and len(rev.items) == 1, annots())
rev.grab()

# 9quater) listes personnalisees, fond de plan, visualiseur
from streetcam2panoramax.core import catalog  # noqa: E402
from streetcam2panoramax.lists_dialog import ListsDialog, lists_path  # noqa: E402

editor = ListsDialog()
editor.fill(editor.rows() + [["Divers", "Horloge", "Amenity=clock", "", "", ""]])
editor.save()
check("listes : ligne fausse refusee avec explication", "Ligne" in editor.status.text()
      and not os.path.exists(lists_path()), editor.status.text())
editor.fill(catalog.to_rows() + [["Divers", "Horloge", "amenity=clock", "Faces", "faces", ""]])
editor.save()
tagger.form.reload_lists()
catalog.save(lists_path(), catalog.to_rows() + [["Mes panneaux", "Interdictions", "traffic_sign=FR:B*", "", "", ""]])
tagger.form.reload_lists()
tagger.form.category.setCurrentText("Mes panneaux")
check("listes : un motif classe sans etre propose a la saisie", tagger.form.object.count() == 0)
rev._lists_changed()
check("listes : famille de l'utilisateur dans la relecture", rev.items[0]["family"] == "Mes panneaux", rev.items[0])
rev.file_as((rev.items[0]["family"], rev.items[0]["kind"]), "Divers", "Sens interdit")
check("listes : type range depuis la fenetre", rev.items[0]["kind"] == "Sens interdit", rev.items[0])
tagger.form.category.setCurrentText("Divers")
tagger.form.inputs["faces"].setCurrentText("2")
check("listes : objet ajoute propose dans le formulaire", pano_tags.format_tags(tagger.form.current_tags()[:2])
      == "osm|amenity=clock ; osm|faces=2", tagger.form.current_tags())
catalog.reset(lists_path())

from qgis.core import QgsCoordinateReferenceSystem, QgsRasterLayer  # noqa: E402
from qgis.gui import QgsMapCanvas  # noqa: E402

QgsProject.instance().clear()
canvas = QgsMapCanvas()
canvas.resize(600, 400)


class Iface:
    def mainWindow(self):
        return None

    def mapCanvas(self):
        return canvas

    def addDockWidget(self, area, dock):
        self.dock = dock

    def removeDockWidget(self, dock):
        pass

    def messageBar(self):
        return dlg.bar


Image.new("RGB", (400, 200), (10, 120, 10)).save(os.path.join(tmp, "serveur.jpg"))
fake.items[col][0]["assets"] = {"sd": {"href": BASE + "/pic/sd.jpg"}}
fake.items[col][0]["properties"].update({"view:azimuth": 90, "datetime": "2026-12-07T11:00:00+00:00",
                                         "pers:interior_orientation": {"sensor_array_dimensions": [200, 100]},
                                         "annotations": [{"id": "A1", "shape": [20, 20, 60, 60], "semantics": [B1]}]})
dlg.iface = Iface()
run_now_layer = processing.run("streetcam2panoramax:load_sequence", dict(api, UPLOAD_SET=us3, OUTPUT="TEMPORARY_OUTPUT"))
photos = run_now_layer["OUTPUT"]
QgsProject.instance().addMapLayer(photos)
canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
dlg._show_layer(photos)
canvas.setDestinationCrs(QgsProject.instance().crs())
rasters = [l for l in QgsProject.instance().mapLayers().values() if isinstance(l, QgsRasterLayer)]
tree = QgsProject.instance().layerTreeRoot().children()
check("fond de plan IGN ajoute sous les points", len(rasters) == 1 and "PLANIGNV2" in rasters[0].source()
      and tree[-1].layerId() == rasters[0].id(), [l.name() for l in rasters])
check("projet neuf : projection des tuiles", QgsProject.instance().crs().authid() == "EPSG:3857")
layers.ensure_basemap()
check("pas de second fond de plan", len(QgsProject.instance().mapLayers()) == 2)
layers.show_basemap("ortho")
shown = {n.name(): n.itemVisibilityChecked() for n in QgsProject.instance().layerTreeRoot().findLayers()}
check("ortho IGN a la place du plan", shown["Photographies aériennes IGN"] and not shown["Plan IGN"], shown)
viewer = dlg.viewer
wait(lambda: not viewer.view.image.isNull() and viewer.items and not dlg._jobs, 30)
check("visualiseur : image lue sur le serveur", viewer.view.image.width() == 400, viewer.photo_info.text())
check("visualiseur : cadre remis a l'echelle", viewer.view.boxes == [([20, 20, 60, 60], "")] and viewer.view.scale == 2.0,
      (viewer.view.boxes, viewer.view.scale, viewer.items, viewer.state.currentText(), viewer.photo_info.text()))
check("visualiseur : nom, heure et cap", "p.jpg" in viewer.photo_info.text() and "90" in viewer.photo_info.text(),
      viewer.photo_info.text())
viewer.bare.setChecked(True)
check("visualiseur : cadres masquables", viewer.view.boxes == [])
canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
viewer.set_context()
from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer  # noqa: E402

viewer.pick_on_map(QgsPointXY(2.0, 48.0), 0.001)
check("visualiseur : clic sur la carte", viewer.layer is photos and len(viewer.ids) == 1,
      (viewer.layer, viewer.ids, viewer.status.text()))
viewer.pick_on_map(QgsPointXY(3.0, 49.0), 0.001)
check("visualiseur : clic a cote", "Aucune photo" in viewer.status.text())
local = os.path.join(tmp, "locales")
os.makedirs(local)
Image.new("RGB", (64, 32), (0, 0, 0)).save(os.path.join(local, "p.jpg"))
photos.setCustomProperty(layers.FOLDER_PROPERTY, local)
viewer.set_layer(photos)
check("visualiseur : sequence envoyee montree telle que sur le serveur", viewer.view.image.width() == 400)
here = QgsVectorLayer("Point?crs=EPSG:4326&field=file:string&field=heading:double", "locales", "memory")
pt = QgsFeature(here.fields())
pt.setAttributes(["p.jpg", 90.0])
pt.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(2.0, 48.0)))
here.dataProvider().addFeature(pt)
here.setCustomProperty(layers.FOLDER_PROPERTY, local)
QgsProject.instance().addMapLayer(here)
viewer.set_layer(here)
check("visualiseur : photo non envoyee lue en local", viewer.view.image.width() == 64
      and viewer.source.isHidden() and viewer.publication.isHidden())
viewer.set_layer(photos)
viewer.source.setCurrentIndex(1)
check("visualiseur : bascule sur mon fichier", viewer.view.image.width() == 64)
viewer.source.setCurrentIndex(0)
check("visualiseur : retour a l'image du serveur", viewer.view.image.width() == 400)
photos.setCustomProperty(layers.UPLOAD_PROPERTY, us3)
photos.setCustomProperty(layers.TITLE_PROPERTY, "tags")
photos.setCustomProperty(layers.VISIBILITY_PROPERTY, "owner-only")
viewer.refresh_actions()
check("visualiseur : publication proposee", not viewer.publication.isHidden() and "privée" in viewer.publish_state.text(),
      viewer.publish_state.text())
photos.setCustomProperty(layers.VISIBILITY_PROPERTY, "owner-only")
def asking():
    """La barre qui pose une question (vue Photos si elle est affichee, sinon panneau)."""
    return next((b for b in (viewer.ask_bar, dlg.ask_bar) + ((dlg.viewer.ask_bar,) if dlg.viewer else ())
                 if not b.isHidden()), None)


viewer.public_button.click()
asked_text = [asking().label.text()]
asking().buttons[-1].click()  # Annuler
check("publication refusee a la confirmation", fake.sets[us3]["visibility"] == "owner-only"
      and "1 photo(s)" in asked_text[0] and "masquées" in asked_text[0], asked_text)
viewer.scope.setCurrentIndex(1)
check("aucune selection : boutons grises", not viewer.public_button.isEnabled())
viewer.selected.setChecked(True)
check("photo selectionnee depuis le visualiseur", photos.selectedFeatureCount() == 1
      and viewer.public_button.isEnabled() and "(1)" in viewer.scope.currentText(), viewer.scope.currentText())
dlg.instance.setCurrentText(BASE)
viewer.public_button.click()
asking().buttons[0].click()
wait(lambda: "job" not in dlg._jobs and "PUBLIQUE" in viewer.publish_state.text(), 30)
check("publication de la selection", fake.sets[us3]["visibility"] == "anyone" and "PUBLIQUE" in viewer.publish_state.text(),
      (fake.sets[us3]["visibility"], viewer.publish_state.text()))
viewer.scope.setCurrentIndex(0)
viewer.withdraw_button.click()
asking().buttons[0].click()
wait(lambda: "job" not in dlg._jobs and "masquée" in viewer.publish_state.text(), 30)
check("retrait d'une photo", fake.items[col][0]["properties"]["geovisio:visibility"] == "owner-only",
      viewer.publish_state.text())

# 11) photos d'un autre appareil, deja positionnees ; 360
from streetcam2panoramax.core.exif import mark_360  # noqa: E402

pano = os.path.join(tmp, "pano360")
os.makedirs(pano)
im = Image.new("RGB", (10560, 5280), (30, 60, 90))
ex = Image.Exif()
ex.get_ifd(0x8825).update({1: "N", 2: (48.0, 51.0, 0.0), 3: "W", 4: (2.0, 20.0, 0.0), 17: 99.0})
im.save(os.path.join(pano, "t.jpg"), exif=ex.tobytes())
mark_360(os.path.join(pano, "t.jpg"), 10560, 5280)
with Image.open(os.path.join(pano, "t.jpg")) as back:
    check("balise 360 ajoutee sans abimer l'image", back.size == (10560, 5280) and 2 in back.getexif().get_ifd(0x8825)
          and b"equirectangular" in open(os.path.join(pano, "t.jpg"), "rb").read(3000))
QgsProject.instance().clear()
check("photos deja positionnees affichees sans GPX", layers.load_folder(pano) == ["images"])
shot = QgsProject.instance().mapLayersByName("Images (pano360)")[0]
pos = next(shot.getFeatures()).geometry().asPoint()
check("position et cap lus dans l'EXIF", abs(pos.x() + 2.33333) < 1e-4 and abs(pos.y() - 48.85) < 1e-4
      and next(shot.getFeatures())["heading"] == 99.0, (pos.x(), pos.y()))
viewer.set_layer(shot)
check("visualiseur : image de 10 560 pixels", viewer.view.image.width() == 10560, viewer.view.image.width())
big = Workshop(pano)
check("saisie d'objets sur une 360 geante", big.view.image.width() == 10560, big.view.image.width())

# 12) reprise des reglages de l'ancien nom
from qgis.core import QgsSettings  # noqa: E402

from streetcam2panoramax.qgis_io import migrate_old_name  # noqa: E402

QgsSettings().remove("streetcam2panoramax/migrated")
QgsSettings().remove("streetcam2panoramax/instance_test")
QgsSettings().setValue("panoramax_gopro/instance_test", "ancienne")
old_dir = os.path.join(QgsApplication.qgisSettingsDirPath(), "panoramax_gopro")
os.makedirs(old_dir, exist_ok=True)
open(os.path.join(old_dir, "repris.txt"), "w").close()
migrate_old_name()
check("reprise des reglages et fichiers de l'ancien nom", QgsSettings().value("streetcam2panoramax/instance_test")
      == "ancienne" and os.path.exists(os.path.join(QgsApplication.qgisSettingsDirPath(), "streetcam2panoramax",
                                                     "repris.txt")))

# 10) serveur lent : l'interface reste reactive, fermer la fenetre n'annule rien, le suivi est automatique
import time  # noqa: E402

beats = [time.time()]
heart = QTimer()
heart.timeout.connect(lambda: beats.append(time.time()))
heart.start(50)
DELAY[0] = 0.8
dlg.folder.setFilePath(folder2)
for n in ("x.jpg", "y.jpg"):
    with open(os.path.join(folder2, n), "wb") as f:
        f.write(b"\xff\xd8x")
if os.path.exists(os.path.join(folder2, service.STATE_FILE)):
    os.remove(os.path.join(folder2, service.STATE_FILE))
beats[:] = [time.time()]
dlg.do_upload()
wait(lambda: not dlg.ask_bar.isHidden(), 30)
check("envoi : confirmation dans le panneau, rien ne part avant la reponse", "job" not in dlg._jobs
      and "Envoyer" in dlg.ask_bar.label.text(), dlg.ask_bar.label.text())
dlg.title.setText("autre titre")
check("envoi : changer un reglage retire la question", dlg.ask_bar.isHidden())
beats[:] = [time.time()]
dlg.do_upload()
wait(lambda: not dlg.ask_bar.isHidden(), 30)
dlg.ask_bar.buttons[0].click()
wait(lambda: dlg._jobs.get("job", [None] * 4)[3] == "Envoi des images", 30)
check("envoi lance", "job" in dlg._jobs, list(dlg._jobs))
check("fenetre non verrouillee pendant l'envoi", dlg.tabs.isEnabled() and not dlg.btn_upload.isEnabled())
dlg.refresh_uploads()
check("liste consultable pendant l'envoi", "list_uploads" in dlg._jobs, list(dlg._jobs))
dlg.reject()
check("fermer la fenetre n'annule pas", "job" in dlg._jobs and not dlg._jobs["job"][1].isCanceled())
wait(lambda: not dlg._jobs, 60)
gap = max(b - a for a, b in zip(beats, beats[1:]))
check("interface jamais bloquee (serveur a 0,8 s par requete)", gap < 0.5, "%.2f s" % gap)
DELAY[0] = 0
wait(lambda: not dlg._jobs, 20)
target = dlg.rows[0]["id"]
dlg.rows[0]["etat"] = "traitement 0/2"  # le faux serveur repond « pret » au premier suivi
dlg._show_progress(0)
check("barre d'avancement du traitement", dlg.table.cellWidget(0, 4) is not None)
dlg._poll_timer.start(100)
wait(lambda: not dlg._poll_timer.isActive(), 20)
check("suivi automatique jusqu'a « pret »", dlg.rows[0]["id"] == target and dlg.rows[0]["etat"] == "pret"
      and dlg.table.cellWidget(0, 4).value() == dlg.table.cellWidget(0, 4).maximum(), dlg.rows[0])
heart.stop()

from qgis.PyQt.QtWidgets import QInputDialog  # noqa: E402

wait(lambda: not dlg._jobs, 30)
dlg.goto(5)
wait(lambda: not dlg._jobs, 30)
dlg.table.selectRow(0)
lot = dlg.rows[0]["id"]
saved_item = QInputDialog.getItem
QInputDialog.getItem = staticmethod(lambda *a, **k: ("Tout le monde", True))
dlg.do_visibility()
check("visibilite publique : confirmee dans le panneau", "tout le monde" in dlg.ask_bar.label.text()
      and not dlg.ask_bar.isHidden() and fake.sets[lot]["visibility"] != "anyone", dlg.ask_bar.label.text())
dlg.do_delete()
check("suppression : la nouvelle question remplace la precedente", "Irréversible" in dlg.ask_bar.label.text()
      and len(dlg.ask_bar.buttons) == 2, dlg.ask_bar.label.text())
dlg.ask_bar.buttons[-1].click()
check("suppression annulee", lot in fake.sets and dlg.ask_bar.isHidden())
dlg.do_delete()
dlg.ask_bar.buttons[0].click()
wait(lambda: not dlg._jobs, 30)
check("suppression confirmee depuis le panneau", lot not in fake.sets)
QInputDialog.getItem = saved_item

# 12) couper le trajet, retirer des photos, caler la trace, couverture, panneau ancre
QgsProject.instance().clear()
trip = os.path.join(tmp, "trajet")
os.makedirs(trip)
feats = []
for i in range(5):  # environ 100 m entre deux photos
    Image.new("RGB", (64, 32), (i * 40, 0, 0)).save(os.path.join(trip, "f%d.jpg" % i))
    feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [2.0, 48.0 + i * 0.0009]},
                  "properties": {"file": "f%d.jpg" % i, "heading": 0.0, "utc": "2026-12-03T08:00:%02d+00:00" % (i * 10)}})
with open(os.path.join(trip, "images.geojson"), "w", encoding="utf-8") as f:
    json.dump({"type": "FeatureCollection", "features": feats}, f)
layers.load_folder(trip)
road = QgsProject.instance().mapLayersByName("Images (trajet)")[0]
r = run("remove_photos", {"FOLDER": trip, "START_M": 150.0})
check("retrait des photos pres du depart", r["COUNT"] == 2 and r["FILES_MOVED"] == "f0.jpg;f1.jpg"
      and len(service.jpeg_files(trip)) == 3, r)
QgsProject.instance().removeMapLayer(road.id())
layers.load_folder(trip)
road = QgsProject.instance().mapLayersByName("Images (trajet)")[0]
road.setCustomProperty(layers.FOLDER_PROPERTY, trip)
check("photos retirees masquees sur la carte", road.featureCount() == 3, road.featureCount())
r = run("remove_photos", {"FOLDER": trip, "RESTORE": True})
dlg._apply_removed(trip)
check("photos remises", r["COUNT"] == 2 and road.featureCount() == 5, (r["COUNT"], road.featureCount()))
dlg.gpx.setFilePath("")
dlg._show_layer(road, trip)
viewer = dlg.viewer
check("visualiseur : retrait propose, pas de calage sans trace", not viewer.local_actions.isHidden()
      and viewer.sync_button.isHidden() and viewer.publication.isHidden())
viewer.show_photo(2)
viewer.show_view(2)
viewer.load_album_thumbnails()
check("tri : une vignette par photo", viewer.album.count() == 5, viewer.album.count())
viewer.album.item(0).setSelected(True)
viewer.album.item(1).setSelected(True)
check("tri : la coche selectionne les points de la carte", road.selectedFeatureCount() == 2
      and "2 photos" in viewer.remove_button.text(), viewer.remove_button.text())
road.removeSelection()
viewer.show_view(0)
viewer.show_photo(2)
viewer.remove_button.click()
wait(lambda: not dlg._jobs and road.featureCount() == 4, 30)
check("retrait depuis le visualiseur", os.path.exists(os.path.join(trip, "_retirees", "f2.jpg"))
      and road.featureCount() == 4 and "f3.jpg" in viewer.photo_info.text(), viewer.photo_info.text())
track_file = os.path.join(tmp, "calage.gpx")
with open(track_file, "w", encoding="utf-8") as f:
    f.write('<?xml version="1.0"?><gpx version="1.1" creator="t"><trk><trkseg>%s</trkseg></trk></gpx>' % "".join(
        '<trkpt lat="%f" lon="2.0"><time>2026-12-03T08:00:%02dZ</time></trkpt>' % (48.0 + i * 0.00009, i)
        for i in range(60)))
r = run("sync_offset", {"GPX": track_file, "TIME": "2026-12-03T08:00:30+00:00", "POINT": "2.0,48.0018 [EPSG:4326]"})
check("heures d'un GeoJSON relu lisibles", "2026-12-03 08:00:30 UTC" in viewer.photo_info.text(),
      viewer.photo_info.text())
check("calage de la trace par un point", r["NEW_OFFSET_MS"] == 10000, r)
dlg.gpx.setFilePath(track_file)
viewer.show_photo(0)
check("visualiseur : calage propose avec une trace", not viewer.sync_button.isHidden())
dlg.apply_sync((track_file, True), "2026-12-03T08:00:25+00:00", 2.0, 48.0018)
wait(lambda: not dlg._jobs, 20)
check("calage : la reprise de l'extraction est proposee dans le panneau", not dlg.ask_bar.isHidden()
      and "Refaire" in dlg.ask_bar.label.text(), dlg.ask_bar.label.text())
dlg.ask_bar.buttons[-1].click()
check("decalage reporte dans l'onglet Video", dlg.offset_ms.value() == 5000 and dlg.tabs.currentIndex() == 2,
      (dlg.offset_ms.value(), dlg.tabs.currentIndex()))
dlg.instance.setCurrentText(BASE)
dlg.do_coverage()
wait(lambda: not dlg._jobs, 20)
run("add_coverage", {"INSTANCE": BASE})
cover = [l for l in QgsProject.instance().mapLayers().values() if l.customProperty(layers.COVERAGE_PROPERTY)]
check("couverture Panoramax ajoutee une seule fois", len(cover) == 1 and cover[0].isValid()
      and "/api/map/" in cover[0].source(), [l.name() for l in cover])

# 1.0.3 : doublons ecartes avant l'envoi, nettete mesuree seule, objets masques expliques, messages entiers
from datetime import datetime as _dt, timezone as _tz  # noqa: E402

from streetcam2panoramax.core import objects as pano_objects  # noqa: E402
from streetcam2panoramax.core.exif import build_exif as _exif  # noqa: E402
from streetcam2panoramax.core.track import GpsPoint as _Point  # noqa: E402

near = os.path.join(tmp, "proches")
os.makedirs(near)
for i, north in enumerate((0.0, 5.0, 5.3)):
    moment = _dt(2026, 1, 1, 8, 0, i, tzinfo=_tz.utc)
    Image.frombytes("RGB", (256, 256), os.urandom(256 * 256 * 3)).save(
        os.path.join(near, "p%d.jpg" % i), exif=_exif(_Point(float(i), moment, 48.0 + north / 111320.0, 2.0), 0.0))
dlg.folder.setFilePath(near)
dlg.refresh_send_summary()
wait(lambda: not dlg._jobs, 30)
check("doublons : la photo trop proche est annoncee", "1 trop proche" in dlg.send_summary.text(), dlg.send_summary.text())
bodies[:] = []
run("upload", dict(api, FOLDER=near, TITLE="proches", VISIBILITY=1))
sent = b"".join(bodies)
check("doublons : elle n'est pas envoyee", b'filename="p1.jpg"' in sent and b'filename="p2.jpg"' not in sent)
os.remove(os.path.join(near, service.STATE_FILE))
dlg.refresh_send_summary()
wait(lambda: not dlg._jobs, 30)
check("doublons : photos deja envoyees annoncees", "2 déjà envoyées" in dlg.send_summary.text(), dlg.send_summary.text())
dlg.skip_refused.setChecked(False)
check("doublons : controle debrayable", "Ne seront pas" not in dlg.send_summary.text())
dlg.skip_refused.setChecked(True)

dlg.camera_height.setValue(1.25)
wait(lambda: not dlg._jobs, 30)
dlg.refresh_send_summary()
wait(lambda: not dlg._jobs, 30)
check("hauteur : notee depuis l'onglet Envoi", os.path.exists(os.path.join(near, "calibration.json"))
      and "Hauteur de la caméra : 1.25 m, 3 photo(s)" in dlg.send_summary.text(), dlg.send_summary.text())
dlg.camera_height.setValue(0.0)
wait(lambda: not dlg._jobs, 30)
check("hauteur : retiree a zero", not os.path.exists(os.path.join(near, "calibration.json")))

soft = noise_folder("nettete", 5)
Image.new("RGB", (256, 256), (90, 90, 90)).save(os.path.join(soft, "zz_floue.jpg"))
dlg.folder.setFilePath(soft)
dlg.auto_sharpness()
wait(lambda: not dlg._jobs, 30)
check("nettete : mesuree sans rien deplacer", os.path.exists(os.path.join(soft, service.SHARPNESS_CSV))
      and os.path.exists(os.path.join(soft, "zz_floue.jpg")) and not dlg.btn_send_blur.isHidden()
      and "1 photo(s) floue(s)" in dlg.send_summary.text(), dlg.send_summary.text())
dlg.do_blur()
wait(lambda: not dlg._jobs, 30)
check("nettete : la photo floue est mise de cote a la demande", not os.path.exists(os.path.join(soft, "zz_floue.jpg"))
      and dlg.btn_send_blur.isHidden())

seen = Workshop(lot3)
seen.show_photo(0)
here = sum(o["file"] == seen.names[0] for o in seen.items)
seen.state.setCurrentIndex(2)  # « Confirmés » : rien ne l'est ici
check("objets masques : la photo le dit", here and "%d objet(s) masqué" % here in seen.info.text()
      and "masqué(s)" in seen.title.text(), (here, seen.info.text(), seen.title.text()))
seen.show_everything()
check("objets masques : « Tout montrer » les rend", "masqué" not in seen.title.text(), seen.title.text())
seen.close()

long_text = "Envoi refusé par le serveur : " + "détail " * 30
dlg.warn(long_text)
check("message long : affiche en entier dans le panneau", not dlg.notice.isHidden()
      and dlg.notice.text().count("détail") == 30)

from qgis.PyQt.QtCore import Qt  # noqa: E402

# sortie : avancement calcule par un traitement ; vue « Photos » ancree sous la carte
dlg.folder.setFilePath(near)
wait(lambda: not dlg._jobs, 30)
check("sortie : avancement affiche, calcule en arriere-plan", not dlg.outing.isHidden() and "3 image(s)" in dlg.outing.lines.text()
      and dlg.outing.action in ("send", "uploads"), (dlg.outing.lines.text(), dlg.outing.action))
# la campagne regardee : une ligne du suivi puis un dossier, et retour
avant = dlg.folder.filePath()
dlg._fill_table([{"id": "L9", "titre": "ancienne", "cree": "2026-01-01 10:00", "images": 12, "etat": "sequence",
                  "visibilite": "anyone", "sequences": [], "dossier": "", "erreurs": ""}])
dlg.table.cellClicked.emit(0, 0)
check("suivi : la campagne cliquee s'affiche", "ancienne" in dlg.outing.title()
      and dlg.outing.next.text().startswith("Voir les photos"), (dlg.outing.title(), dlg.outing.next.text()))
dlg.folder.setFilePath(tempfile.mkdtemp())
dlg.folder.setFilePath(avant)
wait(lambda: os.path.basename(avant) in dlg.outing.title(), 20)
check("suivi : un dossier choisi reprend la main", os.path.basename(avant) in dlg.outing.title(), dlg.outing.title())
dlg.table.cellClicked.emit(0, 0)
check("suivi : retour sur la campagne deja publiee", "ancienne" in dlg.outing.title(), dlg.outing.title())
dlg.folder.setFilePath("")
dlg.folder.setFilePath(avant)
dlg._fill_table([])
wait(lambda: os.path.basename(avant) in dlg.outing.title(), 20)
from streetcam2panoramax.help import Notice
QgsSettings().remove("streetcam2panoramax/bandeau/essai")
banner = Notice("essai", "Titre", "Texte")
replie = banner.body.isHidden()
banner.toggle.click()
again = Notice("essai", "Titre", "Texte")
check("bandeau : replie au depart, le choix est retenu", replie and not banner.body.isHidden()
      and not again.body.isHidden())
dlg.outing.next.click()
wait(lambda: not dlg._jobs, 30)  # « Voir les photos » charge le lot en arriere-plan
check("sortie : le bouton mene a l'etape suivante", dlg.tabs.currentIndex() in (4, 5), dlg.tabs.currentIndex())


class DockIface(Iface):
    window = QMainWindow()

    def mainWindow(self):
        return self.window

    def addDockWidget(self, area, dock):
        self.area = area
        self.window.addDockWidget(area, dock)

    def removeDockWidget(self, dock):
        self.window.removeDockWidget(dock)


old_viewer, dlg.viewer, dlg.iface = dlg.viewer, None, DockIface()
docked = dlg.open_window(lot3)
dlg.iface.window.resize(1400, 900)
dlg.iface.window.show()
wait(lambda: False, 0.5)
check("vue Photos : ancree sous la carte, pas une fenetre", docked.dock is not None and docked.dock.widget() is docked
      and not docked.isWindow() and dlg.iface.area == Qt.DockWidgetArea.BottomDockWidgetArea
      and docked.dock.windowTitle() == docked.windowTitle()
      and docked.windowTitle().startswith("StreetCam2Panoramax"), docked.windowTitle())
low = docked.minimumSizeHint()
check("vue Photos : tient dans un volet bas", low.height() <= 400 and low.width() <= 1000, (low.width(), low.height()))
docked.reject()
check("vue Photos : Echap ne vide pas le volet", not docked.isHidden())
docked.dock.close()
dlg.open_window(lot3)
check("vue Photos : rouverte apres fermeture", not docked.dock.isHidden() and dlg.viewer is docked)
docked.dock.grab().save(os.path.join(os.environ.get("PANO_CAPTURES", tmp), "volet.png"))
docked.shutdown()
dlg.iface.removeDockWidget(docked.dock)
dlg.viewer, dlg.iface = old_viewer, Iface()

# volet « Calage » : camera 360 a 1,5 m, cap au nord, sol plat ; la hauteur puis un repere, au clic
import math  # noqa: E402

from qgis.core import QgsPointXY as _XY  # noqa: E402

from qgis.core import QgsRectangle  # noqa: E402

rue = os.path.join(tmp, "calage")
os.makedirs(rue)
for i in range(9):  # une photo tous les 49,8 m : au-dela de 50 m, route.py coupe le parcours
    moment = _dt(2026, 12, 7, 9, i // 6, 10 * i % 60, tzinfo=_tz.utc)
    Image.new("RGB", (720, 360), (110, 115, 120)).save(
        os.path.join(rue, "img_%d.jpg" % i), exif=_exif(_Point(float(i), moment, 48.0 + 49.8 * i / 111195.0, 2.0), 0.0))


def pixel(east, north, up=-1.5):
    azimuth = math.degrees(math.atan2(east, north))
    elevation = math.degrees(math.atan2(up, math.hypot(east, north)))
    return (azimuth / 360 + 0.5) * 720, (0.5 - elevation / 180) * 360


dlg.iface = DockIface()
dlg.folder.setFilePath(rue)
wait(lambda: not dlg._jobs, 30)
calage = dlg.open_calibration()
wait(lambda: not dlg._jobs and calage.status, 30)
check("calage : volet sous la carte, quatre etapes", calage.dock is not None and calage.tabs.count() == 4
      and dlg.iface.area == Qt.DockWidgetArea.BottomDockWidgetArea and calage.status["photos"] == 9)
calage.tabs.setCurrentIndex(1)
for point in (pixel(-1, 4), pixel(1, 4), pixel(0, 4.5)):
    calage.aim(*point)
wait(lambda: not dlg._jobs and calage.status.get("mesures"), 30)
check("calage : hauteur mesuree sur une bande", calage.status["hauteur"] == [1.5, 9]
      and "1.50 m" in calage.height_value.text() and calage.measure_list.count() == 1,
      (calage.status.get("hauteur"), calage.height_value.text()))
calage.tabs.setCurrentIndex(2)
wait(lambda: not dlg._jobs, 30)
calage.go_to_stop(1)
check("calage : le jalon choisi est entoure sur la carte", calage.ring is not None)
check("calage : jalons proposes, la photo suit", len(calage.bar.stops) >= 3 and calage.name() == "img_4.jpg",
      (len(calage.bar.stops), calage.name()))
calage.number.setValue(6)
check("calage : aller a une photo par son numero", calage.name() == "img_5.jpg", calage.name())
dlg.follow_photo("img_7.jpg", rue)
check("calage : la photo choisie ailleurs est suivie", calage.name() == "img_7.jpg", calage.name())
calage.go_to_stop(0)
calage.next_gap()
check("calage : aller au prochain trou", calage.stop == 1 and calage.name() == "img_4.jpg",
      (calage.stop, calage.name(), calage.btn_gap.text()))
lon, lat = 2.0, 48.0 + 4 * 49.8 / 111195.0
from streetcam2panoramax.core import terrain as _terrain

_terrain.altitudes = lambda points, transport=None: [50.0] * len(points)  # sol plat, sans reseau
extent = canvas.extent()
calage.aim(*pixel(0, 5))
wait(lambda: not dlg._jobs and calage.aimed, 30)
check("calage : carte cadree sur le point vise", canvas.extent() != extent, canvas.extent())
check("calage : element vise, la carte attend le clic", calage.aimed is not None and canvas.mapTool() is calage.tool
      and calage.marker is not None, calage.prompt.text())
calage._picked(calage._to_map(lon + 1.4 / 74500.0, lat + (5.0 - 0.8) / 111195.0), Qt.MouseButton.LeftButton)
wait(lambda: not dlg._jobs and calage.status.get("reperes"), 30)
mark = (calage.status.get("reperes") or [{}])[0]
check("calage : cadrage rendu apres le pointage", calage.before is None)
check("calage : repere pointe sur la carte", abs(mark.get("e", 0) - 1.4) < 0.1 and abs(mark.get("n", 0) + 0.8) < 0.1
      and canvas.mapTool() is not calage.tool and len(calage.status["reperes"]) == 1
      and sum(len(s["reperes"]) for s in calage.status["jalons"]) == 1
      and calage.stop_table.topLevelItemCount() == len(calage.bar.stops), mark)
row = next(i for i, x in enumerate(calage.status["jalons"]) if x["reperes"])
calage.go_to_stop((row + 1) % len(calage.status["jalons"]))
calage.go_to_stop(*calage.rows[[r[1] for r in calage.rows].index(mark["id"])])  # depuis la liste
check("calage : depuis la liste, photo du repere et visee", calage.name() == mark["photo"]
      and [x[2] for x in calage.view.seen] == [mark["id"]] and calage.mark == mark["id"], (calage.name(), calage.view.seen))
calage.go_to_stop((row + 1) % len(calage.status["jalons"]))
canvas.setExtent(QgsRectangle(calage._to_map(*mark["vrai"]).x() - 1e-3, calage._to_map(*mark["vrai"]).y() - 1e-3,
                              calage._to_map(*mark["vrai"]).x() + 1e-3, calage._to_map(*mark["vrai"]).y() + 1e-3))
calage._map_clicked(calage._to_map(*mark["vrai"]))
check("calage : depuis la carte, photo du repere et visee", calage.name() == mark["photo"] and calage.stop == row
      and calage.view.seen and canvas.mapTool() is calage.browse, (calage.name(), calage.stop, row))
calage.go_to_stop((row + 1) % len(calage.status["jalons"]))
from qgis.PyQt.QtCore import QPoint
from qgis.PyQt.QtTest import QTest
target = calage._to_map(*mark["vrai"])
canvas.resize(600, 400)
canvas.setExtent(QgsRectangle(target.x() - 2e-3, target.y() - 2e-3, target.x() + 1e-3, target.y() + 1e-3))  # hors centre
spot = canvas.getCoordinateTransform().transform(target)
QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                 QPoint(int(round(spot.x())), int(round(spot.y()))))
check("calage : un vrai clic sur la carte mene au repere", calage.name() == mark["photo"] and calage.stop == row,
      (calage.name(), calage.stop, row))
check("calage : reperes et ecarts sur la carte",
      QgsProject.instance().mapLayersByName("Calage : repères")[0].featureCount() == 2
      and QgsProject.instance().mapLayersByName("Calage : écarts")[0].featureCount() == 1)
check("calage : parcours et jalons sur la carte", len(QgsProject.instance().mapLayersByName("Calage : parcours")) == 1
      and QgsProject.instance().mapLayersByName("Calage : parcours")[0].featureCount() == 8
      and calage.status["decalees"] > 0, calage.coverage.text())
calage.tabs.setCurrentIndex(3)
wait(lambda: not dlg._jobs, 30)
wait(lambda: not dlg._jobs, 30)
check("calage : recapitulatif avant publication", calage.btn_publish.text() == "Publier 9 photos"
      and calage.publish_rows.count() == 5, (calage.btn_publish.text(), calage.publish_rows.count()))
import json as _json

with open(os.path.join(os.path.dirname(ROOT), "contrat",
                       "ecrans", "ecrans.json"), encoding="utf-8") as _f:
    ecrans = _json.load(_f)
from streetcam2panoramax import calibrate as _c

screens = ecrans["recalage"]
check("calage : libelles et couleurs du contrat",
      {k: v["libelle"] for k, v in screens["jalons"].items()} == _c.STOP_LABELS
      and {k: v["couleur"] for k, v in screens["jalons"].items()} == _c.STOP_COLOURS
      and [(v["couleur"], v["libelle"]) for v in screens["parcours"].values()] == [(c, t) for _k, c, t in _c.STATES]
      and (screens["couleurs"]["visee"], screens["couleurs"]["visee_en_cours"]) == (_c.SEEN, _c.AIMING)
      and (screens["gestes"]["portee_du_clic_px"], screens["gestes"]["accrochage_px"],
           screens["gestes"]["demi_cote_du_zoom_m"]) == (_c.CLICK_PIXELS, _c.SNAP_PIXELS, _c.ZOOM_HALF_M))
from qgis.core import QgsVectorLayer

pcrs_file = os.path.join(tmp, "pcrs.geojson")
with open(pcrs_file, "w", encoding="utf-8") as _f:
    _f.write('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{},'
             '"geometry":{"type":"LineString","coordinates":[[2.0,48.0],[2.01,48.0]]}}]}')
pcrs = QgsProject.instance().addMapLayer(QgsVectorLayer(pcrs_file, "PCRS essai", "ogr"))
calage._fill_reference()
calage.reference.setCurrentText("PCRS essai")
vertex = calage._to_map(2.0, 48.0)
from qgis.core import QgsPointXY as _P

near = _P(vertex.x() + 5 * canvas.mapUnitsPerPixel(), vertex.y())
far = _P(vertex.x() + 30 * canvas.mapUnitsPerPixel(), vertex.y())
check("calage : le pointage s'accroche au PCRS a 12 pixels pres",
      calage._snap(near).distance(vertex) < 1e-9 and calage._snap(far) == far, (calage._snap(near), vertex))
QgsProject.instance().removeMapLayer(pcrs.id())
calage._fill_reference()
dlg.iface.window.resize(1280, 560)
dlg.iface.window.show()
todo = [i for i, s in enumerate(calage.status["jalons"]) if s["etat"] == "a_faire"]
if todo:
    calage.go_to_stop(todo[0])
    calage.toggle_skip()
    check("calage : jalon accepte sans repere", calage.status["jalons"][todo[0]]["etat"] == "passe", calage.status["jalons"])
    calage.go_to_stop(todo[0])
    calage.toggle_skip()
    check("calage : jalon repris", calage.status["jalons"][todo[0]]["etat"] == "a_faire")
    wait(lambda: not dlg._jobs, 30)
dlg.goto(3)
wait(lambda: not dlg._jobs, 30)
wait(lambda: not dlg._jobs, 30)
check("onglet Photos : etat du calage", "1.50 m" in dlg.card_height.text() and " m sur " in dlg.card_shift.text()
      and dlg.btn_calibrate.text() in ("Continuer le recalage", "Revoir le calage")
      and "photos" in dlg.btn_next_send.text(), (dlg.card_height.text(), dlg.card_shift.text(),
                                                 dlg.btn_calibrate.text(), dlg.btn_next_send.text()))
dlg.resize(420, 900)
dlg.grab().save(os.path.join(os.environ.get("PANO_CAPTURES", tmp), "photos.png"))
for tab in range(4):
    calage.tabs.setCurrentIndex(tab)
    if tab == 1:
        calage.aim(*pixel(-1, 4))
        calage.aim(*pixel(1, 4))
    wait(lambda: False, 0.5)
    calage.dock.grab().save(os.path.join(os.environ.get("PANO_CAPTURES", tmp), "calage%d.png" % (tab + 1)))
check("calage : tient dans un volet bas", calage.minimumSizeHint().height() <= 450
      and calage.minimumSizeHint().width() <= 1000, (calage.minimumSizeHint().width(), calage.minimumSizeHint().height()))
dlg.goto(3)
dlg.folder.setFilePath(src)
wait(lambda: not dlg._jobs, 30)
dlg.folder.setFilePath(rue)
wait(lambda: not dlg._jobs and "1.50 m" in dlg.card_height.text(), 30)
check("onglet Photos : cartes a jour au changement de dossier", "1.50 m" in dlg.card_height.text()
      and "photos" in dlg.btn_next_send.text(), (dlg.card_height.text(), dlg.btn_next_send.text()))
from qgis.PyQt.QtWidgets import QPushButton, QToolButton
cut = [(b.text(), b.width(), b.sizeHint().width()) for root in (dlg, calage)
       for kind in (QPushButton, QToolButton) for b in root.findChildren(kind)
       if b.text() and b.isVisible() and b.width() < b.sizeHint().width()]
check("boutons : aucun libelle rogne", not cut, cut)
calage.shutdown()
dlg.calibrator = None
dlg.iface.removeDockWidget(calage.dock)
calage.dock.hide()
dlg.iface = Iface()

from streetcam2panoramax.plugin import PanoramaxGoproPlugin  # noqa: E402

holder = Iface()
panel = PanoramaxGoproPlugin(holder)
panel.show()
check("panneau ancre a droite de la carte", holder.dock.widget() is panel.dialog
      and holder.dock.windowTitle() == "StreetCam2Panoramax" and panel.dialog.tabs.count() == 6)
panel.unload()
check("panneau retire au dechargement", panel.dialog is None)

from qgis.core import QgsApplication as _Qgs  # noqa: E402

wait(lambda: not _Qgs.taskManager().countActiveTasks(), 60)  # quitter pendant une tache fait planter QGIS
print("\n%d/%d OK" % (sum(results), len(results)))
srv.shutdown()
app.exitQgis()
sys.exit(0 if all(results) else 1)
