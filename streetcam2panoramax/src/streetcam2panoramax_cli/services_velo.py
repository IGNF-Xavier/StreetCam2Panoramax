"""Connecteurs vers des calculateurs d'itineraire velo exterieurs (compte et cle necessaires).

Un connecteur recoit des points (longitude, latitude) a relier dans l'ordre et rend la ligne du trajet.
La cle est celle de l'utilisateur ; elle n'est envoyee qu'au service concerne.
"""
from __future__ import annotations

import json
from typing import List, Optional, Tuple
from urllib.parse import urlencode

from .panoramax_api import USER_AGENT, ApiError, Transport, UrllibTransport

Point = Tuple[float, float]  # (longitude, latitude)


def decode_polyline(text: str, precision: int = 6) -> List[Point]:
    """Ligne encodee (format polyline) -> [(longitude, latitude)]."""
    values, value, shift = [], 0, 0
    for char in text:
        b = ord(char) - 63
        value |= (b & 0x1F) << shift
        shift += 5
        if b < 0x20:
            values.append(~(value >> 1) if value & 1 else value >> 1)
            value = shift = 0
    lat = lon = 0
    out = []
    for i in range(0, len(values) - 1, 2):
        lat += values[i]
        lon += values[i + 1]
        out.append((lon / 10 ** precision, lat / 10 ** precision))
    return out


class Service:
    key = ""
    label = ""
    max_via = 0  # points de passage possibles entre le depart et l'arrivee
    signup = ""  # ou obtenir une cle

    def __init__(self, api_key: str, transport: Optional[Transport] = None):
        if not api_key:
            raise ValueError("Clé %s manquante : menu de l'extension, « Clés des services vélo »." % self.label)
        self.api_key = api_key
        self.transport = transport or UrllibTransport()

    def _call(self, method, url, headers, body=None):
        r = self.transport.request(method, url, dict(headers, **{"User-Agent": USER_AGENT}), body, 60.0)
        if r.status in (401, 403):
            raise ApiError(r.status, "%s refuse la clé" % self.label)
        if r.status == 429:
            raise ApiError(r.status, "%s : quota dépassé" % self.label)
        if r.status != 200:
            raise ApiError(r.status, "%s : %s" % (self.label, r.body[:200].decode("utf-8", "replace")))
        return r.json()

    def route(self, points: List[Point]) -> List[Point]:
        raise NotImplementedError


class Geovelo(Service):
    key, label, max_via = "geovelo", "Geovelo", 8
    signup = "https://developers.geovelo.app/api-itineraire/"
    URL = "https://backend.geovelo.fr/api/v2/computedroutes?geometry=true&single_result=true"

    def route(self, points):
        body = {"waypoints": [{"latitude": lat, "longitude": lon, "title": "Point %d" % (i + 1)}
                              for i, (lon, lat) in enumerate(points)],
                "bikeDetails": {"profile": "MEDIAN", "bikeType": "TRADITIONAL"}}
        data = self._call("POST", self.URL, {"Api-Key": self.api_key, "Content-Type": "application/json"},
                          json.dumps(body).encode("utf-8"))
        if not data:
            raise ValueError("Geovelo ne propose aucun trajet.")
        line: List[Point] = []
        for section in data[0].get("sections", []):
            part = decode_polyline(section.get("geometry") or "")
            line += part[1:] if line and part and part[0] == line[-1] else part
        if len(line) < 2:
            raise ValueError("Geovelo n'a pas renvoyé de tracé.")
        return line


class GraphHopper(Service):
    key, label, max_via = "graphhopper", "GraphHopper", 3  # 5 points par trajet dans l'offre gratuite
    signup = "https://graphhopper.com/dashboard/signup"
    URL = "https://graphhopper.com/api/1/route"

    def route(self, points):
        query = [("point", "%.6f,%.6f" % (lat, lon)) for lon, lat in points]
        query += [("profile", "bike"), ("points_encoded", "false"), ("instructions", "false"), ("key", self.api_key)]
        data = self._call("GET", self.URL + "?" + urlencode(query), {"Accept": "application/json"})
        paths = data.get("paths") or []
        if not paths:
            raise ValueError("GraphHopper ne propose aucun trajet.")
        return [(c[0], c[1]) for c in paths[0]["points"]["coordinates"]]


SERVICES = {s.key: s for s in (Geovelo, GraphHopper)}
