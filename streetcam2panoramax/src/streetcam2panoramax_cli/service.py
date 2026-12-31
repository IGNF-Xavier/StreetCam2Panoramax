"""Operations de haut niveau partagees par la CLI et le plugin QGIS (Python pur)."""
from __future__ import annotations

import json
import os
import uuid
from typing import Dict, Callable, List, Optional

from . import attitude, calibration, capture, lens, precheck, tags
from .history import UploadHistory, file_digest
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .embedded import read_video
from .gpmf import TelemetryError, read_telemetry
from .track import (GpsPoint, clip_window, densify, diagnose_gps, estimate_video_start, filter_points, load_gpx,
                    shift_time)

from .panoramax_api import ApiError, PanoramaxClient

STATE_FILE = ".streetcam2panoramax_upload.json"
OLD_STATE_FILE = ".gopro2panoramax_upload.json"  # envoi commence avant le changement de nom
Log = Callable[[str], None]


class Cancelled(Exception):
    pass


def state_label(us: dict) -> str:
    st = us.get("items_status") or {}
    if not us.get("completed"):
        return "envoi incomplet"
    bad = (st.get("broken") or 0) + (st.get("rejected") or 0)
    if bad:
        return "ERREURS (%d)" % bad
    if us.get("ready"):
        return "pret"
    return "traitement %d/%d" % (st.get("prepared") or 0, us.get("nb_items") or 0)


REJECTIONS = {"file_duplicate": "déjà envoyée dans un envoi précédent (rien à faire)",
              "capture_duplicate": "trop proche de l'image précédente (normal à l'arrêt, rien à faire)",
              "invalid_file": "fichier illisible ou format refuse (réexportez la photo)",
              "invalid_metadata": "position ou date manquante ou invalide (calez les photos sur un GPX)"}


def rejections(client: PanoramaxClient, upload_set_id: str) -> List[str]:
    """Une ligne « image : motif » par fichier refuse par le serveur."""
    out = []
    for f in client.list_files(upload_set_id):
        why = f.get("rejected")
        if why:
            reason = why.get("reason", "")
            out.append("%s : %s" % (f.get("file_name", "?"),
                                    REJECTIONS.get(reason) or why.get("message") or reason or "refusee"))
    return out


def with_errors(client: PanoramaxClient, us: dict) -> str:
    """Motifs des rejets d'un lot en erreur, un par ligne ; vide sinon ou si le serveur ne repond pas."""
    if not state_label(us).startswith("ERREURS"):
        return ""
    try:
        return "\n".join(rejections(client, us["id"]))
    except ApiError:
        return ""


def list_rows(client: PanoramaxClient, history: UploadHistory, limit: int = 100,
              include_deleted: bool = False, log: Optional[Log] = None) -> List[dict]:
    """Lots du serveur croises avec le journal local, du plus recent au plus ancien."""
    rows, seen, server_ok = [], set(), True
    try:
        sets = client.list_upload_sets(limit=limit)
    except ApiError as e:
        if log:
            log("Liste du serveur indisponible (%s) : journal local seul." % e)
        sets, server_ok = [], False
    for us in sets:
        seen.add(us["id"])
        if us.get("items_status") is None and us.get("completed"):
            # Verifie sur panoramax.ign.fr : la liste ne calcule ni `ready` ni `items_status`, le detail oui.
            try:
                us = client.get_upload_set(us["id"])
            except ApiError:
                pass
        loc = history.find(client.base_url, us["id"]) or {}
        rows.append({
            "id": us["id"], "titre": us.get("title", ""), "cree": (us.get("created_at") or "")[:16].replace("T", " "),
            "images": us.get("nb_items", 0), "etat": state_label(us),
            "visibilite": us.get("visibility") or "(defaut)",
            "sequences": [c["id"] for c in us.get("associated_collections") or []],
            "dossier": loc.get("folder", ""), "erreurs": with_errors(client, us),
        })
    covered = {cid for r in rows for cid in r["sequences"]}
    try:
        others = client.list_my_collections(limit=limit) if server_ok else []
    except ApiError as e:
        others = []
        if log:
            log("Liste des séquences indisponible : %s" % e)
    for c in others:  # sans lot : envoyees autrement, ou anciennes
        if c["id"] not in covered:
            rows.append({"id": c["id"], "titre": c.get("title", ""), "cree": (c.get("created") or "")[:16].replace("T", " "),
                         "images": (c.get("stats:items") or {}).get("count", 0), "etat": "sequence",
                         "visibilite": c.get("geovisio:visibility") or "?", "sequences": [c["id"]], "dossier": "",
                         "erreurs": ""})
    for e in history.all(client.base_url):
        if e["upload_set_id"] in seen:
            continue
        if e.get("status") == "supprime" and not include_deleted:
            continue
        etat = e.get("status", "?") if not server_ok else (
            "supprime" if e.get("status") == "supprime" else "absent du serveur")
        rows.append({"id": e["upload_set_id"], "titre": e.get("title", ""), "cree": e.get("created", "")[:16].replace("T", " "),
                     "images": e.get("nb_files", 0), "etat": etat, "visibilite": "?", "sequences": [],
                     "dossier": e.get("folder", ""), "erreurs": ""})
    rows.sort(key=lambda r: r["cree"], reverse=True)
    return rows


