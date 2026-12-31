"""Ligne de commande : inspect, extract, login, logout, whoami, upload, status."""
from __future__ import annotations

import argparse
import glob
import json
import os
import struct
import sys
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional

from .curation import trim_ends
from . import attitude, capture, lens, precheck, tags
from . import __version__
from .auth import AuthError, FileTokenStore, login, login_with_token, revoke
from .export import frames_geojson, quality_summary, track_geojson
from .gpmf import TelemetryError, read_telemetry
from . import service
from .history import UploadHistory
from .panoramax_api import KNOWN_INSTANCES, ApiError, PanoramaxClient, licence_for, normalize_url
from .track import (GpsPoint, clip_window, densify, diagnose_gps, estimate_video_start, filter_points, load_gpx,
                    select_frames, shift_time)

DEFAULT_API = "ign"
STATE_FILE = service.STATE_FILE
VISIBILITIES = ["anyone", "logged-only", "owner-only"]
_transport = None  # remplace le transport HTTP (tests)


def _out(msg: str = "") -> None:
    print(msg, flush=True)


def _expand(paths: List[str]) -> List[str]:
    files: List[str] = []
    for p in paths:
        hits = sorted(glob.glob(p)) or [p]
        files.extend(hits)
    for f in files:
        if not os.path.isfile(f):
            raise SystemExit("Fichier introuvable : %s" % f)
    return files


TrackError = service.TrackError
Resolved = service.Resolved


def resolve_track(video: str, args) -> Resolved:
    return service.resolve_track(video, gpx=getattr(args, "gpx", None), mode=getattr(args, "gps_source", "auto"),
                                 offset_ms=args.offset_ms, start_utc=getattr(args, "start", None), max_dop=args.max_dop)


# ------------------------------------------------------------------ inspect --

def cmd_inspect(args) -> int:
    rc = 0
    for video in _expand(args.videos):
        try:
            r = resolve_track(video, args)
        except TrackError as e:
            _out("%s" % e)
            rc = 1
            continue
        q = quality_summary(r.raw, r.points)
        _out("%s  [%s, trace %s]" % (os.path.basename(video), r.device or "?", r.source))
        for note in r.notes:
            _out("  - " + note)
        if r.source == "camera":
            _out("  échantillons : %d, utilisables : %d (%.1f %%)" % (q["samples"], q["kept"], q["kept_pct"]))
        else:
            _out("  points GPX dans la vidéo : %d (%d après interpolation)" % (q["samples"], q["kept"]))
        _out("  distance parcourue : %.0f m" % q["length_m"])
        if q["start_utc"]:
            _out("  de %s à %s (UTC)" % (q["start_utc"], q["end_utc"]))
        if r.source == "camera" and q["kept_pct"] < 80:
            _out("  ATTENTION : moins de 80 % de points utilisables, trace peu fiable.")
        if r.source == "GPX" and r.why:
            _out("  (GPS caméra écarte : " + r.why.split("\n")[0].rstrip(":") + ")")
        if args.geojson:
            with open(args.geojson, "w", encoding="utf-8") as f:
                json.dump(track_geojson(r.points, os.path.basename(video)), f)
            _out("  trace écrite : %s" % args.geojson)
    return rc


# ------------------------------------------------------------------ extract --

