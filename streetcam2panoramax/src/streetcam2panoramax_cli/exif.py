"""Ecriture des metadonnees EXIF (position, heure, cap) dans un JPEG. Necessite Pillow."""
from __future__ import annotations

from typing import Optional

from .track import GpsPoint


def _dms(value: float):
    from PIL.TiffImagePlugin import IFDRational

    value = abs(value)
    deg = int(value)
    minutes = int((value - deg) * 60)
    seconds = (value - deg - minutes / 60) * 3600
    return (IFDRational(deg, 1), IFDRational(minutes, 1), IFDRational(round(seconds * 10000), 10000))


def add_gps(exif, point: GpsPoint, heading: Optional[float] = None) -> None:
    """Ajoute les balises GPS (position, altitude, heure UTC, cap, vitesse) a un objet Image.Exif."""
    from PIL.TiffImagePlugin import IFDRational

    utc = point.utc
    gps = exif.get_ifd(0x8825)
    gps[0] = b"\x02\x03\x00\x00"
    gps[1] = "N" if point.lat >= 0 else "S"
    gps[2] = _dms(point.lat)
    gps[3] = "E" if point.lon >= 0 else "W"
    gps[4] = _dms(point.lon)
    gps[5] = 0 if point.alt >= 0 else 1
    gps[6] = IFDRational(round(abs(point.alt) * 1000), 1000)
    gps[7] = (IFDRational(utc.hour, 1), IFDRational(utc.minute, 1),
              IFDRational(round((utc.second + utc.microsecond / 1e6) * 1000), 1000))
    gps[29] = utc.strftime("%Y:%m:%d")
    # la precision annoncee n'a de sens qu'avec un fixe ; une valeur deja dans la photo decrirait une autre position
    if point.dop and (point.fix is None or point.fix >= 2):
        gps[11] = IFDRational(round(point.dop * 100), 100)
    elif 11 in gps:
        del gps[11]
    if heading is not None:
        gps[16] = "T"
        gps[17] = IFDRational(round(heading * 100), 100)
    if point.speed is not None:
        gps[12] = "K"
        gps[13] = IFDRational(round(point.speed * 3.6 * 100), 100)


#: numeros de serie du boitier (BodySerialNumber, CameraSerialNumber) : jamais ecrits, ils suivraient la photo publiee
SERIAL_TAGS = (0xA431, 0xC62F)


def drop_serial(exif) -> bool:
    """Retire d'un objet Image.Exif le numero de serie du boitier qu'une photo portait deja ; vrai s'il y en avait un."""
    ifd = exif.get_ifd(0x8769)
    found = False
    for tag in SERIAL_TAGS:
        for where in (exif, ifd):
            if tag in where:
                del where[tag]
                found = True
    return found


def build_exif(
    point: GpsPoint,
    heading: Optional[float] = None,
    make: str = "GoPro",
    model: str = "",
    exposure: Optional[float] = None,
    iso: Optional[int] = None,
):
    """Retourne un objet PIL.Image.Exif pret a etre passe a `Image.save(exif=...)`."""
    from PIL import Image

    exif = Image.Exif()
    if make:
        exif[0x010F] = make
    if model:
        exif[0x0110] = model
    utc = point.utc
    ifd = exif.get_ifd(0x8769)
    ifd[0x9003] = utc.strftime("%Y:%m:%d %H:%M:%S")  # DateTimeOriginal
    ifd[0x9291] = "%03d" % (utc.microsecond // 1000)  # SubSecTimeOriginal
    ifd[0x9011] = "+00:00"  # OffsetTimeOriginal
    if exposure and exposure > 0:
        from fractions import Fraction

        from PIL.TiffImagePlugin import IFDRational

        fraction = Fraction(float(exposure)).limit_denominator(100000)
        ifd[0x829A] = IFDRational(fraction.numerator, fraction.denominator)  # ExposureTime
    if iso and 0 < iso <= 0xFFFF:
        ifd[0x8827] = int(iso)  # ISOSpeedRatings
    add_gps(exif, point, heading)
    return exif


GPANO = (b'http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta xmlns:x="adobe:ns:meta/">'
         b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
         b'<rdf:Description rdf:about="" xmlns:GPano="http://ns.google.com/photos/1.0/panorama/" '
         b'GPano:ProjectionType="equirectangular" GPano:UsePanoramaViewer="True" '
         b'GPano:FullPanoWidthPixels="%d" GPano:FullPanoHeightPixels="%d" '
         b'GPano:CroppedAreaImageWidthPixels="%d" GPano:CroppedAreaImageHeightPixels="%d" '
         b'GPano:CroppedAreaLeftPixels="0" GPano:CroppedAreaTopPixels="0"/></rdf:RDF></x:xmpmeta>')


def mark_360(path: str, width: int, height: int) -> None:
    """Declare une image equirectangulaire (XMP GPano) : un segment ajoute au JPEG, sans recompression."""
    import struct

    body = GPANO % (width, height, width, height)
    with open(path, "rb") as f:
        data = f.read()
    at = 2
    while data[at:at + 2] in (b"\xff\xe0", b"\xff\xe1"):  # apres JFIF et EXIF
        at += 2 + struct.unpack(">H", data[at + 2:at + 4])[0]
    with open(path, "wb") as f:
        f.write(data[:at] + b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body + data[at:])


def splice_exif(src: str, dst: str, exif_bytes: bytes) -> None:
    """Copie le JPEG `src` vers `dst` en remplacant son segment EXIF, SANS recompresser l'image."""
    import struct

    with open(src, "rb") as f:
        data = f.read()
    if data[:2] != b"\xff\xd8":
        raise ValueError("%s n'est pas un JPEG" % src)
    if not exif_bytes.startswith(b"Exif\x00\x00"):
        exif_bytes = b"Exif\x00\x00" + exif_bytes
    if len(exif_bytes) + 2 > 0xFFFF:
        raise ValueError("EXIF trop volumineux")
    out = [b"\xff\xd8", b"\xff\xe1", struct.pack(">H", len(exif_bytes) + 2), exif_bytes]
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            break
        marker = data[i + 1]
        if marker == 0xDA:  # debut des donnees image : tout le reste est copie tel quel
            break
        size = struct.unpack(">H", data[i + 2:i + 4])[0]
        seg = data[i:i + 2 + size]
        if not (marker == 0xE1 and seg[4:10] == b"Exif\x00\x00"):
            out.append(seg)
        i += 2 + size
    out.append(data[i:])
    with open(dst, "wb") as f:
        f.write(b"".join(out))
