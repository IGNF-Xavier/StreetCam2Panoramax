"""Itineraire velo de collecte : de A a B en passant, avec un detour borne, par les rues a photographier.

Python pur. Les donnees viennent d'OpenStreetMap (rues, via Overpass) et des tuiles de couverture Panoramax
(date de prise de vue de chaque sequence). Le calcul est un plus court chemin qui rend plus attirantes les rues
jamais photographiees ou dont la derniere prise de vue est ancienne.
"""
from __future__ import annotations

import gzip
import heapq
import json
import math
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlencode
from xml.sax.saxutils import escape

from .panoramax_api import USER_AGENT, ApiError, Transport, UrllibTransport, normalize_url

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
TILE_ZOOM = 14
MAX_LEG_M = 25000.0  # entre deux points (depart, etapes, arrivee)
MAX_TOTAL_M = 100000.0
CHUNK_M = 5000.0  # le couloir d'un long trajet est telecharge par morceaux
RECENT, OLD, NEVER = "recent", "ancien", "jamais"

# penibilite ressentie a velo (1 = rue calme) ; les types absents ne sont pas empruntes
HIGHWAY_FACTOR = {
    "cycleway": 0.85, "living_street": 1.0, "residential": 1.0, "unclassified": 1.05, "road": 1.2,
    "service": 1.2, "tertiary": 1.15, "tertiary_link": 1.15, "secondary": 1.35, "secondary_link": 1.35,
    "primary": 1.6, "primary_link": 1.6, "track": 1.3, "path": 1.3, "pedestrian": 1.4, "footway": 1.5,
}
BIKE_ONLY_IF_ALLOWED = ("pedestrian", "footway")

Point = Tuple[float, float]  # (longitude, latitude)


# ------------------------------------------------------------------ tuiles vectorielles --

def _varint(data: bytes, i: int):
    value = shift = 0
    while True:
        b = data[i]
        i += 1
        value |= (b & 0x7F) << shift
        if not b & 0x80:
            return value, i
        shift += 7


def _fields(data: bytes):
    """Champs d'un message protobuf : (numero, valeur entiere ou octets)."""
    i = 0
    while i < len(data):
        key, i = _varint(data, i)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _varint(data, i)
        elif wire == 2:
            size, i = _varint(data, i)
            value, i = data[i:i + size], i + size
        elif wire in (1, 5):
            size = 8 if wire == 1 else 4
            value, i = data[i:i + size], i + size
        else:
            raise ValueError("tuile illisible")
        yield number, value


def _packed(data: bytes) -> List[int]:
    out, i = [], 0
    while i < len(data):
        v, i = _varint(data, i)
        out.append(v)
    return out


def _lines(commands: List[int]) -> List[List[Tuple[int, int]]]:
    """Commandes de geometrie MVT -> suites de points dans le repere de la tuile."""
    lines, x, y, i = [], 0, 0, 0
    while i < len(commands):
        cmd, count = commands[i] & 7, commands[i] >> 3
        i += 1
        if cmd == 7:  # fermeture de polygone
            continue
        for _ in range(count):
            dx, dy = commands[i], commands[i + 1]
            i += 2
            x += (dx >> 1) ^ -(dx & 1)
            y += (dy >> 1) ^ -(dy & 1)
            if cmd == 1:
                lines.append([(x, y)])
            elif lines:
                lines[-1].append((x, y))
    return lines


