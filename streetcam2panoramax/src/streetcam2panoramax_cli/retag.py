"""Modifier les tags d'une campagne deja envoyee, publiee ou non, meme envoyee sans cet outil.

`wanted` decrit l'etat voulu, cle par cle : {cle: [valeurs]} ; une liste vide retire la cle. Les cles absentes
ne sont pas touchees. Seules les differences sont envoyees au serveur.
"""
from __future__ import annotations

import json
import os
from collections import Counter
from typing import Callable, Dict, List, Optional, Sequence

from . import attitude, calibration, capture, lens
from .geometry import calibration_tags
from .panoramax_api import ApiError, PanoramaxClient

Wanted = Dict[str, List[str]]


def sequences(client: PanoramaxClient, ident: str) -> List[str]:
    """Sequences d'un lot ; l'identifiant peut aussi etre directement celui d'une sequence."""
    try:
        return [c["id"] for c in client.get_upload_set(ident).get("associated_collections") or []] or [ident]
    except ApiError as e:
        if e.status != 404:
            raise
        return [ident]


def as_wanted(tags: Sequence[dict] = (), remove: Sequence[str] = ()) -> Wanted:
    out: Wanted = {key: [] for key in remove}
    for tag in tags:
        out.setdefault(tag["key"], []).append(tag["value"])
    return out


def changes(current: Sequence[dict], wanted: Wanted) -> List[dict]:
    """Les actions a envoyer pour passer des tags `current` a l'etat voulu.

    Les tags du contrat peuvent avoir ete corriges par Panoramax2Vector, avec un prefixe d'origine ou des champs
    dans un autre ordre : ils se comparent par leur cle sans prefixe et par leur contenu, comme le serveur, qui
    refuse d'ajouter une valeur deja la.
    """
    out = []
    for key, values in wanted.items():
        shared = key in calibration_tags.KEYS
        have = [t for t in current or [] if (t["key"].rsplit("|", 1)[-1] if shared else t["key"]) == key]
        missing = list(values)
        deleted = []
        for tag in have:
            same = next((v for v in missing if _same(v, tag["value"], shared)), None)
            if same is None:
                deleted.append({"key": tag["key"], "value": tag["value"], "action": "delete"})
            else:
                missing.remove(same)
        out += deleted + [{"key": key, "value": v, "action": "add"} for v in missing]
    return out


def _same(first: str, second: str, shared: bool) -> bool:
    if first == second:
        return True
    if not shared:
        return False
    try:
        return json.loads(first) == json.loads(second)
    except ValueError:
        return False


def pictures(client: PanoramaxClient, ident: str) -> List[dict]:
    """Les photos du serveur : identifiants, nom d'origine, appareil, tags."""
    out = []
    for cid in sequences(client, ident):
        for f in client.collection_items(cid)["features"]:
            props = f.get("properties") or {}
            optics = props.get("pers:interior_orientation") or {}
            size = list(optics.get("sensor_array_dimensions") or [0, 0])
            out.append({"collection": cid, "id": f["id"], "name": props.get("original_file:name") or f["id"],
                        "make": optics.get("camera_manufacturer") or "", "model": optics.get("camera_model") or "",
                        "size": size, "semantics": props.get("semantics") or []})
    return out


def device(found: Sequence[dict]) -> Optional[dict]:
    """L'appareil le plus frequent de la campagne (marque, modele, taille), pour proposer un objectif."""
    count = Counter((p["make"], p["model"], tuple(p["size"])) for p in found if p["size"][0])
    if not count:
        return None
    make, model, size = count.most_common(1)[0][0]
    return {"make": make, "model": model, "width": size[0], "height": size[1]}


def lens_wanted(camera: dict) -> Wanted:
    """Le tag d'un objectif ; l'autre forme de modele est retiree, les deux ne se cumulent pas."""
    why = lens.refusal(camera)
    if why:
        raise ValueError("Objectif refusé : %s" % why)
    key, other = (lens.WARP_TAG, lens.TAG) if "camera" in camera else (lens.TAG, lens.WARP_TAG)
    return {key: [json.dumps(camera, ensure_ascii=False, separators=(",", ":"))], other: []}


def height_wanted(meters: float) -> Wanted:
    low, high = calibration.HEIGHT_RANGE
    if not low <= meters <= high:
        raise ValueError("Hauteur de caméra hors limites (%s à %s m)." % (low, high))
    content = {"v": 1, "m": round(float(meters), 2), "methode": "ruban", "statut": "saisie"}
    return {calibration.HEIGHT: [json.dumps(content, ensure_ascii=False, separators=(",", ":"))]}


def from_folder(folder: str, names: Sequence[str], ids: Optional[Dict[str, str]] = None) -> Dict[str, Wanted]:
    """Calage, inclinaison, objectif et reglages de la video lus dans le dossier, par nom de photo.

    `ids` : {nom: identifiant sur le serveur}, pour que les reperes designent leur photo.
    """
    files = [p for p in (os.path.join(folder, n) for n in names) if os.path.isfile(p)]
    out: Dict[str, Wanted] = {}
    for source in (lens.tags(files), attitude.tags(files), calibration.tags(files, ids), capture.tags(files, folder)):
        for name, tags in source.items():
            out.setdefault(name, {}).update(as_wanted(tags))
    return out


def plan(found: Sequence[dict], common: Wanted, by_name: Optional[Dict[str, Wanted]] = None,
         only: Sequence[str] = (), camera: Optional[dict] = None) -> List[tuple]:
    """[(photo, actions)] pour les photos qui changent. `common` l'emporte sur ce que dit le dossier."""
    chosen, todo = set(only), []
    for picture in found:
        if chosen and picture["name"] not in chosen and picture["id"] not in chosen:
            continue
        wanted = dict((by_name or {}).get(picture["name"], {}))
        if camera and picture["size"][0] and lens.fits(camera, *picture["size"]):
            wanted.update(lens_wanted(camera))
        wanted.update(common)
        actions = changes(picture["semantics"], wanted)
        if actions:
            todo.append((picture, actions))
    return todo


def apply(client: PanoramaxClient, todo: Sequence[tuple], progress: Callable[[int, int], None] = lambda d, t: None,
          should_cancel: Callable[[], bool] = lambda: False) -> int:
    done = 0
    for picture, actions in todo:
        if should_cancel():
            break
        client.patch_item(picture["collection"], picture["id"], semantics=actions)
        done += 1
        progress(done, len(todo))
    return done


def campaign_tags(client: PanoramaxClient, ident: str) -> List[dict]:
    cols = sequences(client, ident)
    return client.get_collection(cols[0]).get("semantics") or [] if cols else []


def campaign(client: PanoramaxClient, ident: str, wanted: Wanted, dry_run: bool = False) -> int:
    """Met les tags de campagne a l'etat voulu. Retourne le nombre d'actions."""
    total = 0
    for cid in sequences(client, ident):
        actions = changes(client.get_collection(cid).get("semantics") or [], wanted)
        total += len(actions)
        if actions and not dry_run:
            client.patch_collection(cid, semantics=actions)
    return total