def cmd_extract(args) -> int:
    videos = _expand(args.videos)
    os.makedirs(args.output, exist_ok=True)
    all_items = []
    all_kept = []
    index = 1
    for video in videos:
        if video.lower().endswith(service.RAW_EXTENSIONS) and not args.dry_run:
            raise SystemExit(service.RAW_360 % os.path.basename(video))
        try:
            r = resolve_track(video, args)
        except TrackError as e:
            raise SystemExit(str(e))
        pts, device = r.points, r.device
        for note in r.notes:
            _out("  - " + note)
        if args.trim_start or args.trim_end:
            pts = trim_ends(pts, args.trim_start, args.trim_end)
            _out("  - départ et arrivée coupes (%g m, %g m) : %d points gardes"
                 % (args.trim_start, args.trim_end, len(pts)))
        plans = select_frames(pts, every_m=args.every, min_speed=args.min_speed)
        _out("%s : trace %s, %d points, %d images prévues (1 tous les %g m)"
             % (os.path.basename(video), r.source, len(pts), len(plans), args.every))
        if not plans:
            raise SystemExit("%s : aucune image prévue (immobile ? essayez --min-speed 0.2)." % os.path.basename(video))
        all_kept.extend(pts)
        if args.dry_run:
            all_items.extend((p, "plan_%06d.jpg" % (index + i)) for i, p in enumerate(plans))
            index += len(plans)
            continue
        from .frames import extract_frames, video_info

        def progress(done, total):
            if done % 25 == 0 or done == total:
                _out("  %d / %d images" % (done, total))

        written = extract_frames(video, plans, args.output, start_index=index, quality=args.quality,
                                 make=args.make or r.make,
                                 model=args.model or (device.replace("GoPro", "").strip() if r.make else ""),
                                 heading_offset=args.heading_offset, progress=progress)
        index += len(written)
        all_items.extend(written)
        model_of_lens = lens.from_video(video)
        names = [os.path.basename(path) for _plan, path in written]
        warp = lens.video_warp(video)
        lens.remember(args.output, model_of_lens or ({"field": warp} if warp else None), names)
        try:
            tilts, without = attitude.of_video(video, written)
        except (OSError, ValueError, KeyError, IndexError, TelemetryError, struct.error) as e:
            tilts, without = {}, len(written)
            _out("  - inclinaison illisible : %s" % e)
        attitude.remember(args.output, tilts, names)
        try:
            found = capture.of_video(video, written, video_info(video))
        except (OSError, ValueError, KeyError, IndexError, TelemetryError, struct.error) as e:
            found = {}
            _out("  - réglages de la vidéo illisibles : %s" % e)
        capture.remember(args.output, found, names)
        if tilts:
            _out("  - inclinaison : %d photo(s), %d sans valeur" % (len(tilts), without))
        if warp:
            _out("  Objectif : %s étire l'image, %s" % (warp, "le tag camera:warp sera joint à ces photos."
                 if model_of_lens else "réglages incomplets : aucun modèle ne sera joint à ces photos."))
        if model_of_lens:
            _out("  - objectif : %s" % model_of_lens["name"])
    with open(os.path.join(args.output, "track.geojson"), "w", encoding="utf-8") as f:
        json.dump(track_geojson(all_kept, "trace"), f)
    with open(os.path.join(args.output, "images.geojson"), "w", encoding="utf-8") as f:
        json.dump(frames_geojson(all_items), f)
    _out("%s %d images. Couches QGIS : track.geojson et images.geojson dans %s"
         % ("Prévu :" if args.dry_run else "Écrit :", len(all_items), args.output))
    if not args.dry_run and not args.no_blur_filter and all_items:
        _filter_folder(args.output, args.blur_ratio, args.min_sharpness, 7, apply=True)
    return 0


# ------------------------------------------------------------------- geotag --

def cmd_geotag(args) -> int:
    from .geotag import geotag_folder, load_track

    try:
        points = load_track(args.gpx)
    except (OSError, ValueError) as e:
        raise SystemExit("GPX illisible : %s" % e)
    if len(points) < 2:
        raise SystemExit("Le GPX contient moins de 2 points horodates.")
    out = args.output or os.path.normpath(args.folder) + "_geotagues"
    try:
        res = service_geotag(args, points, out)
    except ValueError as e:
        raise SystemExit(str(e))
    for n in res.notes:
        _out("  - " + n)
    _out("Images : %d. Géotaguées : %d, déjà positionnées : %d, hors de la trace : %d, sans heure : %d."
         % (res.total, len(res.tagged), len(res.already_gps), len(res.outside_track), len(res.no_time)))
    if res.outside_track:
        _out("  Hors trace (vérifiez --tz et --clock-offset) : %s%s" % (", ".join(res.outside_track[:5]),
                                                                       " ..." if len(res.outside_track) > 5 else ""))
    if res.tagged:
        with open(os.path.join(out, "images.geojson"), "w", encoding="utf-8") as f:
            json.dump(frames_geojson(res.tagged), f)
        with open(os.path.join(out, "track.geojson"), "w", encoding="utf-8") as f:
            json.dump(track_geojson([p for p in points if res.tagged[0][0].point.utc.timestamp() - 600 <= p.t
                                     <= res.tagged[-1][0].point.utc.timestamp() + 600], "trace"), f)
    _out("Copies écrites dans %s (originaux intacts). Ensuite : upload \"%s\"" % (out, out))
    return 0 if res.tagged or res.already_gps else 1


