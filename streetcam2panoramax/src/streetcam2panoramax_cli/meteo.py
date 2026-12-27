"""Meteo au moment des prises de vue (Open-Meteo, sans cle, usage non commercial).

Une sortie longue est decoupee par heure et par secteur d'environ 10 km. Une valeur identique sur toutes les photos
devient un tag de la sequence ; sinon chaque photo recoit la valeur de l'heure la plus proche.
Tag `weather` = sun|clouds|fog|rain (dictionnaire Panoramax), plus `snow` pour la neige.
"""
from __future__ import annotations

import os
import urllib.parse
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence, Tuple

from .geotag import image_utc, read_image_info
from .panoramax_api import Transport, UrllibTransport

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"  # couvre les 3 derniers mois
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_DAYS = 90
SOURCE = "Open-Meteo.com"
KEYS = ("weather", "temperature", "precipitation")
LABELS = {"sun": "soleil", "clouds": "nuageux", "fog": "brouillard", "rain": "pluie", "snow": "neige"}

Tag = Dict[str, str]


@dataclass
class Shot:
    name: str
    utc: datetime
    lat: float
    lon: float


@dataclass
class Weather:
    sequence: List[Tag] = field(default_factory=list)
    pictures: Dict[str, List[Tag]] = field(default_factory=dict)
    summary: str = ""
    missing: int = 0  # photos sans meteo (position, heure ou donnee absentes)


def condition(code: int) -> str:
    """Code meteo OMM -> valeur du tag `weather`."""
    if code <= 1:
        return "sun"
    if code <= 3:
        return "clouds"
    if code in (45, 48):
        return "fog"
    if 71 <= code <= 77 or code in (85, 86):
        return "snow"
    return "rain"


def read_shot(path: str) -> Optional[Shot]:
    """Position et heure UTC d'une photo (heure GPS en priorite), ou None."""
    from PIL import Image

    def degrees(dms, ref):
        value = float(dms[0]) + float(dms[1]) / 60 + float(dms[2]) / 3600
        return -value if str(ref).upper() in ("S", "W") else value

    try:
        with Image.open(path) as im:
            gps = dict(im.getexif().get_ifd(0x8825))
        lat, lon = degrees(gps[2], gps.get(1, "N")), degrees(gps[4], gps.get(3, "E"))
    except (OSError, KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
        return None
    try:
        h, m, s = (float(v) for v in gps[7])
        utc = datetime.strptime(str(gps[29]).strip("\0 "), "%Y:%m:%d").replace(tzinfo=timezone.utc) + timedelta(
            hours=h, minutes=m, seconds=s)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        utc = image_utc(read_image_info(path), None, 0.0)
    return Shot(os.path.basename(path), utc, lat, lon) if utc else None


def _hour(utc: datetime) -> datetime:
    return (utc + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)


def _fetch(lat: float, lon: float, day: date, transport: Transport, today: date) -> Dict[datetime, Dict[str, str]]:
    url = FORECAST_URL if (today - day).days <= FORECAST_DAYS else ARCHIVE_URL
    query = urllib.parse.urlencode({
        "latitude": "%.2f" % lat, "longitude": "%.2f" % lon, "start_date": day.isoformat(), "end_date": day.isoformat(),
        "hourly": "weather_code,temperature_2m,precipitation", "timezone": "UTC"})
    response = transport.request("GET", url + "?" + query, {"User-Agent": "streetcam2panoramax"}, None, 30.0)
    if response.status != 200:
        raise OSError("service météo : HTTP %s" % response.status)
    hourly = response.json()["hourly"]
    out = {}
    for stamp, code, temp, rain in zip(hourly["time"], hourly["weather_code"], hourly["temperature_2m"],
                                       hourly["precipitation"]):
        values = {}
        if code is not None:
            values["weather"] = condition(int(code))
        if temp is not None:
            values["temperature"] = "%d" % round(temp)
        if rain is not None:
            values["precipitation"] = "%g" % round(rain, 1)
        out[datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)] = values
    return out


def _tags(key: str, value: str) -> List[Tag]:
    tags = [{"key": key, "value": value}]
    if key == "weather":  # qualificatif Panoramax : d'ou vient cette valeur
        tags.append({"key": "source[weather=%s]" % value, "value": SOURCE})
    return tags


def _summary(rows: Sequence[Tuple[datetime, Dict[str, str]]]) -> str:
    """« 9 h à 11 h nuageux, 7 °C ; 12 h pluie, 6 °C » en heure de la machine."""
    spans: List[list] = []
    for hour, values in sorted(rows, key=lambda r: r[0]):
        kind = values.get("weather", "")
        if not spans or spans[-1][2] != kind:
            spans.append([hour, hour, kind, []])
        spans[-1][1] = hour
        if "temperature" in values:
            spans[-1][3].append(int(values["temperature"]))
    parts = []
    for first, last, kind, temps in spans:
        text = "%d h" % first.astimezone().hour
        if last != first:
            text += " à %d h" % last.astimezone().hour
        text += " " + LABELS.get(kind, "temps inconnu")
        if temps:
            low, high = min(temps), max(temps)
            text += ", %d °C" % low if low == high else ", %d à %d °C" % (low, high)
        parts.append(text)
    return " ; ".join(parts)


def observe(files: Sequence[str], transport: Optional[Transport] = None, today: Optional[date] = None) -> Weather:
    """Interroge le service pour les photos `files`. Leve OSError ou ValueError si le service ne repond pas."""
    transport = transport or UrllibTransport()
    today = today or datetime.now(timezone.utc).date()
    cache: Dict[tuple, Dict[datetime, Dict[str, str]]] = {}
    found: Dict[str, Dict[str, str]] = {}
    rows = []
    for path in files:
        shot = read_shot(path)
        if shot is None:
            continue
        hour = _hour(shot.utc)
        cell = (round(shot.lat, 1), round(shot.lon, 1), hour.date())
        if cell not in cache:
            try:
                cache[cell] = _fetch(shot.lat, shot.lon, hour.date(), transport, today)
            except (KeyError, TypeError) as e:
                raise ValueError("réponse météo illisible (%s)" % e)
        values = cache[cell].get(hour)
        if values:
            found[shot.name] = values
            rows.append((hour, values))
    result = Weather(missing=len(files) - len(found), summary=_summary(rows))
    for key in KEYS:
        values = {v.get(key) for v in found.values()}
        if len(values) == 1 and None not in values and not result.missing:
            result.sequence += _tags(key, values.pop())
        else:
            for name, v in found.items():
                if key in v:
                    result.pictures.setdefault(name, []).extend(_tags(key, v[key]))
    return result


def _without(tags: Sequence[Tag], keys) -> List[Tag]:
    return [t for t in tags
            if t["key"] not in keys and not any(t["key"].startswith("source[%s=" % k) for k in keys)]


def merge(weather: Weather, sequence: Sequence[Tag], pictures: Dict[str, dict]) -> Tuple[List[Tag], Dict[str, list]]:
    """Ce qui a ete saisi a la main l'emporte. Retourne (tags de la sequence, tags meteo a ajouter par photo)."""
    typed = {t["key"] for t in sequence}
    out = list(sequence) + _without(weather.sequence, typed)
    extra = {}
    for name, tags in weather.pictures.items():
        own = {t["key"] for t in (pictures.get(name) or {}).get("semantics") or []}
        kept = _without(tags, typed | own)
        if kept:
            extra[name] = kept
    return out, extra