def current_lot(folder: str) -> str:
    """Identifiant du lot que l'envoi de ce dossier reprendrait ; vide sinon."""
    try:
        with open(os.path.join(folder, STATE_FILE), encoding="utf-8") as f:
            return str(json.load(f).get("upload_set_id") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def jpeg_files(folder: str) -> List[str]:
    names = [n for n in os.listdir(folder) if n.lower().endswith((".jpg", ".jpeg"))]
    return [os.path.join(folder, n) for n in sorted(names)]


def upload_folder(client: PanoramaxClient, folder: str, files: List[str], title: str,
                  visibility: Optional[str] = None, semantics: Optional[List[dict]] = None,
                  history: Optional[UploadHistory] = None, log: Log = lambda m: None,
                  progress: Callable[[int, int], None] = lambda d, t: None,
                  should_cancel: Callable[[], bool] = lambda: False,
                  extra: Optional[Dict[str, list]] = None,
                  lens_file: Optional[str] = None) -> str:
    """Envoie `files`, reprend un envoi interrompu, termine le lot. Retourne l'id du lot."""
    history = history or UploadHistory()
    if lens_file:
        lens.load_cameras(lens_file)  # illisible : on s'arrete avant de creer le lot
    state_path = os.path.join(folder, STATE_FILE)
    old = os.path.join(folder, OLD_STATE_FILE)
    if os.path.exists(old) and not os.path.exists(state_path):
        os.replace(old, state_path)
    state = {}
    if os.path.exists(state_path):
        try:
            with open(state_path, encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {}
        if state.get("api_url") != client.base_url:
            state = {}
    us_id = state.get("upload_set_id")
    if us_id:
        try:
            client.get_upload_set(us_id)
            log("Reprise du lot %s" % us_id)
        except ApiError as e:
            if e.status != 404:
                raise
            log("Le lot précédent n'existe plus sur le serveur : nouveau lot.")
            us_id = None
    ids = dict(state.get("pictures") or {}) if us_id else {}
    if not us_id:
        distance = None
        if len(precheck.described(files)) > 1:
            rules = precheck.server_rules(client)
            if rules and precheck.close_described(files, *rules):
                distance = precheck.KEEP_DISTANCE
                log("Des photos décrites sont proches les unes des autres : le serveur les gardera toutes.")
        us = client.create_upload_set(title, estimated_nb_files=len(files), visibility=visibility,
                                      semantics=semantics or None, duplicate_distance=distance)
        us_id = us["id"]
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump({"api_url": client.base_url, "upload_set_id": us_id}, f)
        history.add(client.base_url, us_id, title, folder, len(files))
        log("Lot créé : %s" % us_id)
    # identifiant de chaque photo, choisi avant l'envoi : les reperes la designent, une reprise garde le meme
    for path in files:
        ids.setdefault(os.path.basename(path), str(uuid.uuid4()))
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump({"api_url": client.base_url, "upload_set_id": us_id, "pictures": ids}, f)
    picture_tags = tags.load(folder)
    sequence_tags = list(semantics or [])
    done = {x["file_name"] for x in client.list_files(us_id)}
    todo = [p for p in files if os.path.basename(p) not in done]
    log("%d déjà envoyées, %d à envoyer" % (len(done), len(todo)))
    refused: Dict[str, str] = {}
    lens_tags = lens.tags(todo, lens_file, refused)
    if refused:
        log("Objectif refusé : %s. Ces modèles ne sont pas joints." % lens.describe_refused(refused))
    tilts = attitude.upload_fields(todo)
    tilt_tags = attitude.tags(todo)
    calibrated = calibration.tags(files, ids)
    captured = capture.tags(files, folder)
    framed = calibration.annotations(files)
    if any(t["key"] == calibration.SHIFT for found in calibrated.values() for t in found):
        log(calibration.accuracy_note(folder))
    if tilt_tags:
        log("Inclinaison jointe à %d photo(s)." % len(tilt_tags))
    sent: List[str] = []
    for i, path in enumerate(todo, 1):
        if should_cancel():
            history.add_sent(client.base_url, us_id, sent)
            raise Cancelled("Envoi interrompu : relancez pour reprendre.")
        entry = picture_tags.get(os.path.basename(path), {})
        semantics = list(entry.get("semantics") or []) + (extra or {}).get(os.path.basename(path), [])
        # le modele de l'objectif, sauf si l'utilisateur a deja saisi ce tag
        keys = {tag["key"] for tag in semantics + list(sequence_tags)}
        semantics += [tag for tag in lens_tags.get(os.path.basename(path), []) if tag["key"] not in keys]
        name = os.path.basename(path)
        fields = tilts.get(name)
        if attitude.TAG in keys:
            fields = None  # saisie par l'utilisateur : pas de seconde valeur
        else:
            semantics += tilt_tags.get(name, [])
        semantics += [tag for tag in calibrated.get(name, []) if tag["key"] not in keys]
        semantics += [tag for tag in captured.get(name, []) if tag["key"] not in keys]
        client.add_file(us_id, path, semantics=semantics or None,
                        annotations=(entry.get("annotations") or []) + framed.get(name, []) or None,
                        fields=dict(fields or {}, picture_id=ids[name]))
        sent.append(file_digest(path))
        progress(i, len(todo))
    history.add_sent(client.base_url, us_id, sent)
    client.complete_upload_set(us_id)
    history.update(client.base_url, us_id, status="envoye")
    return us_id


def set_visibility(client: PanoramaxClient, upload_set_id: str, visibility: str) -> int:
    """Change la visibilite du lot et de ses sequences. Retourne le nombre de sequences."""
    us = client.get_upload_set(upload_set_id)
    client.patch_upload_set(us["id"], visibility=visibility)
    cols = us.get("associated_collections") or []
    for c in cols:
        client.patch_collection(c["id"], visibility=visibility)
    return len(cols)


HIDDEN = "owner-only"


def _pictures(client: PanoramaxClient, collections: List[dict]) -> dict:
    """identifiant de photo -> (sequence, visibilite propre de la photo)."""
    return {f["id"]: (c["id"], (f.get("properties") or {}).get("geovisio:visibility"))
            for c in collections for f in client.collection_items(c["id"])["features"]}


def publish(client: PanoramaxClient, upload_set_id: str, pictures: Optional[List[str]] = None, public: bool = True,
            progress: Callable[[int, int], None] = lambda done, total: None) -> dict:
    """Rend publiques, ou retire du public, des photos d'un lot (`pictures` vide : tout le lot).

    Le serveur ne montre une photo que si elle ET son lot sont publics. Pour n'en publier que certaines, les autres
    sont donc masquees AVANT de publier le lot ; si ce masquage n'est pas confirme, rien n'est publie.
    """
    us = client.get_upload_set(upload_set_id)
    cols = us.get("associated_collections") or []
    everything = _pictures(client, cols)
    if not everything:
        raise ValueError("Aucune photo sur le serveur pour ce lot (traitement en cours ?).")
    chosen = set(pictures) if pictures else set(everything)
    if chosen - set(everything):
        raise ValueError("Photo inconnue dans ce lot : %s" % ", ".join(sorted(chosen - set(everything))[:3]))
    lot_public = us.get("visibility") == "anyone"

    def apply(ids, value):
        for n, pid in enumerate(ids, 1):
            client.patch_item(everything[pid][0], pid, visibility=value)
            progress(n, len(ids))

    if not public:
        if pictures:
            apply(sorted(chosen), HIDDEN)
        else:
            set_visibility(client, us["id"], HIDDEN)
    else:
        if not lot_public and pictures:
            apply(sorted(i for i, (_, v) in everything.items() if i not in chosen and v != HIDDEN), HIDDEN)
            exposed = [i for i, (_, v) in _pictures(client, cols).items() if i not in chosen and v != HIDDEN]
            if exposed:
                raise RuntimeError("Publication annulée : %d photo(s) non choisie(s) n'ont pas pu être masquées."
                                   % len(exposed))
        apply(sorted(i for i in chosen if everything[i][1] not in ("anyone", None)), "anyone")
        if not lot_public:
            set_visibility(client, us["id"], "anyone")
    now = _pictures(client, cols)
    visibility = client.get_upload_set(us["id"]).get("visibility")
    return {"visibility": visibility, "total": len(now),
            "public": sum(1 for _, v in now.values() if v in ("anyone", None)) if visibility == "anyone" else 0,
            "pictures": {i: v or "anyone" for i, (_, v) in now.items()}}


REJECT_DIR = "_flous"
SHARPNESS_CSV = "sharpness.csv"


def filter_folder(folder: str, ratio: float = 0.5, min_score: float = 80.0, window: int = 7, apply: bool = True,
                  progress: Callable[[int, int], None] = lambda d, t: None,
                  should_cancel: Callable[[], bool] = lambda: False,
                  scorer: Optional[Callable[[str], float]] = None) -> dict:
    """Mesure la nettete des JPEG ; ecrit sharpness.csv ; deplace les floues dans `_flous/` si `apply`.

    Retourne {"total": n, "rejected": [(nom, score, raison)]}.
    `scorer(chemin) -> score` : par defaut Pillow ; le plugin QGIS fournit une version QImage + numpy.
    """
    from .sharpness import classify, sharpness_of_file

    scorer = scorer or sharpness_of_file
    files = jpeg_files(folder)
    scores, readable, unreadable = [], [], []
    for i, p in enumerate(files, 1):
        if should_cancel():
            raise Cancelled("Mesure interrompue.")
        try:
            scores.append(scorer(p))
            readable.append(p)
        except (OSError, ValueError, SyntaxError):  # un fichier abime ne doit pas arreter le controle des autres
            unreadable.append(os.path.basename(p))
        progress(i, len(files))
    files = readable
    reasons = classify(scores, min_score=min_score, ratio=ratio, window=window)
    rejected = [(os.path.basename(p), s, r) for p, s, r in zip(files, scores, reasons) if r]
    with open(os.path.join(folder, SHARPNESS_CSV), "w", encoding="utf-8") as f:
        f.write("file;score;verdict\n")
        for p, s, r in zip(files, scores, reasons):
            f.write("%s;%.0f;%s\n" % (os.path.basename(p), s, r or "ok"))
        for name in unreadable:
            f.write("%s;;illisible\n" % name)
    if apply and rejected:
        rdir = os.path.join(folder, REJECT_DIR)
        os.makedirs(rdir, exist_ok=True)
        for name, _, _ in rejected:
            os.replace(os.path.join(folder, name), os.path.join(rdir, name))
        gj = os.path.join(folder, "images.geojson")
        if os.path.exists(gj):
            with open(gj, encoding="utf-8") as f:
                data = json.load(f)
            names = {n for n, _, _ in rejected}
            data["features"] = [x for x in data["features"] if x["properties"].get("file") not in names]
            with open(gj, "w", encoding="utf-8") as f:
                json.dump(data, f)
    return {"total": len(files), "rejected": rejected, "unreadable": unreadable}


# -- trace ------------------------------------------------------------------

RAW_EXTENSIONS = (".360", ".insv")  # deux images par instant (cube ou deux objectifs) : a assembler d'abord
RAW_360 = ("%s : fichier brut 360 (deux images non assemblées), pas encore pris en charge pour l'extraction.\n"
           "Exportez-le d'abord en vidéo 360 à plat (équirectangulaire, MP4) avec le logiciel de la caméra (GoPro Player, "
           "Insta360 Studio), en conservant les données GPS, puis choisissez ce fichier ; si l'export n'à plus de GPS, ajoutez la trace GPX.")


class TrackError(Exception):
    """Aucune trace exploitable pour cette video (message deja explicite)."""


@dataclass
class Resolved:
    points: List[GpsPoint]  # filtres, decales, prets a echantillonner
    raw: List[GpsPoint]  # points bruts de la source retenue
    device: str
    source: str  # "camera" ou "GPX"
    notes: List[str] = field(default_factory=list)
    why: Optional[str] = None  # diagnostic de la trace camera si elle est inutilisable
    make: str = ""  # marque a ecrire dans les images (connue pour les videos GoPro seulement)


NO_TRACK = ("%s : %s\nFournissez la trace du trajet : un fichier GPX (téléphone, montre) ou le FIT de la caméra "
            "(Garmin) : --gpx <fichier>.")


def _no_gps(info) -> str:
    if info.position:
        return ("la vidéo ne porte qu'une position fixe (%.5f, %.5f), pas la trace du trajet." % info.position)
    return "aucune position GPS dans la vidéo."


def resolve_track(video: str, gpx: Optional[str] = None, mode: str = "auto", offset_ms: float = 0.0,
                  start_utc: Optional[str] = None, max_dop: float = 5.0) -> Resolved:
    """Choisit la trace : GPS de la camera, ou GPX en repli (ou a la demande).

    --gps-source auto (defaut) : camera si >= 80 % des points sont valides, sinon GPX s'il est fourni.
    """
    name = os.path.basename(video)
    offset = offset_ms / 1000.0
    if mode == "gpx" and not gpx:
        raise TrackError("Source GPX demandée sans fichier GPX.")
    notes: List[str] = []
    tel, cam_raw, device, duration = None, [], "", None
    try:
        tel = read_telemetry(video)
        cam_raw, device, duration = tel.gps, tel.device, tel.duration
    except TelemetryError:
        video_info = read_video(video)  # CAMM, Insta360, ou seulement l'heure et la duree
        cam_raw, device, duration = video_info.gps, video_info.source, video_info.duration or None
        if not cam_raw and not gpx:
            raise TrackError(NO_TRACK % (name, _no_gps(video_info)))
        if not cam_raw:
            notes.append("aucune trace GPS dans la vidéo -> trace fournie utilisée.")
    make = "GoPro" if tel is not None else ""
    cam_kept = filter_points(shift_time(cam_raw, offset), max_dop=max_dop) if cam_raw else []
    cam_pct = 100.0 * len(cam_kept) / len(cam_raw) if cam_raw else 0.0
    cam_ok = len(cam_kept) >= 2 and cam_pct >= 80.0
    why = diagnose_gps(cam_raw, cam_kept, max_dop) if cam_raw else None
    if tel is not None and not tel.has_gps_stream:
        why = ("La télémétrie existe (%s) mais SANS GPS :\n"
               "  - GPS désactivé dans la caméra ? (Préférences > Régional > GPS)\n"
               "  - fichier retraite après la caméra (export Quik...) ?" % (device or "appareil inconnu"))

    use_gpx = mode == "gpx" or (mode == "auto" and bool(gpx) and not cam_ok)
    if not use_gpx:
        if len(cam_kept) < 2:
            raise TrackError("%s : trace GPS de la caméra inexploitable.\n%s\n"
                             "Vous pouvez fournir une trace de secours : --gpx <fichier.gpx>."
                             % (name, why or "Aucun point valide."))
        if not cam_ok:
            notes.append("ATTENTION : seulement %.0f %% de points GPS valides, trace lacunaire." % cam_pct)
        return Resolved(cam_kept, cam_raw, device, "camera", notes, why, make)

    # -- repli GPX ------------------------------------------------------------
    if mode == "auto" and why:
        notes.append("GPS caméra inutilisable -> trace GPX utilisée.")
    start = None
    if start_utc:
        start = datetime.fromisoformat(start_utc.replace("Z", "+00:00"))
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
    else:
        start = estimate_video_start(cam_raw)
        if start is None and tel is None and video_info.start:
            start = video_info.start
            notes.append("horloge de l'appareil (parfois en heure locale : vérifiez la position des images)")
        if start is None:
            raise TrackError("%s : impossible de déduire l'heure de début de la vidéo.\n"
                             "Indiquez-la avec --start (UTC, ex. 2026-12-03T06:15:00Z)." % name)
        notes.append("début de vidéo déduit de l'horloge de la caméra : %s (précision ~1-2 s ; "
                     "ajustez avec --offset-ms)" % start.strftime("%Y-%m-%d %H:%M:%S UTC"))
    try:
        raw = shift_time(load_gpx(gpx, start), offset)
    except (OSError, ValueError) as e:
        raise TrackError("GPX illisible : %s" % e)
    inside = clip_window(raw, 0.0, duration if duration else float("inf"))
    if len(inside) < 2:
        raise TrackError("%s : la trace GPX ne recouvre pas la vidéo (début déduit : %s). Vérifiez --start."
                         % (name, start.isoformat()))
    kept = densify(filter_points(inside, max_dop=max_dop))
    gaps = [b.t - a.t for a, b in zip(inside, inside[1:])]
    notes.append("trace GPX : %d points dans la vidéo, plus grand trou %.0f s%s"
                 % (len(inside), max(gaps), " (non comble)" if max(gaps) > 5 else ""))
    return Resolved(kept, inside, device, "GPX", notes, why, make)


