"""Lieu saisi en texte (adresse, lieu, commune) -> coordonnees.

Geoplateforme d'abord ; Nominatim (OpenStreetMap) en secours, au moment du calcul seulement
(ses conditions d'usage interdisent les suggestions pendant la frappe).
"""
from __future__ import annotations

import re
from typing import List, NamedTuple, Optional, Tuple
from urllib.parse import urlencode

from .panoramax_api import USER_AGENT, Transport, UrllibTransport

SEARCH_URL = "https://data.geopf.fr/geocodage/search"
COMPLETION_URL = "https://data.geopf.fr/geocodage/completion/"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
MIN_SCORE = 0.5  # en dessous, la Geoplateforme n'a pas vraiment trouve : on demande a Nominatim

_CHOSEN = re.compile(r"^(.*?)\s*@\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class Place(NamedTuple):
    label: str
    lon: float
    lat: float
    source: str


def encode(label: str, lon: float, lat: float) -> str:
    """Suggestion choisie : le texte garde ses coordonnees, rien n'est a rechercher de nouveau."""
    return "%s @%.6f,%.6f" % (label, lon, lat)


def completion_url(text: str, near: Optional[Tuple[float, float]] = None, limit: int = 8) -> str:
    query = {"text": text, "type": "StreetAddress,PositionOfInterest", "maximumResponses": limit}
    if near:
        query["lonlat"] = "%.5f,%.5f" % near
    return COMPLETION_URL + "?" + urlencode(query)


def suggestions(data: dict) -> List[Place]:
    out, seen = [], set()
    for r in data.get("results", []):
        label = r.get("fulltext") or ""
        if r.get("kind") and r.get("country") == "PositionOfInterest":
            label += " (%s)" % r["kind"]
        if label and label not in seen:
            seen.add(label)
            out.append(Place(label, float(r["x"]), float(r["y"]), "Géoplateforme"))
    return out


def _get(transport: Transport, url: str) -> object:
    r = transport.request("GET", url, {"User-Agent": USER_AGENT, "Accept": "application/json"}, None, 30.0)
    if r.status != 200:
        raise ValueError("Géocodage indisponible (%d)" % r.status)
    return r.json()


def resolve(text: str, near: Optional[Tuple[float, float]] = None, transport: Optional[Transport] = None) -> Place:
    chosen = _CHOSEN.match(text)
    if chosen:
        return Place(chosen.group(1), float(chosen.group(2)), float(chosen.group(3)), "choisi")
    transport = transport or UrllibTransport()
    query = {"q": text, "index": "address,poi", "limit": 1}
    if near:
        query["lon"], query["lat"] = "%.5f" % near[0], "%.5f" % near[1]
    weak = None
    features = _get(transport, SEARCH_URL + "?" + urlencode(query)).get("features") or []
    if features:
        p = features[0]["properties"]
        label = p.get("label") or p.get("toponym") or text
        if not p.get("label") and p.get("city"):
            label += ", " + p["city"][0]
        lon, lat = features[0]["geometry"]["coordinates"][:2]
        weak = Place(label, lon, lat, "Géoplateforme")
        if p.get("score", 0) >= MIN_SCORE:
            return weak
    found = _get(transport, NOMINATIM_URL + "?" + urlencode({"q": text, "format": "jsonv2", "limit": 1}))
    if found:
        return Place(found[0]["display_name"], float(found[0]["lon"]), float(found[0]["lat"]),
                     "Nominatim, © OpenStreetMap contributors")
    if weak:
        return weak
    raise ValueError("Lieu introuvable : « %s ». Précisez la commune, ou désignez le point sur la carte." % text)