def service_geotag(args, points, out):
    from .geotag import geotag_folder

    return geotag_folder(args.folder, out, points, tz_hours=args.tz, clock_offset_s=args.clock_offset,
                         overwrite_gps=args.overwrite_gps, max_gap_s=args.max_gap)


# ------------------------------------------------------------------- filter --

REJECT_DIR = service.REJECT_DIR
SHARPNESS_CSV = service.SHARPNESS_CSV


def _filter_folder(folder: str, ratio: float, min_score: float, window: int, apply: bool) -> int:
    """Mesure la nettete des JPEG du dossier ; deplace les images floues dans `_flous/`."""
    if not service.jpeg_files(folder):
        raise SystemExit("Aucun JPEG dans %s." % folder)
    res = service.filter_folder(folder, ratio, min_score, window, apply,
                                progress=lambda i, n: _out("  netteté mesurée : %d / %d" % (i, n)) if i % 100 == 0 else None)
    n, bad = res["total"], res["rejected"]
    if res["unreadable"]:
        _out("Fichiers illisibles, laissés en place : %s" % ", ".join(res["unreadable"][:10]))
    _out("Netteté : %d images, floues : %d (%.0f %%). Détail : %s" % (n, len(bad), 100.0 * len(bad) / n, SHARPNESS_CSV))
    if not apply:
        _out("Simulation : rien n'a été déplacé (relancez sans --dry-run).")
    elif bad:
        _out("Images floues déplacées dans %s (remettez-en dans le dossier pour les envoyer quand même)." % REJECT_DIR)
    return 0


def cmd_filter(args) -> int:
    return _filter_folder(args.folder, args.blur_ratio, args.min_sharpness, args.window, apply=not args.dry_run)


# --------------------------------------------------------------------- auth --

def _client(args, with_token=True) -> PanoramaxClient:
    url = normalize_url(args.api_url)
    client = PanoramaxClient(url, transport=_transport)
    if with_token:
        client.token = args.token or os.environ.get("PANORAMAX_TOKEN") or FileTokenStore().load(url)
    return client


def cmd_login(args) -> int:
    client = _client(args, with_token=False)
    store = FileTokenStore()
    try:
        if args.token:
            user = login_with_token(client, store, args.token)
        else:
            _out("Ouverture du navigateur pour valider la connexion à %s ..." % client.base_url)

            def open_browser(url):
                _out("Si rien ne s'ouvre, allez sur : %s" % url)
                webbrowser.open(url)

            user = login(client, store, open_browser,
                         on_wait=lambda s: None if int(s) % 20 else _out("  en attente de la validation (%d s)..." % s))
    except (AuthError, ApiError) as e:
        raise SystemExit("Échec de la connexion : %s" % e)
    _out("Connecté en tant que %s." % user.get("name", "?"))
    return 0


def cmd_logout(args) -> int:
    store, url = FileTokenStore(), normalize_url(args.api_url)
    token = store.load(url)
    revoked = bool(token) and revoke(PanoramaxClient(url), token)
    store.delete(url)
    _out("Déconnecté : jeton révoqué sur le serveur." if revoked else
         "Jeton local supprimé. Le serveur ne l'a pas révoqué : retirez-le depuis votre profil s'il existe encore.")
    return 0


def cmd_whoami(args) -> int:
    client = _client(args)
    if not client.token:
        raise SystemExit("Non connecté : lancez `login`.")
    try:
        me = client.me()
    except ApiError as e:
        raise SystemExit("Jeton refuse : %s" % e)
    _out("%s sur %s" % (me.get("name"), client.base_url))
    return 0


# ------------------------------------------------------------------- upload --