def decode_tile(data: bytes, layer: str = "sequences") -> List[Tuple[dict, List[List[Tuple[float, float]]]]]:
    """[(proprietes, lignes en coordonnees 0..1 de la tuile)] pour la couche demandee."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    out = []
    for number, content in _fields(data):
        if number != 3:
            continue
        name, keys, values, features, extent = "", [], [], [], 4096
        for n, v in _fields(content):
            if n == 1:
                name = v.decode("utf-8")
            elif n == 2:
                features.append(v)
            elif n == 3:
                keys.append(v.decode("utf-8"))
            elif n == 4:
                text = None
                for vn, vv in _fields(v):
                    text = vv.decode("utf-8") if vn == 1 else vv
                values.append(text)
            elif n == 5:
                extent = v
        if name != layer:
            continue
        for feature in features:
            tags, geometry = [], []
            for n, v in _fields(feature):
                if n == 2:
                    tags = _packed(v)
                elif n == 4:
                    geometry = _packed(v)
            props = {keys[tags[i]]: values[tags[i + 1]] for i in range(0, len(tags) - 1, 2)}
            out.append((props, [[(x / extent, y / extent) for x, y in line] for line in _lines(geometry)]))
    return out


def tile_of(lon: float, lat: float, z: int = TILE_ZOOM) -> Tuple[int, int]:
    n = 2 ** z
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return int((lon + 180) / 360 * n), int(y)


def tile_point(z: int, x: int, y: int, px: float, py: float) -> Point:
    n = 2 ** z
    return ((x + px) / n * 360 - 180, math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + py) / n)))))


# ------------------------------------------------------------------------------ plan --

class Plane:
    """Projection locale en metres : suffisante a l'echelle d'un trajet a velo."""

    def __init__(self, lat: float):
        self.kx = 111320.0 * math.cos(math.radians(lat))
        self.ky = 110540.0

    def xy(self, p: Point) -> Tuple[float, float]:
        return p[0] * self.kx, p[1] * self.ky

    def distance(self, a: Point, b: Point) -> float:
        (ax, ay), (bx, by) = self.xy(a), self.xy(b)
        return math.hypot(bx - ax, by - ay)


def radius_for(start: Point, end: Point, detour: float) -> float:
    """Demi-largeur du couloir a telecharger : la marge qu'un detour peut demander."""
    distance = Plane((start[1] + end[1]) / 2).distance(start, end)
    return min(max(700.0, distance * max(detour, 0.1) * 1.2), 1800.0)


def chunks(start: Point, end: Point) -> List[Tuple[Point, Point]]:
    """Le segment direct, coupe en morceaux d'au plus CHUNK_M."""
    distance = Plane((start[1] + end[1]) / 2).distance(start, end)
    n = max(1, int(math.ceil(distance / CHUNK_M)))
    at = lambda i: (start[0] + (end[0] - start[0]) * i / n, start[1] + (end[1] - start[1]) * i / n)
    return [(at(i), at(i + 1)) for i in range(n)]


