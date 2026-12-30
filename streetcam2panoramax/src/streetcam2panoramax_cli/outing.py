"""Avancement d'une sortie (un dossier d'images) : extraite, verifiee, envoyee, publiee."""
from __future__ import annotations

import os
from typing import List, Optional

from . import service


def _same(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def blurred(folder: str) -> List[str]:
    """Photos notees floues par la derniere mesure et encore presentes dans le dossier."""
    try:
        with open(os.path.join(folder, service.SHARPNESS_CSV), encoding="utf-8") as f:
            rows = [line.rstrip("\n").split(";") for line in f][1:]
    except (OSError, TypeError):
        return []
    return [r[0] for r in rows if len(r) == 3 and r[2] != "ok" and os.path.exists(os.path.join(folder, r[0]))]


def lot_of(folder: str, entries: List[dict]) -> Optional[dict]:
    """Dernier envoi de ce dossier connu de ce poste et non supprime."""
    own = [e for e in entries if _same(e.get("folder") or "") == _same(folder) and e.get("status") != "supprime"]
    return own[-1] if own else None


def status(folder: str, entries: List[dict]) -> dict:
    """`entries` : journal des envois de l'instance.

    {"folder", "steps": [[etape, detail, faite]], "button": texte, "action": video|photos|send|uploads}
    """
    images = len(service.jpeg_files(folder))
    fuzzy = blurred(folder)
    lot = lot_of(folder, entries)
    checked = os.path.exists(os.path.join(folder, service.SHARPNESS_CSV))
    sent = bool(lot) and lot.get("status") != "envoi en cours"
    visibility = (lot or {}).get("visibility", "")

    steps = [["Extraite", "%d image(s)" % images, images > 0]]
    if fuzzy:
        steps.append(["Vérifiée", "%d floue(s) à voir" % len(fuzzy), False])
    else:
        steps.append(["Vérifiée", "netteté contrôlée" if checked else "netteté non contrôlée", checked])
    if sent:
        steps.append(["Envoyée", "%s photo(s)" % lot.get("nb_files", "?"), True])
    else:
        steps.append(["Envoyée", "envoi interrompu, à reprendre" if lot else "pas encore", False])
    text = {"anyone": "visible par tout le monde", "owner-only": "visible par moi seul",
            "logged-only": "visible des personnes connectées", "partial": "en partie publique"}
    steps.append(["Publiée", text.get(visibility, "visibilité à voir dans Suivi" if sent else "pas encore"),
                  visibility == "anyone"])

    if not images:
        button, action = "Choisir une vidéo", "video"
    elif sent:
        button, action = ("Voir les photos publiées" if visibility == "anyone" else "Relire et publier"), "uploads"
    elif fuzzy:
        button, action = "Vérifier les %d photo(s) floue(s)" % len(fuzzy), "photos"
    else:
        button, action = ("Reprendre l'envoi" if lot else "Préparer l'envoi"), "send"
    return {"folder": folder, "steps": steps, "button": button, "action": action}