def cmd_upload(args) -> int:
    folder = args.folder
    files = sorted(glob.glob(os.path.join(folder, "*.jpg")) + glob.glob(os.path.join(folder, "*.jpeg")))
    if not files:
        raise SystemExit("Aucun JPEG dans %s." % folder)
    client = _client(args)
    if not client.token:
        raise SystemExit("Non connecté : lancez `login --api-url %s` d'abord." % args.api_url)
    licence = licence_for(client.base_url)
    _out("Instance : %s" % client.base_url)
    _out("Images : %d (dans %s)" % (len(files), folder))
    if not args.keep_duplicates:
        found = precheck.refused(files, client.base_url, precheck.server_rules(client), UploadHistory(),
                                 service.current_lot(folder))
        if found:
            _out("Non envoyées, le serveur les refuserait : %s (--keep-duplicates pour les envoyer quand même)."
                 % precheck.describe(found))
            files = [f for f in files if os.path.basename(f) not in found]
        if not files:
            raise SystemExit("Aucune image à envoyer.")
    if not os.path.exists(os.path.join(folder, SHARPNESS_CSV)):
        _out("Note : netteté non vérifiée (pas de %s) ; `filter %s` écarte les images floues." % (SHARPNESS_CSV, folder))
    _out("Licence appliquée par l'instance : %s" % (licence or "inconnue - vérifiez les conditions du site"))
    _out("Visibilité : %s. Le flou des visages et plaques est appliqué par le serveur."
         % (args.visibility or "celle par défaut de votre compte/instance"))
    _confirm("Envoyer ?", args.yes)
    try:
        semantics = tags.sequence_tags(args.transport or "", "\n".join(args.semantic))
    except ValueError as e:
        raise SystemExit(str(e))
    title = args.title or os.path.basename(os.path.abspath(folder))
    try:
        us_id = service.upload_folder(
            client, folder, files, title, visibility=args.visibility, semantics=semantics, history=UploadHistory(),
            lens_file=args.lens,
            log=_out, progress=lambda i, n: _out("  %d / %d" % (i, n)) if i % 10 == 0 or i == n else None)
        _out("Envoi terminé. Traitement par le serveur...")
        if args.wait:
            st = client.wait_ready(us_id, on_status=lambda s: _out("  prêt : %s, %s" % (s.get("ready"), s.get("items_status"))))
            _out("Termine." if st.get("ready") else "Traitement encore en cours : suivez avec `status %s`." % us_id)
    except ApiError as e:
        raise SystemExit("Erreur API : %s (relancez la même commande pour reprendre)." % e)
    _out("Suivi : python -m streetcam2panoramax_cli status %s --api-url %s" % (us_id, args.api_url))
    return 0


def cmd_status(args) -> int:
    client = _client(args)
    try:
        st = client.get_upload_set(args.upload_set_id)
    except ApiError as e:
        raise SystemExit("Erreur API : %s" % e)
    _out("Lot %s : prêt=%s, images=%s" % (st.get("id"), st.get("ready"), st.get("nb_items")))
    _out("États : %s" % json.dumps(st.get("items_status"), ensure_ascii=False))
    for c in st.get("associated_collections", []):
        _out("Séquence : %s/api/collections/%s (%s images)" % (client.base_url, c.get("id"), c.get("nb_items")))
    return 0


# ------------------------------------------------------------------ gestion --

def _confirm(question: str, yes: bool) -> None:
    if yes:
        return
    if not sys.stdin or not sys.stdin.isatty():
        raise SystemExit("Confirmation requise : relancez avec --yes.")
    try:
        answer = input(question + " [o/N] ")
    except EOFError:
        raise SystemExit("Confirmation requise : relancez avec --yes.")
    if answer.strip().lower() not in ("o", "oui", "y", "yes"):
        raise SystemExit("Annule.")


def _need_token(args) -> PanoramaxClient:
    client = _client(args)
    if not client.token:
        raise SystemExit("Non connecté : lancez `login --api-url %s` d'abord." % args.api_url)
    return client


_state_label = service.state_label