def tiles_along(line: List[Point], radius: float) -> set:
    """Tuiles de couverture touchees par un couloir autour d'une ligne."""
    tiles = set()
    for a, b in zip(line, line[1:]):
        plane = Plane((a[1] + b[1]) / 2)
        n = max(1, int(plane.distance(a, b) // 250) + 1)
        for i in range(n + 1):
            lon, lat = a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n
            x0, y0 = tile_of(lon - radius / plane.kx, lat + radius / plane.ky)
            x1, y1 = tile_of(lon + radius / plane.kx, lat - radius / plane.ky)
            tiles.update((x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1))
    return tiles


class Coverage:
    """Traces deja photographiees, avec leur date, indexees sur une grille."""

    CELL = 40.0

    def __init__(self, plane: Plane):
        self.plane = plane
        self.cells: Dict[Tuple[int, int], list] = {}
        self.count = 0

    def add(self, line: List[Point], day: Optional[date]):
        pts = [self.plane.xy(p) for p in line]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            if math.hypot(bx - ax, by - ay) < 0.5:
                continue
            seg = (ax, ay, bx, by, day)
            self.count += 1
            for cx in range(int(min(ax, bx) // self.CELL), int(max(ax, bx) // self.CELL) + 1):
                for cy in range(int(min(ay, by) // self.CELL), int(max(ay, by) // self.CELL) + 1):
                    self.cells.setdefault((cx, cy), []).append(seg)

    def newest(self, x: float, y: float, heading: float, tolerance: float = 12.0) -> Tuple[bool, Optional[date]]:
        """(couvert, date la plus recente) au point donne, par une trace a peu pres parallele a la rue."""
        cx, cy = int(x // self.CELL), int(y // self.CELL)
        found, best = False, None
        for i in (cx - 1, cx, cx + 1):
            for j in (cy - 1, cy, cy + 1):
                for ax, ay, bx, by, day in self.cells.get((i, j), ()):
                    dx, dy = bx - ax, by - ay
                    t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
                    if math.hypot(x - ax - t * dx, y - ay - t * dy) > tolerance:
                        continue
                    gap = abs((math.atan2(dy, dx) - heading + math.pi / 2) % math.pi - math.pi / 2)
                    if gap > math.radians(35):  # rue qui croise : ne compte pas
                        continue
                    found = True
                    if day and (best is None or day > best):
                        best = day
        return found, best

    def status(self, a: Point, b: Point, limit: date) -> Tuple[str, Optional[date]]:
        (ax, ay), (bx, by) = self.plane.xy(a), self.plane.xy(b)
        length, heading = math.hypot(bx - ax, by - ay), math.atan2(by - ay, bx - ax)
        n = max(1, int(length // 8))
        covered = recent = 0
        newest = None
        for i in range(n):
            t = (i + 0.5) / n
            found, day = self.newest(ax + (bx - ax) * t, ay + (by - ay) * t, heading)
            covered += found
            recent += bool(day and day >= limit)
            if day and (newest is None or day > newest):
                newest = day
        if recent * 2 >= n:
            return RECENT, newest
        return (OLD if covered * 2 >= n else NEVER), newest


# ---------------------------------------------------------------------------- reseau --

def overpass_query(start: Point, end: Point, radius: float) -> str:
    """Rues dans un couloir autour du segment."""
    around = "around:%.0f,%.6f,%.6f,%.6f,%.6f" % (radius, start[1], start[0], end[1], end[0])
    return '[out:json][timeout:90];way["highway"](%s);(._;>;);out body qt;' % around


def bike_rules(tags: dict) -> Optional[Tuple[float, bool, bool]]:
    """(penibilite, aller, retour) pour un velo, ou None si la voie n'est pas empruntee."""
    kind = tags.get("highway", "")
    bicycle = tags.get("bicycle", "")
    allowed = bicycle in ("yes", "designated", "permissive")
    if kind not in HIGHWAY_FACTOR or bicycle in ("no", "use_sidepath") or tags.get("area") == "yes":
        return None
    if kind in BIKE_ONLY_IF_ALLOWED and not allowed:
        return None
    if tags.get("access") in ("no", "private") and not allowed:
        return None
    factor = HIGHWAY_FACTOR[kind]
    lanes = " ".join(v for k, v in tags.items() if k.startswith("cycleway"))
    if "track" in lanes or "lane" in lanes:
        factor = min(factor, 1.05)
    oneway = tags.get("oneway", "yes" if tags.get("junction") == "roundabout" else "no")
    both = tags.get("oneway:bicycle") == "no" or "opposite" in lanes
    forward = both or oneway != "-1"
    backward = both or oneway not in ("yes", "true", "1")
    return factor, forward, backward


@dataclass
class Edge:
    a: int
    b: int
    length: float
    factor: float
    name: str
    status: str = NEVER
    last: Optional[date] = None


@dataclass
class Network:
    nodes: Dict[int, Point] = field(default_factory=dict)
    links: Dict[int, List[Tuple[int, Edge]]] = field(default_factory=dict)
    edges: List[Edge] = field(default_factory=list)


def build_network(osm: dict, coverage: Coverage, limit: date) -> Network:
    positions = {e["id"]: (e["lon"], e["lat"]) for e in osm.get("elements", []) if e.get("type") == "node"}
    net = Network()
    for way in osm.get("elements", []):
        if way.get("type") != "way":
            continue
        tags = way.get("tags") or {}
        rules = bike_rules(tags)
        if not rules:
            continue
        factor, forward, backward = rules
        ids = [i for i in way.get("nodes", []) if i in positions]
        for a, b in zip(ids, ids[1:]):
            edge = Edge(a, b, coverage.plane.distance(positions[a], positions[b]), factor, tags.get("name", ""))
            if edge.length <= 0:
                continue
            edge.status, edge.last = coverage.status(positions[a], positions[b], limit)
            net.nodes[a], net.nodes[b] = positions[a], positions[b]
            net.edges.append(edge)
            if forward:
                net.links.setdefault(a, []).append((b, edge))
            if backward:
                net.links.setdefault(b, []).append((a, edge))
    return net


def main_nodes(net: Network) -> set:
    """Plus grand ensemble de noeuds relies : evite d'accrocher A ou B a un bout de voie isole."""
    around: Dict[int, list] = {}
    for e in net.edges:
        around.setdefault(e.a, []).append(e.b)
        around.setdefault(e.b, []).append(e.a)
    seen, best = set(), set()
    for start in around:
        if start in seen:
            continue
        group, todo = {start}, [start]
        while todo:
            for n in around[todo.pop()]:
                if n not in group:
                    group.add(n)
                    todo.append(n)
        seen |= group
        if len(group) > len(best):
            best = group
    return best


def shortest(net: Network, start: int, end: int, bonus: float) -> Optional[List[Tuple[int, int, Edge]]]:
    """Chemin de moindre cout : longueur x penibilite, reduit de `bonus` sur les rues a photographier."""
    best, back, todo = {start: 0.0}, {}, [(0.0, start)]
    while todo:
        cost, node = heapq.heappop(todo)
        if node == end:
            path = []
            while node != start:
                previous, edge = back[node]
                path.append((previous, node, edge))
                node = previous
            return path[::-1]
        if cost > best[node]:
            continue
        for other, edge in net.links.get(node, ()):
            c = cost + edge.length * edge.factor * (1.0 - (bonus if edge.status != RECENT else 0.0))
            if c < best.get(other, math.inf):
                best[other], back[other] = c, (node, edge)
                heapq.heappush(todo, (c, other))
    return None


def _length(path) -> float:
    return sum(e.length for _, _, e in path)


def _to_collect(path) -> float:
    return sum({id(e): e.length for _, _, e in path if e.status != RECENT}.values())


@dataclass
class Route:
    parts: List[dict]  # {"status", "name", "last", "length", "points"}
    length: float
    direct_length: float
    new_length: float  # jamais photographie
    old_length: float
    direct_collect: float  # ce que le trajet direct aurait deja collecte
    engine: str = "interne"


def choose(net: Network, start: int, end: int, detour: float):
    """(chemin retenu, chemin direct) : le plus a collecter sans depasser le detour accepte."""
    direct = shortest(net, start, end, 0.0)
    if direct is None:
        raise ValueError("Aucun itinéraire cyclable entre ces deux points.")
    ceiling = _length(direct) * (1.0 + max(detour, 0.0))
    chosen, low, high = direct, 0.0, 0.97
    for _ in range(12):
        bonus = (low + high) / 2
        path = shortest(net, start, end, bonus)
        if _length(path) <= ceiling:
            low = bonus
            if _to_collect(path) > _to_collect(chosen):
                chosen = path
        else:
            high = bonus
    return chosen, direct


def path_parts(net: Network, path) -> List[dict]:
    parts: List[dict] = []
    for a, b, e in path:
        _append(parts, e.status, e.name, e.last, e.length, net.nodes[a], net.nodes[b])
    return parts


def _append(parts, status, name, day, length, a: Point, b: Point):
    last = parts[-1] if parts else None
    if last and last["status"] == status and last["name"] == name and last["points"][-1] == a:
        last["points"].append(b)
        last["length"] += length
        if day and (last["last"] is None or day > last["last"]):
            last["last"] = day
    else:
        parts.append({"status": status, "name": name, "last": day, "length": length, "points": [a, b]})


def lengths(parts) -> Dict[str, float]:
    """Longueur par etat, chaque bout de rue n'etant compte qu'une fois (aller-retour compris)."""
    seen, out = set(), {NEVER: 0.0, OLD: 0.0, RECENT: 0.0}
    for part in parts:
        pts = part["points"]
        plane = Plane(pts[0][1])
        for a, b in zip(pts, pts[1:]):
            key = frozenset((a, b))
            if key not in seen:
                seen.add(key)
                out[part["status"]] += plane.distance(a, b)
    return out


def classify(line: List[Point], coverage: Coverage, limit: date) -> List[dict]:
    """Etat de couverture d'une ligne venue d'un service exterieur (coupee en bouts de 25 m au plus)."""
    parts: List[dict] = []
    for a, b in zip(line, line[1:]):
        distance = coverage.plane.distance(a, b)
        if distance <= 0:
            continue
        n = max(1, int(math.ceil(distance / 25.0)))
        at = lambda i: a if i == 0 else b if i == n else (a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
        for i in range(n):
            status, day = coverage.status(at(i), at(i + 1), limit)
            _append(parts, status, "", day, distance / n, at(i), at(i + 1))
    return parts


# ------------------------------------------------------------------ telechargements --

def fetch_coverage(coverage: Coverage, instances: List[str], tiles: set, transport: Transport, done: set,
                   cancelled=lambda: False) -> None:
    """Ajoute a `coverage` les tuiles pas encore lues. Sans la couverture tout paraitrait « jamais » : on echoue."""
    for instance in instances:
        url = normalize_url(instance)
        for x, y in sorted(tiles):
            if (url, x, y) in done:
                continue
            _check(cancelled)
            try:
                r = transport.request("GET", "%s/api/map/%d/%d/%d.mvt" % (url, TILE_ZOOM, x, y),
                                      {"User-Agent": USER_AGENT}, None, 60.0)
                if r.status not in (200, 204, 404):  # 204 et 404 : tuile vide
                    raise ApiError(r.status, "couverture indisponible")
                for props, lines in decode_tile(r.body) if r.status == 200 and r.body else []:
                    try:
                        day = date.fromisoformat(str(props.get("date", ""))[:10])
                    except ValueError:
                        day = None
                    for line in lines:
                        coverage.add([tile_point(TILE_ZOOM, x, y, px, py) for px, py in line], day)
            except (ApiError, OSError, ValueError) as e:
                raise ValueError("Couverture illisible : %s (%s)" % (url, e))
            done.add((url, x, y))


def fetch_streets(start: Point, end: Point, radius: float, transport: Transport, url: str = OVERPASS_URL,
                  sleep=time.sleep, log=lambda m: None) -> dict:
    body = urlencode({"data": overpass_query(start, end, radius)}).encode("ascii")
    for attempt in range(3):
        r = transport.request("POST", url, {"User-Agent": USER_AGENT, "Accept": "application/json",
                                            "Content-Type": "application/x-www-form-urlencoded"}, body, 120.0)
        if r.status == 200:
            return r.json()
        if r.status not in (429, 502, 503, 504) or attempt == 2:
            break
        log("Service OpenStreetMap occupé, nouvel essai dans %d s..." % (10 * (attempt + 1)))
        sleep(10 * (attempt + 1))
    raise ApiError(r.status, "rues OpenStreetMap indisponibles, réessayez dans quelques minutes")


class Cancelled(Exception):
    pass


def _check(cancelled):
    if cancelled():
        raise Cancelled("Calcul interrompu.")


def _leg(start, end, detour, limit, instances, transport, coverage, done, overpass, log, cancelled):
    """Meilleur chemin et chemin direct entre deux points successifs."""
    radius = radius_for(start, end, detour)
    fetch_coverage(coverage, instances, tiles_along([start, end], radius), transport, done, cancelled)
    elements = {}
    pieces = chunks(start, end)
    for i, (a, b) in enumerate(pieces):
        _check(cancelled)
        log("Rues OpenStreetMap : morceau %d sur %d..." % (i + 1, len(pieces)))
        for e in fetch_streets(a, b, radius, transport, overpass, log=log).get("elements", []):
            elements[(e.get("type"), e.get("id"))] = e
    _check(cancelled)
    log("Calcul du trajet...")
    net = build_network({"elements": list(elements.values())}, coverage, limit)
    usable = main_nodes(net)
    if not usable:
        raise ValueError("Aucune voie cyclable trouvée dans cette zone.")
    plane, ends = coverage.plane, []
    for point in (start, end):
        node = min(usable, key=lambda n: plane.distance(point, net.nodes[n]))
        if plane.distance(point, net.nodes[node]) > 300:
            raise ValueError("Aucune voie cyclable à moins de 300 m du point %.5f, %.5f." % (point[1], point[0]))
        ends.append(node)
    try:
        path, direct = choose(net, ends[0], ends[1], detour)
    except ValueError:
        raise ValueError("Aucun itinéraire cyclable trouvé : ajoutez une étape (pont, passage à contourner).")
    return path_parts(net, path), path_parts(net, direct)


def insert_step(start: Point, steps: List[Point], end: Point, new: Point) -> List[Point]:
    """Ajoute une etape au rang qui rallonge le moins le parcours (a vol d'oiseau)."""
    plane = Plane(start[1])
    points = [start] + list(steps) + [end]
    cost = [plane.distance(a, new) + plane.distance(new, b) - plane.distance(a, b) for a, b in zip(points, points[1:])]
    at = cost.index(min(cost))
    return list(steps[:at]) + [new] + list(steps[at:])


def via_points(parts: List[dict], steps: List[Point], maximum: int) -> List[Point]:
    """Points de passage a imposer a un service exterieur : etapes, puis milieux des plus longues collectes."""
    line, stretches, current = [], [], []
    for part in parts:
        line.extend(part["points"])
        if part["status"] == RECENT:
            current = []
        else:
            if not current:
                stretches.append(current)
            current.extend(part["points"])
    if len(steps) > maximum:
        raise ValueError("Trop d'étapes pour ce service (%d au maximum)." % maximum)
    plane = Plane(line[0][1])
    size = lambda pts: sum(plane.distance(a, b) for a, b in zip(pts, pts[1:]))
    chosen = sorted((p for p in stretches if size(p) >= 80), key=size, reverse=True)[:maximum - len(steps)]
    points = [p[len(p) // 2] for p in chosen] + list(steps)
    order = {}
    for p in points:  # dans l'ordre du trajet
        order[p] = min(range(len(line)), key=lambda i: plane.distance(p, line[i]))
    return sorted(order, key=order.get)


def plan_route(start: Point, end: Point, detour: float = 0.3, years: float = 2.0, instances=("ign", "osm-fr"),
               transport: Optional[Transport] = None, log=lambda m: None, today: Optional[date] = None,
               overpass: str = OVERPASS_URL, steps=(), service=None, cancelled=lambda: False,
               progress=lambda done, total: None) -> Route:
    transport = transport or UrllibTransport()
    points = [start] + list(steps) + [end]
    plane = Plane((start[1] + end[1]) / 2)
    gaps = [plane.distance(a, b) for a, b in zip(points, points[1:])]
    if max(gaps) > MAX_LEG_M:
        raise ValueError("Deux points successifs sont à %.0f km : %.0f km au maximum, ajoutez une étape."
                         % (max(gaps) / 1000, MAX_LEG_M / 1000))
    if sum(gaps) > MAX_TOTAL_M:
        raise ValueError("Trajet trop long (%.0f km, %.0f km au maximum)." % (sum(gaps) / 1000, MAX_TOTAL_M / 1000))
    limit = (today or date.today()) - timedelta(days=round(365.25 * years))
    coverage, done = Coverage(plane), set()
    parts, direct = [], []
    for i, (a, b) in enumerate(zip(points, points[1:])):
        if len(gaps) > 1:
            log("Étape %d sur %d" % (i + 1, len(gaps)))
        leg, leg_direct = _leg(a, b, detour, limit, list(instances), transport, coverage, done, overpass, log,
                               cancelled)
        parts += leg
        direct += leg_direct
        progress(i + 1, len(gaps))
    engine = "interne"
    if service is not None:
        vias = via_points(parts, list(steps), service.max_via)
        log("Trajet demandé à %s..." % service.label)
        plain = service.route(points)
        base = sum(plane.distance(a, b) for a, b in zip(plain, plain[1:]))
        while True:
            _check(cancelled)
            line = service.route([start] + vias + [end]) if vias else plain
            total = sum(plane.distance(a, b) for a, b in zip(line, line[1:]))
            extra = [v for v in vias if v not in steps]
            if total <= base * (1 + detour) or not extra:
                break
            vias.remove(extra[-1])  # trop long : un point de passage de moins
        for trace in (plain, line):
            fetch_coverage(coverage, list(instances), tiles_along(trace, 20.0), transport, done, cancelled)
        parts, direct, engine = classify(line, coverage, limit), classify(plain, coverage, limit), service.label
    got, without = lengths(parts), lengths(direct)
    return Route(parts, sum(p["length"] for p in parts), sum(p["length"] for p in direct), got[NEVER], got[OLD],
                 without[NEVER] + without[OLD], engine)


def to_gpx(route: Route, name: str = "Trajet de collecte") -> str:
    points = []
    for part in route.parts:
        points += part["points"][1 if points and points[-1] == part["points"][0] else 0:]
    body = "".join('<trkpt lat="%.6f" lon="%.6f"/>' % (p[1], p[0]) for p in points)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="%s" '
            'xmlns="http://www.topografix.com/GPX/1/1"><trk><name>%s</name><trkseg>%s</trkseg></trk></gpx>\n'
            % (escape(USER_AGENT), escape(name), body))
