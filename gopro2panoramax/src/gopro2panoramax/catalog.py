"""Catalogue de saisie assistee : objets courants de la rue et leurs tags OpenStreetMap (prefixe « osm| »).

Pour ajouter un objet : une ligne dans CATALOG. Chaque champ est (libelle, cle, choix) ; `choix` vaut None pour une
saisie libre, sinon une liste de (libelle, valeur). Un champ laisse vide n'ajoute aucun tag.
"""
from __future__ import annotations

from typing import Dict, List

# Objets que le serveur detecte seul : on les relit apres l'envoi au lieu de les saisir avant (risque de doublon).
SERVER_DETECTED = ("Panneau de signalisation",)


def _c(*pairs):
    return [tuple(p.split(":", 1)) for p in pairs]


YES_NO = _c("oui:yes", "non:no")
MATERIAL = _c("bois:wood", "métal:metal", "béton:concrete", "pierre:stone", "plastique:plastic")

CATALOG = {
    "Mobilier urbain": {
        "Banc": ("amenity=bench", [("Dossier", "backrest", YES_NO), ("Matériau", "material", MATERIAL),
                                   ("Places", "seats", None)]),
        "Corbeille": ("amenity=waste_basket", [("Matériau", "material", MATERIAL)]),
        "Borne / potelet": ("barrier=bollard", [("Matériau", "material", MATERIAL)]),
        "Arceaux vélos": ("amenity=bicycle_parking", [
            ("Type", "bicycle_parking", _c("arceaux:stands", "râtelier:rack", "pince-roue:wall_loops", "abri:shed")),
            ("Places", "capacity", None), ("Couvert", "covered", YES_NO)]),
        "Boîte aux lettres": ("amenity=post_box", [("Opérateur", "operator", None)]),
        "Point d'eau potable": ("amenity=drinking_water", []),
        "Arrêt de bus": ("highway=bus_stop", [("Nom", "name", None), ("Abri", "shelter", YES_NO),
                                              ("Banc", "bench", YES_NO)]),
        "Point de tri": ("amenity=recycling", [
            ("Type", "recycling_type", _c("conteneur:container", "déchèterie:centre")),
            ("Verre", "recycling:glass", YES_NO), ("Papier", "recycling:paper", YES_NO),
            ("Textile", "recycling:clothes", YES_NO)]),
    },
    "Éclairage et réseaux": {
        "Lampadaire": ("highway=street_lamp", [
            ("Support", "support", _c("mât:pole", "façade:wall", "suspendu:suspended", "borne:ground"))]),
        "Bouche ou poteau d'incendie": ("emergency=fire_hydrant", [
            ("Type", "fire_hydrant:type", _c("poteau:pillar", "bouche enterrée:underground", "mural:wall"))]),
        "Armoire technique": ("man_made=street_cabinet", [
            ("Usage", "street_cabinet", _c("électricité:power", "télécom:telecom", "éclairage:street_lighting",
                                           "gaz:gas"))]),
        "Poteau": ("man_made=utility_pole", [
            ("Usage", "utility", _c("électricité:power", "télécom:telecom")), ("Matériau", "material", MATERIAL),
            ("Numéro", "ref", None)]),
    },
    "Voirie et circulation": {
        "Passage piéton": ("highway=crossing", [
            ("Régulation", "crossing", _c("feux:traffic_signals", "marquage seul:uncontrolled",
                                          "sans marquage:unmarked")),
            ("Bande podotactile", "tactile_paving", YES_NO), ("Îlot central", "crossing:island", YES_NO)]),
        "Feu tricolore": ("highway=traffic_signals", [("Signal sonore", "traffic_signals:sound", YES_NO)]),
        "Ralentisseur": ("traffic_calming=yes", [
            ("Type", "traffic_calming", _c("dos d'âne:bump", "bosse allongée:hump", "plateau:table",
                                           "coussin:cushion"))]),
        "Panneau de signalisation": ("traffic_sign=yes", [
            ("Code", "traffic_sign", _c("sens interdit:FR:B1", "stationnement interdit:FR:B6a1",
                                        "arrêt interdit:FR:B6d", "limite 30:FR:B14[30]", "stop:FR:AB4",
                                        "cédez le passage:FR:AB3a", "passage piéton:FR:C20a",
                                        "sens unique:FR:C12", "impasse:FR:C13a"))]),
        "Stationnement PMR": ("amenity=parking_space", [
            ("Réservée", "parking_space", _c("PMR:disabled")), ("Places", "capacity", None)]),
        "Escalier": ("highway=steps", [("Main courante", "handrail", YES_NO), ("Rampe", "ramp", YES_NO),
                                       ("Marches", "step_count", None)]),
    },
    "Végétation": {
        "Arbre": ("natural=tree", [
            ("Feuillage", "leaf_type", _c("feuillu:broadleaved", "résineux:needleleaved", "palmier:palm")),
            ("Persistance", "leaf_cycle", _c("caduc:deciduous", "persistant:evergreen")),
            ("Espèce", "species", None)]),
        "Haie": ("barrier=hedge", [("Hauteur (m)", "height", None)]),
    },
    "Commerces et services": {
        "Commerce": ("shop=yes", [
            ("Type", "shop", _c("boulangerie:bakery", "alimentation:convenience", "supermarché:supermarket",
                                "boucherie:butcher", "coiffeur:hairdresser", "fleuriste:florist",
                                "vêtements:clothes", "local vide:vacant")), ("Nom", "name", None)]),
        "Restauration": ("amenity=restaurant", [
            ("Type", "amenity", _c("restaurant:restaurant", "café:cafe", "restauration rapide:fast_food",
                                   "bar:bar")), ("Nom", "name", None)]),
        "Santé": ("amenity=pharmacy", [
            ("Type", "amenity", _c("pharmacie:pharmacy", "cabinet médical:doctors", "dentiste:dentist")),
            ("Nom", "name", None)]),
    },
}

STATE = ("État", "condition", _c("bon:good", "moyen:fair", "dégradé:poor", "hors service:broken"))


def fields(category: str, name: str) -> list:
    """Champs a saisir pour cet objet, l'etat observe compris."""
    return list(CATALOG[category][name][1]) + [STATE]


def object_tags(category: str, name: str, values: Dict[str, str]) -> List[dict]:
    """Tags Panoramax de l'objet. `values` : {cle: valeur choisie} ; une valeur remplace celle par defaut."""
    key, value = CATALOG[category][name][0].split("=", 1)
    tags = {key: value}
    for _, field_key, _choices in fields(category, name):
        chosen = str(values.get(field_key, "")).strip()
        if chosen:
            tags[field_key] = chosen
    return [{"key": "osm|" + k, "value": v} for k, v in tags.items()]
