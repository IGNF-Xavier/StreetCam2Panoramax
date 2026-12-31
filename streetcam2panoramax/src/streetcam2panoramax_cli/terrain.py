"""Altitude du sol : le service altimetrique de la Geoplateforme (contrat, § 8.1).

LiDAR HD d'abord, RGE ALTI sinon, et un seul modele pour tout un profil quand c'est possible : deux modeles
melanges creent une marche. Ce qui a repondu est garde, pour qu'une visee confirmee ne redemande rien.
"""
from __future__ import annotations

import json
from typing import List, Optional, Sequence

from .panoramax_api import Transport, UrllibTransport

SERVICE_URL = "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json"
MODELS = ("ign_lidar_hd_mnt_mono_wld", "ign_rge_alti_wld")
NO_DATA = -1000.0  # et en dessous : hors de l'emprise du modele
CHUNK = 100
TIMEOUT_S = 6.0
_KEPT: dict = {}


def altitudes(points: Sequence[tuple], transport: Optional[Transport] = None) -> List[Optional[float]]:
    """Altitude de chaque (lon, lat), None la ou aucun modele ne la donne ou si le service ne repond pas."""
    key = tuple((round(lon, 7), round(lat, 7)) for lon, lat in points)
    if key in _KEPT:
        return list(_KEPT[key])
    merged: List[Optional[float]] = [None] * len(key)
    for model in MODELS:
        found = _query(model, key, transport or UrllibTransport())
        if found is None:
            continue
        if None not in found:
            merged = found
            break
        merged = [a if a is not None else b for a, b in zip(merged, found)]
    if any(a is not None for a in merged):  # un echec se redemande
        if len(_KEPT) > 500:
            _KEPT.clear()
        _KEPT[key] = list(merged)
    return merged


def _query(model: str, points: tuple, transport: Transport) -> Optional[List[Optional[float]]]:
    out: List[Optional[float]] = []
    for start in range(0, len(points), CHUNK):
        chunk = points[start:start + CHUNK]
        url = "%s?resource=%s&zonly=true&delimiter=|&lon=%s&lat=%s" % (
            SERVICE_URL, model, "|".join("%.7f" % p[0] for p in chunk), "|".join("%.7f" % p[1] for p in chunk))
        try:
            response = transport.request("GET", url, {"User-Agent": "streetcam2panoramax"}, None, TIMEOUT_S)
            values = response.json()["elevations"] if response.status == 200 else None
            if values is None or len(values) != len(chunk):
                return None
            out += [None if float(v) <= NO_DATA else float(v) for v in values]
        except (OSError, ValueError, KeyError, TypeError):
            return None
    return out