def cmd_list(args) -> int:
    client = _need_token(args)
    history = UploadHistory()
    rows = service.list_rows(client, history, limit=args.limit, include_deleted=args.history, log=_out)
    if args.json:
        _out(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if not rows:
        _out("Aucun envoi.")
        return 0
    _out("%-36s  %-16s  %-22s  %6s  %-18s  %s" % ("ID du lot", "Créé (UTC)", "Titre", "Images", "État", "Visibilité"))
    for r in rows:
        _out("%-36s  %-16s  %-22s  %6s  %-18s  %s" % (r["id"], r["cree"], r["titre"][:22], r["images"], r["etat"], r["visibilite"]))
    _out("")
    _out("Détails : show <id>   Visibilité : visibility <id> <valeur>   Suppression : delete <id>")
    return 0


def cmd_show(args) -> int:
    client = _need_token(args)
    try:
        us = client.get_upload_set(args.upload_set_id)
    except ApiError as e:
        raise SystemExit("Lot introuvable ou inaccessible : %s" % e)
    _out("Lot : %s" % us.get("id"))
    _out("Titre : %s" % us.get("title"))
    _out("Créé le : %s" % us.get("created_at"))
    _out("État : %s (images : %s, visibilité : %s)" % (_state_label(us), us.get("nb_items"), us.get("visibility") or "defaut"))
    _out("Statuts des images : %s" % json.dumps(us.get("items_status"), ensure_ascii=False))
    loc = UploadHistory().find(client.base_url, us.get("id", ""))
    if loc:
        _out("Dossier source : %s" % loc.get("folder"))
    for c in us.get("associated_collections") or []:
        _out("Séquence : %s  (%s images)  %s/api/collections/%s" % (c.get("id"), c.get("nb_items"), client.base_url, c.get("id")))
    try:
        rejected = [f for f in client.list_files(us["id"]) if f.get("rejected")]
    except ApiError:
        rejected = []
    if rejected:
        _out("Images refusées : %d" % len(rejected))
        for f in rejected[:10]:
            r = f["rejected"]
            _out("  %s : %s (%s)" % (f.get("file_name"), r.get("message") or r.get("reason"), r.get("severity")))
    _out("")
    _out("Actions possibles :")
    _out("  visibility %s anyone|logged-only|owner-only" % us.get("id"))
    _out("  delete %s            (supprime le lot, ses images et ses séquences)" % us.get("id"))
    for c in us.get("associated_collections") or []:
        _out("  delete-sequence %s   (supprime seulement cette séquence)" % c.get("id"))
    return 0


def cmd_visibility(args) -> int:
    client = _need_token(args)
    try:
        us = client.get_upload_set(args.upload_set_id)
    except ApiError as e:
        raise SystemExit("Lot introuvable ou inaccessible : %s" % e)
    if args.visibility == "anyone":
        _confirm("Rendre ce lot (%s images) visible par tout le monde ?" % us.get("nb_items"), args.yes)
    try:
        client.patch_upload_set(us["id"], visibility=args.visibility)
        for c in us.get("associated_collections") or []:
            client.patch_collection(c["id"], visibility=args.visibility)
    except ApiError as e:
        raise SystemExit("Modification refusée : %s" % e)
    _out("Visibilité : %s (lot et %d séquence(s))." % (args.visibility, len(us.get("associated_collections") or [])))
    return 0


def _forget_local_state(history: UploadHistory, api_url: str, upload_set_id: str) -> None:
    history.forget_sent(api_url, upload_set_id)
    entry = history.update(api_url, upload_set_id, status="supprime")
    folder = (entry or {}).get("folder")
    if not folder:
        return
    path = os.path.join(folder, STATE_FILE)
    try:
        with open(path, encoding="utf-8") as f:
            same = json.load(f).get("upload_set_id") == upload_set_id
        if same:  # sinon un nouvel `upload` tenterait de reprendre un lot supprime
            os.remove(path)  # (fichier ferme avant : Windows refuse de supprimer un fichier ouvert)
    except (OSError, ValueError):
        pass


def cmd_delete(args) -> int:
    client = _need_token(args)
    try:
        us = client.get_upload_set(args.upload_set_id)
    except ApiError as e:
        raise SystemExit("Lot introuvable ou inaccessible : %s" % e)
    cols = us.get("associated_collections") or []
    _out("Lot : %s  \"%s\"  (%s images, %d séquence(s))" % (us.get("id"), us.get("title"), us.get("nb_items"), len(cols)))
    _confirm("Supprimer DÉFINITIVEMENT ce lot, ses images et ses séquences sur %s ? (irréversible)" % client.base_url, args.yes)
    try:
        client.delete_upload_set(us["id"])
    except ApiError as e:
        raise SystemExit("Suppression refusée : %s" % e)
    _forget_local_state(UploadHistory(), client.base_url, us["id"])
    _out("Lot supprimé. Les images disparaissent de la carte ; l'effacement définitif des fichiers est asynchrone.")
    return 0


def cmd_delete_sequence(args) -> int:
    client = _need_token(args)
    try:
        col = client.get_collection(args.collection_id)
    except ApiError as e:
        raise SystemExit("Séquence introuvable ou inaccessible : %s" % e)
    n = (col.get("stats:items") or {}).get("count", "?")
    _out("Séquence : %s  \"%s\"  (%s images)" % (args.collection_id, col.get("title"), n))
    _confirm("Supprimer DÉFINITIVEMENT cette séquence et ses images sur %s ? (irréversible)" % client.base_url, args.yes)
    try:
        client.delete_collection(args.collection_id)
    except ApiError as e:
        raise SystemExit("Suppression refusée : %s" % e)
    _out("Séquence supprimée (images masquées tout de suite, effacées ensuite).")
    return 0


# --------------------------------------------------------------------- main --

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="streetcam2panoramax", description="Vidéos GoPro -> images géolocalisées -> Panoramax")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def track_opts(sp):
        sp.add_argument("--max-dop", type=float, default=5.0, help="DOP maximal accepte (défaut 5)")
        sp.add_argument("--offset-ms", type=float, default=0.0,
                        help="décale la trace dans la vidéo, en ms (positif = plus tard ; défaut 0)")
        sp.add_argument("--gpx", help="trace GPX de secours (ex. téléphone), utilisée si le GPS caméra est mauvais")
        sp.add_argument("--gps-source", choices=["auto", "camera", "gpx"], default="auto",
                        help="auto : caméra si >= 80 %% de points valides, sinon le GPX (défaut) ; "
                             "gpx : forcer le GPX ; caméra : ignorer le GPX")
        sp.add_argument("--start", help="heure UTC de début de la vidéo pour caler le GPX "
                                        "(défaut : déduite de l'horloge de la caméra)")

    s = sub.add_parser("inspect", help="vérifier la télémétrie GPS d'une ou plusieurs vidéos")
    s.add_argument("videos", nargs="+")
    s.add_argument("--geojson", help="écrire la trace en GeoJSON")
    track_opts(s)
    s.set_defaults(func=cmd_inspect)

    s = sub.add_parser("extract", help="extraire des images géotaguées")
    s.add_argument("videos", nargs="+")
    s.add_argument("-o", "--output", required=True, help="dossier de sortie")
    s.add_argument("--every", type=float, default=5.0, help="une image tous les N mètres (défaut 5)")
    s.add_argument("--min-speed", type=float, default=0.5, help="vitesse mini en m/s pour avancer (défaut 0.5)")
    s.add_argument("--quality", type=int, default=92, help="qualité JPEG (défaut 92)")
    s.add_argument("--heading-offset", type=float, default=0.0, help="correction du cap en degrés")
    s.add_argument("--model", help="modèle de caméra écrit dans l'EXIF (défaut : lu dans la vidéo)")
    s.add_argument("--make", help="marque de la caméra écrite dans l'EXIF (défaut : GoPro pour une vidéo GoPro)")
    s.add_argument("--trim-start", type=float, default=0.0, help="ne rien extraire sur les premiers N mètres")
    s.add_argument("--trim-end", type=float, default=0.0, help="ne rien extraire sur les derniers N mètres")
    s.add_argument("--dry-run", action="store_true", help="planifier sans extraire d'images")
    s.add_argument("--no-blur-filter", action="store_true", help="ne pas écarter les images floues")
    s.add_argument("--blur-ratio", type=float, default=0.5,
                   help="écarter une image dont la netteté < ratio x celle de ses voisines (défaut 0.5)")
    s.add_argument("--min-sharpness", type=float, default=80.0,
                   help="seuil absolu de netteté (défaut 80 ; 0 = désactivé)")
    track_opts(s)
    s.set_defaults(func=cmd_extract)

    s = sub.add_parser("geotag", help="géotaguer des images d'une autre source avec un GPX (copies, originaux intacts)")
    s.add_argument("folder", help="dossier de JPEG avec heure de prise de vue (EXIF)")
    s.add_argument("--gpx", required=True, help="trace GPX couvrant la prise de vue")
    s.add_argument("-o", "--output", help="dossier de sortie (défaut : <dossier>_geotagues)")
    s.add_argument("--tz", type=float, help="décalage horaire de l'heure EXIF par rapport à UTC, en heures "
                                            "(défaut : EXIF OffsetTime, sinon fuseau de cet ordinateur)")
    s.add_argument("--clock-offset", type=float, default=0.0,
                   help="avance de l'horloge de l'appareil sur l'heure réelle, en secondes (défaut 0)")
    s.add_argument("--max-gap", type=float, default=30.0, help="trou maximal toléré dans la trace, en s (défaut 30)")
    s.add_argument("--overwrite-gps", action="store_true", help="recalculer aussi les images déjà positionnées")
    s.set_defaults(func=cmd_geotag)

    s = sub.add_parser("filter", help="écarter les images floues d'un dossier (à faire avant l'envoi)")
    s.add_argument("folder")
    s.add_argument("--blur-ratio", type=float, default=0.5)
    s.add_argument("--min-sharpness", type=float, default=80.0)
    s.add_argument("--window", type=int, default=7, help="voisines comparées de chaque côté (défaut 7)")
    s.add_argument("--dry-run", action="store_true", help="mesurer et écrire sharpness.csv sans rien déplacer")
    s.set_defaults(func=cmd_filter)

    def api_opts(sp):
        sp.add_argument("--api-url", default=DEFAULT_API,
                        help="instance : %s ou une URL (défaut %s)" % (", ".join(KNOWN_INSTANCES), DEFAULT_API))
        sp.add_argument("--token", help="jeton (sinon : variable PANORAMAX_TOKEN ou connexion enregistrée)")

    s = sub.add_parser("login", help="se connecter (ouvre le navigateur)")
    api_opts(s)
    s.set_defaults(func=cmd_login)
    s = sub.add_parser("logout", help="se déconnecter et révoquer le jeton")
    api_opts(s)
    s.set_defaults(func=cmd_logout)
    s = sub.add_parser("whoami", help="vérifier la connexion")
    api_opts(s)
    s.set_defaults(func=cmd_whoami)

    s = sub.add_parser("upload", help="envoyer un dossier d'images sur Panoramax")
    s.add_argument("folder")
    api_opts(s)
    s.add_argument("--title")
    s.add_argument("--visibility", choices=["anyone", "logged-only", "owner-only"])
    s.add_argument("--semantic", action="append", default=[], metavar="CLE=VALEUR", help="tag de la séquence")
    s.add_argument("--transport", choices=tags.TRANSPORTS, help="mode de déplacement (tag transport)")
    s.add_argument("--wait", action="store_true", help="attendre la fin du traitement serveur")
    s.add_argument("--yes", action="store_true", help="ne pas demander de confirmation")
    s.add_argument("--keep-duplicates", action="store_true", help="envoyer aussi les photos que le serveur refuserait")
    s.add_argument("--lens", metavar="cameras.json", help="modèle d'objectif (format OpenSfM / OpenDroneMap)")
    s.set_defaults(func=cmd_upload)

    s = sub.add_parser("status", help="état d'un lot envoyé")
    s.add_argument("upload_set_id")
    api_opts(s)
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("list", help="lister vos envois (serveur + journal local)")
    api_opts(s)
    s.add_argument("--limit", type=int, default=100, help="nombre maximum de lots (1-100)")
    s.add_argument("--history", action="store_true", help="inclure aussi les lots supprimés du journal local")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("show", help="détail d'un lot et actions possibles")
    s.add_argument("upload_set_id")
    api_opts(s)
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("visibility", help="changer la visibilité d'un lot")
    s.add_argument("upload_set_id")
    s.add_argument("visibility", choices=VISIBILITIES)
    api_opts(s)
    s.add_argument("--yes", action="store_true")
    s.set_defaults(func=cmd_visibility)

    s = sub.add_parser("delete", help="supprimer un lot (images et séquences comprises)")
    s.add_argument("upload_set_id")
    api_opts(s)
    s.add_argument("--yes", action="store_true")
    s.set_defaults(func=cmd_delete)

    s = sub.add_parser("delete-sequence", help="supprimer une séquence")
    s.add_argument("collection_id")
    api_opts(s)
    s.add_argument("--yes", action="store_true")
    s.set_defaults(func=cmd_delete_sequence)
    return p


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = build_parser().parse_args(argv)
    return args.func(args)
