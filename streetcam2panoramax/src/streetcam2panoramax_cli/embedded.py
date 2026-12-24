"""Positions GPS des videos hors GoPro. Python pur.

- piste `camm` (Camera Motion Metadata, specification Google Street View), paquets 5 et 6 ;
- enregistrement GPS du bloc ajoute en fin de fichier par Insta360 (.insv, .mp4) ;
- heure de debut, duree et position fixe declarees par le fichier (pour caler une trace GPX ou FIT).
"""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import BinaryIO, List, Optional, Tuple

from .gpmf import _boxes, _child, _sample_layout
from .track import GpsPoint

INSTA360_MAGIC = b"8db42d694ccc418790edff439fe026bf"
MP4_EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)
GPS_EPOCH = datetime(1980, 1, 6, tzinfo=timezone.utc)
LEAP_SECONDS = 18  # ecart temps GPS / UTC depuis 2017


@dataclass
class VideoInfo:
    start: Optional[datetime] = None  # horloge de l'appareil (souvent UTC, parfois heure locale)
    duration: float = 0.0
    position: Optional[Tuple[float, float]] = None  # position fixe (une seule pour toute la video)
    source: str = ""  # "CAMM", "Insta360" ou vide
    gps: List[GpsPoint] = field(default_factory=list)


def read_video(path: str) -> VideoInfo:
    """Lit ce qu'un fichier video dit de lui-meme. Un fichier illisible donne un resultat vide."""
    info = VideoInfo()
    try:
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            for typ, s, e in _boxes(f, 0, size):
                if typ == "moov":
                    _moov(f, (s, e), info)
                    break
            if not info.gps:
                _insta360(f, size, info)
    except (OSError, struct.error, TypeError, ValueError, IndexError, OverflowError):
        pass
    return info


def _moov(f: BinaryIO, moov, info: VideoInfo) -> None:
    mvhd = _child(f, moov, "mvhd")
    if mvhd:
        f.seek(mvhd[0])
        if f.read(4)[0] == 1:
            created, _, scale, length = struct.unpack(">QQIQ", f.read(28))
        else:
            created, _, scale, length = struct.unpack(">IIII", f.read(16))
        if created:
            info.start = MP4_EPOCH + timedelta(seconds=created)
        info.duration = length / scale if scale else 0.0
    udta = _child(f, moov, "udta")
    xyz = _child(f, udta, "\xa9xyz") if udta else None
    if xyz:
        f.seek(xyz[0])
        m = re.search(rb"([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)", f.read(min(xyz[1] - xyz[0], 64)))
        if m and (float(m.group(1)), float(m.group(2))) != (0.0, 0.0):
            info.position = (float(m.group(1)), float(m.group(2)))
    for typ, s, e in list(_boxes(f, *moov)):
        if typ == "trak":
            _camm(f, (s, e), info)


def _camm(f: BinaryIO, trak, info: VideoInfo) -> None:
    mdia = _child(f, trak, "mdia")
    minf = _child(f, mdia, "minf") if mdia else None
    stbl = _child(f, minf, "stbl") if minf else None
    stsd = _child(f, stbl, "stsd") if stbl else None
    if not stsd:
        return
    f.seek(stsd[0] + 12)
    if f.read(4) != b"camm":
        return
    mdhd = _child(f, mdia, "mdhd")
    f.seek(mdhd[0])
    version = f.read(1)[0]
    f.seek(mdhd[0] + (20 if version == 1 else 12))
    timescale = struct.unpack(">I", f.read(4))[0]
    offsets, sizes, durations = _sample_layout(f, stbl)
    t = 0.0
    for off, size, dur in zip(offsets, sizes, durations):
        f.seek(off)
        data = f.read(size)
        kind = struct.unpack("<H", data[2:4])[0] if len(data) >= 4 else -1
        if kind == 5 and len(data) >= 28:
            lat, lon, alt = struct.unpack("<ddd", data[4:28])
            utc = (info.start or MP4_EPOCH) + timedelta(seconds=t)
            info.gps.append(GpsPoint(t=t, utc=utc, lat=lat, lon=lon, alt=alt))
        elif kind == 6 and len(data) >= 60:
            when, fix, lat, lon, alt, _, _, ve, vn, _, _ = struct.unpack("<diddfffffff", data[4:60])
            utc = GPS_EPOCH + timedelta(seconds=when - LEAP_SECONDS)
            info.gps.append(GpsPoint(t=t, utc=utc, lat=lat, lon=lon, alt=alt, fix=fix,
                                     speed=(ve * ve + vn * vn) ** 0.5))
        t += dur / timescale
    if info.gps:
        info.source = "CAMM"


def _insta360_record(f: BinaryIO, size: int) -> bytes:
    """Contenu de l'enregistrement GPS (id 7) du bloc de fin de fichier, ou vide."""
    f.seek(size - 72)
    footer = f.read(72)
    if footer[40:] != INSTA360_MAGIC:
        return b""
    extra = struct.unpack("<I", footer[32:36])[0]
    if not 72 <= extra <= size:
        return b""
    off, seen = 78, 0
    while off <= extra and seen < 200:  # chaque enregistrement est suivi de : format, id, taille
        f.seek(size - off)
        _, rid, length = struct.unpack("<BBI", f.read(6))
        if length <= 0 or off + length > extra:
            break
        f.seek(size - off - length)
        if rid == 7:
            return f.read(length)
        if rid == 0:  # table des enregistrements (versions recentes) : id, format, taille, position
            table = f.read(length)
            for i in range(0, len(table) - 9, 10):
                entry, _, n, pos = struct.unpack("<BBII", table[i:i + 10])
                if entry == 7 and n and n <= extra:
                    f.seek(size - extra + pos)
                    return f.read(n)
        off += length + 6
        seen += 1
    return b""


def _insta360(f: BinaryIO, size: int, info: VideoInfo) -> None:
    if size < 78:
        return
    data = _insta360_record(f, size)
    rows = []
    for i in range(0, len(data) - 52, 53):
        sec, ms, fix, lat, ns, lon, ew, speed, _, alt = struct.unpack("<QHcdcdcddd", data[i:i + 53])
        if fix != b"A":
            continue
        try:
            utc = datetime.fromtimestamp(sec + ms / 1000.0, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            continue
        rows.append((utc, -abs(lat) if ns == b"S" else lat, -abs(lon) if ew == b"W" else lon, alt, speed))
    if not rows:
        return
    start = info.start or rows[0][0]
    gap = (rows[0][0] - start).total_seconds()
    if not -120.0 <= gap <= max(info.duration, 0.0) + 120.0:
        # horloge du fichier en heure locale : on retire un nombre entier de quarts d'heure
        start += timedelta(seconds=round(gap / 900.0) * 900)
    info.source = "Insta360"
    info.gps = [GpsPoint(t=(u - start).total_seconds(), utc=u, lat=la, lon=lo, alt=al, speed=sp, fix=3)
                for u, la, lo, al, sp in rows]
