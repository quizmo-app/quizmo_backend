"""Reconnaissance des images acceptées par leur signature, jamais par leur extension (QM-26)."""

import struct
import zlib
from collections.abc import Callable
from xml.etree import ElementTree

from app.exceptions import ImageFormatError, ImageUnreadableError

SIGNATURE_PNG = b"\x89PNG\r\n\x1a\n"
SIGNATURE_JPEG = b"\xff\xd8\xff"
FIN_JPEG = b"\xff\xd9"
RACINE_SVG = "{http://www.w3.org/2000/svg}svg"
# Un SVG n'a pas de signature binaire : on cherche sa balise racine au début du texte.
DEBUT_SVG = 1024


def _png_complet(contenu: bytes) -> bool:
    """Parcourt les blocs : IHDR en tête, CRC justes, IEND atteint avant la fin du fichier."""
    position = len(SIGNATURE_PNG)
    premier = True
    while position + 12 <= len(contenu):
        longueur, nom = struct.unpack(">I4s", contenu[position : position + 8])
        fin = position + 12 + longueur
        if fin > len(contenu) or (premier and nom != b"IHDR"):
            return False
        (crc,) = struct.unpack(">I", contenu[fin - 4 : fin])
        if zlib.crc32(contenu[position + 4 : fin - 4]) != crc:
            return False
        if nom == b"IEND":
            return True
        premier = False
        position = fin
    return False


def _est_webp(contenu: bytes) -> bool:
    return contenu[:4] == b"RIFF" and contenu[8:12] == b"WEBP"


def _webp_complet(contenu: bytes) -> bool:
    """La taille annoncée par l'en-tête RIFF est bien présente."""
    (taille,) = struct.unpack("<I", contenu[4:8])
    return taille + 8 <= len(contenu)


def _est_svg(contenu: bytes) -> bool:
    return b"<svg" in contenu[:DEBUT_SVG]


def _svg_complet(contenu: bytes) -> bool:
    """XML bien formé dont la racine est ``<svg>``.

    Les déclarations d'entités sont refusées (expansion exponentielle, « billion laughs »).
    """
    if b"<!ENTITY" in contenu:
        return False
    try:
        racine = ElementTree.fromstring(contenu)
    except ElementTree.ParseError:
        return False
    return racine.tag == RACINE_SVG


# (type MIME, reconnaître la signature, vérifier que le fichier est entier)
FORMATS: tuple[tuple[str, Callable[[bytes], bool], Callable[[bytes], bool]], ...] = (
    ("image/png", lambda c: c.startswith(SIGNATURE_PNG), _png_complet),
    ("image/jpeg", lambda c: c.startswith(SIGNATURE_JPEG), lambda c: c.endswith(FIN_JPEG)),
    ("image/webp", _est_webp, _webp_complet),
    ("image/svg+xml", _est_svg, _svg_complet),
)


def type_image(contenu: bytes) -> str:
    """Type MIME de l'image. 415 si le format n'est pas accepté ou si le fichier est abîmé."""
    for type_mime, reconnaitre, est_complet in FORMATS:
        if reconnaitre(contenu):
            if not est_complet(contenu):
                raise ImageUnreadableError()
            return type_mime
    raise ImageFormatError()
