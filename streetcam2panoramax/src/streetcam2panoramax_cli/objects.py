"""Les objets des photos vus comme une liste a relire : famille, type, etat, comptes et navigation.

Familles et types viennent des listes de l'utilisateur (`catalog.CATALOG`). Un tag d'objet contenant « * » est un motif
de classement (ex. traffic_sign=FR:B*). Sans dependance a QGIS.
"""
from __future__ import annotations

from fnmatch import fnmatchcase
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from . import catalog
from .geometry import calibration_tags
from .review import is_qualifier

OTHER = "Autres"
TODO, DONE, MINE = "a relire", "confirme", "saisie"


def _plain(semantics: Iterable[dict]) -> List[Tuple[str, str]]:
    """(cle OSM sans prefixe, valeur), sans les qualificatifs de detection."""
    return [(t["key"].split("|", 1)[-1], t["value"]) for t in semantics if not is_qualifier(t["key"])]


def classify(semantics: Sequence[dict]) -> Tuple[str, str]:
    """(famille, type) : tag exact, puis motif le plus precis, puis famille de la meme cle, sinon « Autres »."""
    pairs = _plain(semantics)
    bases = [(family, name, tuple(spec[0].split("=", 1)))
             for family, names in catalog.CATALOG.items() for name, spec in names.items()]
    for family, name, base in bases:
        if base in pairs:
            return family, name
    for family, name, (key, pattern) in sorted(bases, key=lambda b: -len(b[2][1])):
        if "*" in pattern and any(k == key and fnmatchcase(v, pattern) for k, v in pairs):
            return family, name
    for key, value in pairs:
        for family, _, base in bases:
            if base[0] == key:
                return family, value
    return OTHER, "%s=%s" % pairs[0] if pairs else "sans tag"


def from_server(found: Sequence[dict], seen: Iterable[str]) -> List[dict]:
    """Objets de `review.server_objects`, completes de leur famille, type et etat."""
    seen = set(seen)
    out = []
    for o in found:
        family, kind = classify(o["semantics"])
        state = DONE if o["annotation"] in seen else TODO if o["source"] == "auto" else MINE
        out.append(dict(o, uid=o["annotation"], family=family, kind=kind, state=state))
    return out


def from_folder(data: dict) -> List[dict]:
    """Cadres saisis avant envoi (`tags.load`) sous la meme forme."""
    out = []
    for name in sorted(data):
        for i, a in enumerate(data[name].get("annotations") or []):
            if calibration_tags.annotation_role(a):
                continue
            family, kind = classify(a["semantics"])
            out.append({"uid": "%s#%d" % (name, i), "file": name, "index": i, "box": list(a["shape"]),
                        "semantics": a["semantics"], "family": family, "kind": kind, "state": MINE,
                        "confidence": None})
    return out


def select(items: Sequence[dict], families: Optional[Iterable[str]] = None, kind: Optional[Tuple[str, str]] = None,
           state: Optional[str] = None) -> List[dict]:
    """Objets des familles suivies (None : toutes), du type et de l'etat demandes."""
    wanted = None if families is None else set(families)
    return [o for o in items
            if (wanted is None or o["family"] in wanted)
            and (kind is None or (o["family"], o["kind"]) == kind)
            and (state is None or o["state"] == state)]


def counts(items: Sequence[dict]) -> Dict[str, Dict[str, List[int]]]:
    """{famille: {type: [total, a relire]}}, familles dans l'ordre des listes de l'utilisateur."""
    out: Dict[str, Dict[str, List[int]]] = {}
    for o in items:
        c = out.setdefault(o["family"], {}).setdefault(o["kind"], [0, 0])
        c[0] += 1
        c[1] += o["state"] == TODO
    order = {f: i for i, f in enumerate(catalog.CATALOG)}
    return {f: out[f] for f in sorted(out, key=lambda f: (order.get(f, len(order)), f))}


def ordered(items: Sequence[dict], names: Sequence[str]) -> List[dict]:
    """Objets dans l'ordre des photos puis de gauche a droite."""
    rank = {n: i for i, n in enumerate(names)}
    return sorted((o for o in items if o["file"] in rank), key=lambda o: (rank[o["file"]], o["box"][:2], o["uid"]))


def following(items: Sequence[dict], names: Sequence[str], name: str, uid: str = "") -> Optional[dict]:
    """Objet suivant dans l'ordre des photos, apres (name, uid) ; reprend au debut."""
    found = ordered(items, names)
    if not found:
        return None
    for i, o in enumerate(found):
        if o["uid"] == uid:
            return found[(i + 1) % len(found)]
    rank = {n: i for i, n in enumerate(names)}
    return next((o for o in found if rank[o["file"]] >= rank.get(name, 0)), found[0])


def density(items: Sequence[dict], names: Sequence[str], buckets: int) -> List[float]:
    """Part des objets a relire par tranche de photos, rapportee a la tranche la plus chargee (0 a 1)."""
    if not names or buckets < 1:
        return []
    buckets = min(buckets, len(names))
    rank = {n: i for i, n in enumerate(names)}
    total = [0] * buckets
    for o in items:
        if o["state"] == TODO and o["file"] in rank:
            total[rank[o["file"]] * buckets // len(names)] += 1
    top = max(total) or 1
    return [n / top for n in total]


# -- avancement photo par photo ------------------------------------------------
# Deux suivis distincts : la verification des detections automatiques, et la saisie manuelle.
TO_CHECK, CHECKED, NO_DETECTION = "a verifier", "verifiee", "sans detection"
ENTERED, NOTHING, NOT_ENTERED = "saisie", "rien a saisir", "pas saisie"


def photo_status(names: Sequence[str], items: Sequence[dict], tagged: Iterable[str] = (),
                 checked: Iterable[str] = (), nothing: Iterable[str] = ()) -> Dict[str, Tuple[str, str]]:
    """{photo: (verification, saisie)}.

    `tagged` : photos portant des tags de photo entiere ; `checked` : photos declarees verifiees (utile quand le serveur
    n'y a rien detecte) ; `nothing` : photos ou l'utilisateur ne saisira volontairement rien.
    """
    todo, detected, entered = set(), set(), set(tagged)
    for o in items:
        if o["state"] == MINE:
            entered.add(o["file"])
        else:
            detected.add(o["file"])
            if o["state"] == TODO:
                todo.add(o["file"])
    checked, nothing = set(checked), set(nothing)
    out = {}
    for name in names:
        check = TO_CHECK if name in todo else CHECKED if name in detected or name in checked else NO_DETECTION
        entry = ENTERED if name in entered else NOTHING if name in nothing else NOT_ENTERED
        out[name] = (check, entry)
    return out
