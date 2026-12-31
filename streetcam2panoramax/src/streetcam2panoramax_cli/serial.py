"""Retrait du numero de serie du boitier d'un JPEG, avant qu'il soit ecrit ou envoye. Python pur.

Un appareil peut l'inscrire dans les EXIF (BodySerialNumber, CameraSerialNumber), dans le bloc GoPro du fichier
(APP6, cle CASN), dans les metadonnees XMP, et le repeter ailleurs (notes du fabricant, apercu joint).
L'image n'est pas recompressee et le fichier garde sa taille : seuls les octets du numero sont effaces.
"""
from __future__ import annotations

import re
import struct

SERIAL_TAGS = (0xA431, 0xC62F)
EXIF_IFD = 0x8769
_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}
_XMP = re.compile(rb"""[:\s](?:Body|Camera)?SerialNumber(?:\s*=\s*["']([^"']*)["']|>([^<]*)<)""")
#: en deca, une suite d'octets peut se retrouver par hasard ailleurs dans le fichier
_DISTINCT = 8


def _segments(data: bytes):
    """(marqueur, debut du contenu, fin) des segments places avant l'image."""
    i = 2
    while i + 4 <= len(data) and data[i] == 0xFF and data[i + 1] != 0xDA:
        size = struct.unpack(">H", data[i + 2:i + 4])[0]
        yield data[i + 1], i + 4, min(i + 2 + size, len(data))
        i += 2 + size


def _exif(out: bytearray, tiff: int, end: int, found: set) -> None:
    order = {b"II": "<", b"MM": ">"}.get(bytes(out[tiff:tiff + 2]))
    if not order:
        return
    todo, seen = [struct.unpack_from(order + "I", out, tiff + 4)[0]], set()
    while todo:
        ifd = tiff + todo.pop()
        if ifd in seen or ifd + 2 > end:
            continue
        seen.add(ifd)
        count = struct.unpack_from(order + "H", out, ifd)[0]
        last = ifd + 2 + 12 * count
        if last + 4 > end:
            continue
        kept = []
        for at in range(ifd + 2, last, 12):
            tag, kind, number = struct.unpack_from(order + "HHI", out, at)
            if tag == EXIF_IFD:
                todo.append(struct.unpack_from(order + "I", out, at + 8)[0])
            if tag not in SERIAL_TAGS:
                kept.append(bytes(out[at:at + 12]))
                continue
            length = number * _SIZES.get(kind, 1)
            start = at + 8 if length <= 4 else tiff + struct.unpack_from(order + "I", out, at + 8)[0]
            if start + length <= end:
                found.add(bytes(out[start:start + length]))
                out[start:start + length] = bytes(length)
        if len(kept) < count:  # l'entree disparait, les suivantes remontent ; les valeurs ne bougent pas
            following = bytes(out[last:last + 4])
            block = struct.pack(order + "H", len(kept)) + b"".join(kept) + following
            out[ifd:last + 4] = block + bytes(last + 4 - ifd - len(block))


def _gopro(out: bytearray, start: int, end: int, found: set) -> None:
    at = out.find(b"CASN", start, end)
    while 0 <= at <= end - 8:
        first, length = at + 8, out[at + 5] * struct.unpack_from(">H", out, at + 6)[0]
        if first + length <= end:
            found.add(bytes(out[first:first + length]))
            out[first:first + length] = bytes(length)
        at = out.find(b"CASN", at + 4, end)


def _xmp(out: bytearray, start: int, end: int, found: set) -> None:
    for match in list(_XMP.finditer(bytes(out[start:end]))):
        group = 1 if match.group(1) is not None else 2
        found.add(match.group(group))
        a, b = match.span(group)
        out[start + a:start + b] = b" " * (b - a)


def scrub(data: bytes) -> bytes:
    """Le meme JPEG sans numero de boitier ; les octets d'origine s'il n'en a pas ou n'est pas un JPEG."""
    if data[:2] != b"\xff\xd8":
        return data
    out, found = bytearray(data), set()
    try:
        for marker, start, end in _segments(data):
            head = data[start:start + 32]
            if marker == 0xE1 and head.startswith(b"Exif\0\0"):
                _exif(out, start + 6, end, found)
            elif marker == 0xE1 and head.startswith(b"http://ns.adobe.com/"):
                _xmp(out, start, end, found)
            elif marker == 0xE6 and head.startswith(b"GoPro"):
                _gopro(out, start, end, found)
    except (struct.error, IndexError):
        pass
    for value in found:  # copies ailleurs dans le fichier
        text = value.strip(b"\0 ")
        if len(text) >= _DISTINCT:
            out = out.replace(text, bytes(len(text)))
    return bytes(out)


def scrub_file(path: str) -> None:
    with open(path, "rb") as f:
        data = f.read()
    clean = scrub(data)
    if clean != data:
        with open(path, "wb") as f:
            f.write(clean)
