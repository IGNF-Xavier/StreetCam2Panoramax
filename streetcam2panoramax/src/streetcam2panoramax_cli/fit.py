"""Lecture des positions d'un fichier FIT (journal GPS des cameras Garmin VIRB, montres, compteurs). Python pur."""
from __future__ import annotations

import struct
from datetime import datetime, timedelta, timezone
from typing import Dict, List

from .track import GpsPoint

FIT_EPOCH = datetime(1989, 12, 31, tzinfo=timezone.utc)
SEMICIRCLE = 180.0 / 2 ** 31
INVALID = 0x7FFFFFFF
RECORD, GPS_METADATA, TIMESTAMP_CORRELATION = 20, 160, 162
TIMESTAMP = 253
FORMATS = {1: "B", 2: "H", 4: "I", 8: "Q"}


def _messages(data: bytes):
    """(numero de message, {numero de champ: entier non signe}) pour chaque message de donnees."""
    if len(data) < 12 or data[8:12] != b".FIT":
        raise ValueError("ce n'est pas un fichier FIT")
    pos = data[0]
    end = min(len(data), pos + struct.unpack("<I", data[4:8])[0])
    definitions: Dict[int, tuple] = {}
    last = 0
    while pos < end:
        header = data[pos]
        pos += 1
        compressed = header & 0x80
        if not compressed and header & 0x40:  # definition
            order = ">" if data[pos + 1] else "<"
            number = struct.unpack(order + "H", data[pos + 2:pos + 4])[0]
            count = data[pos + 4]
            pos += 5
            fields = [(data[pos + 3 * i], data[pos + 3 * i + 1]) for i in range(count)]
            pos += 3 * count
            extra = 0
            if header & 0x20:  # champs developpeur : sautes
                n = data[pos]
                extra = sum(data[pos + 2 + 3 * i] for i in range(n))
                pos += 1 + 3 * n
            definitions[header & 0x0F] = (order, number, fields, extra)
            continue
        local = (header >> 5) & 0x03 if compressed else header & 0x0F
        if local not in definitions:
            raise ValueError("fichier FIT incohérent")
        order, number, fields, extra = definitions[local]
        values = {}
        for num, size in fields:
            if size in FORMATS:
                values[num] = struct.unpack(order + FORMATS[size], data[pos:pos + size])[0]
            pos += size
        pos += extra
        if compressed:
            stamp = (last & ~0x1F) + (header & 0x1F)
            values[TIMESTAMP] = stamp + (32 if stamp < last else 0)
        if values.get(TIMESTAMP) not in (None, 0xFFFFFFFF):
            last = values[TIMESTAMP]
        yield number, values


def _signed(value: int) -> int:
    return value - 2 ** 32 if value >= 2 ** 31 else value


def read_fit(path: str) -> List[GpsPoint]:
    """Points horodates en UTC (t = 0, a caler ensuite sur la video). Leve ValueError si illisible."""
    with open(path, "rb") as f:
        data = f.read()
    records, metadata, shift = [], [], 0
    try:
        for number, v in _messages(data):
            if number == TIMESTAMP_CORRELATION and TIMESTAMP in v and 1 in v:
                shift = v[TIMESTAMP] - v[1]  # horloge interne -> UTC
            elif number == RECORD:
                records.append((v, 0.0, v.get(0), v.get(1), v.get(6)))
            elif number == GPS_METADATA:  # 10 Hz sur les VIRB
                metadata.append((v, v.get(0, 0) / 1000.0, v.get(1), v.get(2), v.get(4)))
    except (IndexError, struct.error):
        raise ValueError("fichier FIT tronque")
    points = []
    for v, fraction, lat, lon, speed in metadata or records:
        stamp = v.get(TIMESTAMP)
        if stamp in (None, 0xFFFFFFFF) or lat in (None, INVALID) or lon in (None, INVALID):
            continue
        if stamp < 0x10000000:  # temps depuis l'allumage, pas une date
            stamp += shift
        if stamp < 0x10000000:
            continue
        valid_speed = speed is not None and speed not in (0xFFFF, 0xFFFFFFFF)
        points.append(GpsPoint(t=0.0, utc=FIT_EPOCH + timedelta(seconds=stamp + fraction),
                               lat=_signed(lat) * SEMICIRCLE, lon=_signed(lon) * SEMICIRCLE,
                               speed=speed / 1000.0 if valid_speed else None, fix=3))
    return points
