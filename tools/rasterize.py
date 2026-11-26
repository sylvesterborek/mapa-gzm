"""Rasteryzuje dane OSM gminy do wspólnej siatki GZM (kafelki 10 m x 10 m) + wektory.

Wszystkie gminy leżą w jednym układzie kafelków (początek: róg obszaru metropolii),
więc gra może skleić dowolny zestaw gmin w jedną mapę bez przeliczania.

Użycie:   python tools/rasterize.py [gmina ...]        (bez argumentów: wszystkie 41)
Wejście:  data/raw/<gmina>/osm.json, rel.json, data/raw/gzm_boundaries.json
Wyjście:  app/assets/cities/<gmina>/map.bin   (zlib: terrain | height | names u16 | bld u16)
          app/assets/cities/<gmina>/meta.json
          app/assets/cities/<gmina>/vec.bin   (geometria OSM w sektorach 128x128 kafelków)
          app/assets/cities/index.json        (lista gmin, położenie, zarys do menu)

Dane © OpenStreetMap contributors, licencja ODbL.
"""
import json
import math
import pathlib
import struct
import re
import sys
import zlib

import numpy as np
from PIL import Image, ImageDraw
from pyproj import Transformer
from shapely.geometry import LineString, Point, Polygon, MultiPolygon
from shapely.ops import linemerge, polygonize, unary_union

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
from game import tiles as T  # noqa: E402
sys.path.insert(0, str(ROOT / "tools"))
from regions import CITIES, ORDER  # noqa: E402

RAW = ROOT / "data" / "raw"
ASSETS = ROOT / "app" / "assets"
CITY_ASSETS = ASSETS / "cities"
SECTOR = 128     # bok sektora wektorów [kafelki] - wielokrotność wszystkich rozmiarów chunków
ALIGN = 8        # położenie gminy w siatce wyrównane do komórki symulacji

TILE = 10.0      # metry na kafelek
SS = 4           # nadpróbkowanie (4x4 podpiksele na kafelek; 2x2 dla dużych map)
MAX_TREES = 60_000     # na gminę (do ok. 165 km²; większe - proporcjonalnie)
MARGIN = 3       # kafelki zapasu wokół granicy gminy

TO_PL = Transformer.from_crs("EPSG:4326", "EPSG:2180", always_xy=True)


# ---------------------------------------------------------------- geometria

def proj(coords):
    xs, ys = TO_PL.transform([c["lon"] for c in coords], [c["lat"] for c in coords])
    return list(zip(xs, ys))


def way_geom(el):
    """Zwraca (shapely geom, is_area) dla linii OSM."""
    g = el.get("geometry")
    if not g or len(g) < 2:
        return None, False
    pts = proj(g)
    closed = len(pts) >= 4 and g[0]["lat"] == g[-1]["lat"] and g[0]["lon"] == g[-1]["lon"]
    tags = el.get("tags", {})
    linear = ("highway" in tags and tags.get("area") != "yes") or "waterway" in tags \
        or "railway" in tags or tags.get("natural") in ("tree_row", "coastline")
    if closed and not linear:
        poly = Polygon(pts)
        if not poly.is_valid:
            poly = poly.buffer(0)
        return poly, True
    if closed and tags.get("area") == "yes":
        return Polygon(pts).buffer(0), True
    return LineString(pts), False


def rel_geom(el):
    outers, inners = [], []
    for m in el.get("members", []):
        if m.get("type") != "way" or not m.get("geometry") or len(m["geometry"]) < 2:
            continue
        line = LineString(proj(m["geometry"]))
        (inners if m.get("role") == "inner" else outers).append(line)
    if not outers:
        return None
    outer = unary_union(list(polygonize(linemerge(outers))))
    if inners:
        inner = unary_union(list(polygonize(linemerge(inners))))
        outer = outer.difference(inner)
    if outer.is_empty:
        return None
    return outer


def polygons_of(geom):
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    if hasattr(geom, "geoms"):
        out = []
        for g in geom.geoms:
            out.extend(polygons_of(g))
        return out
    return []


# ------------------------------------------------------------------ raster

class Grid:
    def __init__(self, minx, maxy, w, h, ss=SS):
        self.minx, self.maxy, self.w, self.h = minx, maxy, w, h
        self.ss = ss

    def to_px(self, pts, scale):
        # PIL traktuje współrzędne całkowite jako środki pikseli
        return [((x - self.minx) / TILE * scale - 0.5, (self.maxy - y) / TILE * scale - 0.5)
                for x, y in pts]

    def tile_of(self, x, y):
        return int((x - self.minx) / TILE), int((self.maxy - y) / TILE)

    def new(self, mode="L", scale=None):
        scale = scale or self.ss
        img = Image.new(mode, (self.w * scale, self.h * scale), 0)
        return img, ImageDraw.Draw(img)

    def draw_poly(self, draw, poly, fill, scale=None):
        scale = scale or self.ss
        for p in polygons_of(poly):
            ext = self.to_px(p.exterior.coords, scale)
            if len(ext) >= 3:
                draw.polygon(ext, fill=fill)
            for ring in p.interiors:
                pts = self.to_px(ring.coords, scale)
                if len(pts) >= 3:
                    draw.polygon(pts, fill=0)

    def coverage(self, img):
        a = np.asarray(img, dtype=np.float32) / 255.0
        ss = self.ss
        return a.reshape(self.h, ss, self.w, ss).mean(axis=(1, 3))


def mask_of(grid, geoms):
    img, d = grid.new()
    for g in geoms:
        grid.draw_poly(d, g, 255)
    return grid.coverage(img)


# ----------------------------------------------------------- klasyfikacja

GROUND_CLASSES = [
    # (kafelek, predykat na tagach) - kolejność = kolejność nakładania
    (T.FARMLAND, lambda t: t.get("landuse") in (
        "farmland", "allotments", "orchard", "farmyard", "greenhouse_horticulture",
        "plant_nursery")),
    (T.GRASS, lambda t: t.get("landuse") in (
        "grass", "meadow", "village_green", "recreation_ground", "greenfield", "flowerbed")
        or t.get("natural") in ("grassland", "scrub", "heath", "wetland")),
    (T.BROWNFIELD, lambda t: t.get("landuse") in (
        "brownfield", "construction", "landfill", "quarry", "military")),
    (T.CEMETERY, lambda t: t.get("landuse") == "cemetery" or t.get("amenity") == "grave_yard"),
    (T.FOREST, lambda t: t.get("landuse") == "forest" or t.get("natural") == "wood"),
    (T.PARK, lambda t: t.get("leisure") in ("park", "garden", "playground", "dog_park")),
    (T.SPORT, lambda t: t.get("leisure") in (
        "pitch", "sports_centre", "stadium", "track", "swimming_pool", "golf_course")),
    (T.PARKING, lambda t: t.get("amenity") == "parking"),
    (T.PLAZA, lambda t: t.get("highway") == "pedestrian" or t.get("place") == "square"),
    (T.WATER, lambda t: t.get("natural") == "water" or t.get("landuse") in ("reservoir", "basin")
        or t.get("waterway") == "riverbank"),
]

LANDUSE_ZONE = {"residential": 1, "commercial": 2, "retail": 2, "industrial": 3,
                "garages": 3, "railway": 3}

ROAD_WIDTH = {  # metry, typ kafelka
    "motorway": (22, T.ROAD_MAJOR), "trunk": (20, T.ROAD_MAJOR),
    "primary": (16, T.ROAD_MAJOR), "secondary": (13, T.ROAD_MAJOR),
    "motorway_link": (8, T.ROAD_MAJOR), "trunk_link": (8, T.ROAD_MAJOR),
    "primary_link": (8, T.ROAD_MAJOR), "secondary_link": (8, T.ROAD_MAJOR),
    "tertiary": (11, T.ROAD), "tertiary_link": (8, T.ROAD),
    "residential": (9, T.ROAD), "unclassified": (9, T.ROAD),
    "living_street": (8, T.ROAD), "service": (6, T.ROAD),
    "pedestrian": (7, T.PLAZA),
}
SKIP_SERVICE = {"parking_aisle", "driveway", "drive-through", "emergency_access"}

OUTBUILDING_TAGS = {"garage", "garages", "shed", "outbuilding", "roof", "carport", "cabin",
                    "hut", "ruins", "construction", "service", "greenhouse", "kiosk",
                    "transformer_tower", "toilets", "bunker", "container"}
RES_TAGS = {"residential", "house", "apartments", "detached", "terrace",
            "semidetached_house", "bungalow", "dormitory", "farm"}
COM_TAGS = {"retail", "commercial", "office", "supermarket", "hotel"}
IND_TAGS = {"industrial", "manufacture", "warehouse", "storage", "factory", "storage_tank",
            "silo", "hangar"}
SCHOOL_AM = {"school", "kindergarten", "college", "university"}
HEALTH_AM = {"hospital", "clinic", "doctors", "nursing_home", "social_facility", "dentist"}
CIVIC_AM = {"townhall", "library", "community_centre", "arts_centre", "theatre",
            "courthouse", "post_office", "cinema", "social_centre"}


def am_priority(am):
    """Która funkcja wygrywa, gdy w jednym budynku jest kilka punktów usług."""
    if am in ("police", "fire_station"):
        return 4
    if am in HEALTH_AM:
        return 3
    if am in SCHOOL_AM:
        return 2
    if am:
        return 1
    return 0


def parse_levels(v):
    if not v:
        return None
    m = re.match(r"\s*(\d+(?:[.,]\d+)?)", str(v))
    if not m:
        return None
    return max(1, int(round(float(m.group(1).replace(",", ".")))))


def classify_building(tags, area, zone):
    """Zwraca (kafelek, kondygnacje). zone: 0 brak, 1 R, 2 C, 3 I (z landuse)."""
    b = tags.get("building", "yes")
    am = tags.get("amenity", "")
    use = tags.get("building:use:pl", "")
    levels = parse_levels(tags.get("building:levels"))

    kind = None
    if b in ("church", "chapel", "cathedral", "religious") or am == "place_of_worship" \
            or "Kości" in use or use == "religijny":
        kind, dl = T.CHURCH, 3
    elif am == "fire_station" or b == "fire_station":
        kind, dl = T.FIRE, 2
    elif am == "police" or b == "police":
        kind, dl = T.POLICE, 2
    elif am in HEALTH_AM or b in ("hospital", "clinic") or use.startswith("Szpital"):
        kind, dl = T.HEALTH, 3
    elif am in SCHOOL_AM or b in ("school", "kindergarten", "education", "university", "college"):
        kind, dl = T.SCHOOL, 3
    elif am in CIVIC_AM or b in ("public", "civic", "government") or tags.get("tourism") == "museum":
        kind, dl = T.CIVIC, 2
    elif tags.get("power") in ("plant", "substation") or b == "transformer_tower" and area > 200:
        kind, dl = T.POWER, 1
    elif b in OUTBUILDING_TAGS or area < 35:
        kind, dl = T.OUTBUILDING, 1
    elif use == "Mieszkalny" or b in RES_TAGS:
        kind = T.BLD_R
        dl = 5 if b == "apartments" or (b == "residential" and area > 500) else 2
    elif use in ("Handlowo-usługowy", "Biurowy") or b in COM_TAGS:
        kind, dl = T.BLD_C, 2
    elif use.startswith(("Produkcyjny", "Przemysłowy", "Zbiornik", "Transportu")) or b in IND_TAGS:
        kind, dl = T.BLD_I, 1
    elif use == "Inny niemieszkalny" and area < 120:
        kind, dl = T.OUTBUILDING, 1
    else:
        kind = {1: T.BLD_R, 2: T.BLD_C, 3: T.BLD_I}.get(zone, T.BLD_R)
        dl = 2
    return kind, min(30, levels or dl)


# ---------------------------------------------------------- eksport wektorów

POI_AMENITY = {"school": "school", "kindergarten": "school", "college": "school",
               "university": "school", "hospital": "health", "clinic": "health",
               "townhall": "civic", "library": "civic", "community_centre": "civic",
               "arts_centre": "civic", "theatre": "civic", "cinema": "civic",
               "place_of_worship": "church", "police": "police", "fire_station": "fire"}


def global_origin():
    """Róg siatki GZM (EPSG:2180), wyrównany do sektora, z zapasem jednego sektora."""
    b = json.loads((RAW / "gzm_boundaries.json").read_text(encoding="utf-8"))
    xs, ys = [], []
    for c in b.values():
        for r in c["rings"]:
            x, y = TO_PL.transform([p[0] for p in r], [p[1] for p in r])
            xs.extend(x)
            ys.extend(y)
    step = SECTOR * TILE
    return math.floor(min(xs) / step) * step - step, math.ceil(max(ys) / step) * step + step


def export_vectors(grid, boundary, areas, vec_lines, vec_bld, nodes, out_dir, origin):
    """Zapisuje geometrię OSM (globalne kafelki x10) do vec.bin, w sektorach SECTOR x SECTOR."""
    import random
    from shapely import simplify
    from shapely.geometry import box
    from shapely.prepared import prep

    minx, maxy = origin
    sec_m = SECTOR * TILE
    sectors = {}

    def sector(key):
        s_ = sectors.get(key)
        if s_ is None:
            s_ = sectors[key] = {"buildings": [], "areas": [], "lines": [], "trees": []}
        return s_

    def sec_range(x0, y0, x1, y1):
        """Sektory (sx, sy) przecinające prostokąt EPSG:2180."""
        sx0 = int((x0 - minx) // sec_m)
        sx1 = int((x1 - minx) // sec_m)
        sy0 = int((maxy - y1) // sec_m)
        sy1 = int((maxy - y0) // sec_m)
        return [(sx, sy) for sy in range(sy0, sy1 + 1) for sx in range(sx0, sx1 + 1)]

    def sec_box(key, pad=TILE):
        sx, sy = key
        return box(minx + sx * sec_m - pad, maxy - (sy + 1) * sec_m - pad,
                   minx + (sx + 1) * sec_m + pad, maxy - sy * sec_m + pad)
    clip = boundary.buffer(150)
    pclip = prep(clip)
    pbound = prep(boundary)

    def ring(coords, closed=True):
        pts = list(coords)
        if closed and len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        out = []
        for x, y in pts:
            out.append(int(round((x - minx) / TILE * 10)))
            out.append(int(round((maxy - y) / TILE * 10)))
        return out

    def oriented(flat):
        """Spójna orientacja: pole ze wzoru Gaussa w układzie kafelków > 0."""
        n = len(flat) // 2
        a = 0
        for i in range(n):
            x0, y0 = flat[2 * i], flat[2 * i + 1]
            j = (i + 1) % n
            x1, y1 = flat[2 * j], flat[2 * j + 1]
            a += x0 * y1 - x1 * y0
        if a < 0:
            pts = [(flat[2 * i], flat[2 * i + 1]) for i in range(n)][::-1]
            flat = [c for p in pts for c in p]
        return flat

    # budynki
    buildings = []
    for bid, kind, lv, g in vec_bld:
        polys = polygons_of(g)
        if not polys:
            continue
        p = max(polys, key=lambda q: q.area)
        p = simplify(p, 0.3)
        if p.is_empty or not isinstance(p, Polygon):
            continue
        outer = oriented(ring(p.exterior.coords))
        if len(outer) < 6:
            continue
        inner = 0
        if kind == T.BLD_R and lv <= 2 and p.area > 40:
            q = p.buffer(-1.6, join_style="mitre")
            if isinstance(q, Polygon) and not q.is_empty and q.area > 4:
                q = simplify(q, 0.3)
                inner = oriented(ring(q.exterior.coords))
                if len(inner) < 6:
                    inner = 0
        buildings.append([bid, kind, lv, bid % 4, outer, inner])
        n = len(outer) // 2
        cx = sum(outer[0::2]) / n / 10.0
        cy = sum(outer[1::2]) / n / 10.0
        sector((int(cx // SECTOR), int(cy // SECTOR)))["buildings"].append(buildings[-1])

    # obszary + drzewa (gęstość ograniczona do MAX_TREES na cały region)
    base_dens = {T.FOREST: 1 / 140.0, T.PARK: 1 / 450.0, T.CEMETERY: 1 / 600.0}
    expected = 0.0
    for tile, pred in GROUND_CLASSES:
        if tile in base_dens:
            expected += sum(g.area for t, g in areas
                            if "building" not in t and pred(t) and pclip.intersects(g)) * base_dens[tile]
    tree_scale = min(1.0, MAX_TREES / max(1.0, expected))
    area_out = []
    tree_pts = []
    rnd = random.Random(42)
    for tile, pred in GROUND_CLASSES:
        for t, g in areas:
            if "building" in t or not pred(t):
                continue
            if not pclip.intersects(g):
                continue
            g2 = g.intersection(clip)
            for p in polygons_of(g2):
                if p.area < 20:
                    continue
                p = simplify(p, 1.0)
                if p.is_empty or not isinstance(p, Polygon):
                    continue
                ext = ring(p.exterior.coords)
                holes = [ring(r.coords) for r in p.interiors if Polygon(r).area > 50]
                if len(ext) >= 6:
                    area_out.append([tile, ext, holes])
                    keys = sec_range(*p.bounds)
                    if len(keys) == 1:
                        sector(keys[0])["areas"].append([tile, ext, holes])
                    else:   # duży obszar: przycięty do każdego sektora (z zapasem 1 kafelka)
                        for key in keys:
                            part = p.intersection(sec_box(key))
                            for q in polygons_of(part):
                                if q.area < 1:
                                    continue
                                e2 = ring(q.exterior.coords)
                                h2 = [ring(r.coords) for r in q.interiors if Polygon(r).area > 50]
                                if len(e2) >= 6:
                                    sector(key)["areas"].append([tile, e2, h2])
                dens = base_dens.get(tile)
                dens = dens * tree_scale if dens else None
                if dens:
                    pp = prep(p)
                    n = int(p.area * dens)
                    bx0, by0, bx1, by1 = p.bounds
                    tries = 0
                    limit = n * 6 + 20
                    while n > 0 and tries < limit:
                        tries += 1
                        pt = Point(rnd.uniform(bx0, bx1), rnd.uniform(by0, by1))
                        if pp.contains(pt) and pbound.contains(pt):
                            tree_pts.append((pt.x, pt.y))
                            n -= 1
    for tags, pt in nodes:
        if tags.get("natural") == "tree" and pbound.contains(pt):
            tree_pts.append((pt.x, pt.y))
    trees = ring(tree_pts, closed=False)
    for i in range(0, len(trees), 2):
        sector((trees[i] // (SECTOR * 10), trees[i + 1] // (SECTOR * 10)))["trees"].extend(trees[i:i + 2])

    # linie
    line_out = []
    for cls, width, g in vec_lines:
        if not pclip.intersects(g):
            continue
        g2 = simplify(g.intersection(clip), 1.0)
        parts = [g2] if isinstance(g2, LineString) else list(getattr(g2, "geoms", []))
        for part in parts:
            if isinstance(part, LineString) and len(part.coords) >= 2:
                flat = ring(part.coords, closed=False)
                line_out.append([cls, width, flat])
                # kawałki po 6 punktów -> do każdego sektora, który przecina ich obwiednia (+3 kafelki)
                npt = len(flat) // 2
                start = 0
                while start < npt - 1:
                    end = min(npt, start + 6)
                    piece = flat[2 * start:2 * end]
                    xs_, ys_ = piece[0::2], piece[1::2]
                    pad = 30
                    for sy in range((min(ys_) - pad) // (SECTOR * 10), (max(ys_) + pad) // (SECTOR * 10) + 1):
                        for sx in range((min(xs_) - pad) // (SECTOR * 10), (max(xs_) + pad) // (SECTOR * 10) + 1):
                            sector((sx, sy))["lines"].append([cls, width, piece])
                    start = end - 1

    # POI
    pois = []
    seen = set()
    cands = [(t, g.representative_point()) for t, g in areas] + list(nodes)
    for t, pt in cands:
        typ = POI_AMENITY.get(t.get("amenity"))
        if t.get("tourism") == "museum":
            typ = "civic"
        name = t.get("name")
        if not typ or not name or name in seen or not pbound.contains(pt):
            continue
        seen.add(name)
        x, y = ring([(pt.x, pt.y)], closed=False)
        pois.append([x, y, typ, name])

    # plik: b"VEC2" | u32 długość indeksu | indeks JSON | bloki zlib(JSON) sektorów
    blobs = []
    index = {"sector": SECTOR, "sectors": {}, "pois": pois}
    off = 0
    for (sx, sy), data in sorted(sectors.items()):
        b = zlib.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9)
        index["sectors"][f"{sx},{sy}"] = [off, len(b)]
        blobs.append(b)
        off += len(b)
    head = json.dumps(index, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with open(out_dir / "vec.bin", "wb") as f:
        f.write(b"VEC2" + struct.pack("<I", len(head)) + head)
        for b in blobs:
            f.write(b)
    print(f"Wektory: {len(buildings)} budynków, {len(area_out)} obszarów, {len(line_out)} linii, "
          f"{len(trees) // 2} drzew, {len(pois)} POI, {len(sectors)} sektorów -> "
          f"{(out_dir / 'vec.bin').stat().st_size // 1024} KiB")


# -------------------------------------------------------------------- main

def load_raw(city):
    data, rels = [], []
    for name, out in (("osm.json", data), ("rel.json", rels)):
        path = RAW / city / name
        if not path.exists():
            sys.exit(f"Brak {path} - uruchom: python tools/extract_osm.py {city}")
        seen = set()
        for el in json.loads(path.read_text(encoding="utf-8"))["elements"]:
            k = (el["type"], el["id"])
            if k not in seen:
                seen.add(k)
                out.append(el)
    return data, rels


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    cities = args or ORDER
    for c in cities:
        if c not in CITIES:
            sys.exit(f"Nieznana gmina {c}; dostępne: {', '.join(ORDER)}")
    origin = global_origin()
    if "--index" in sys.argv:
        write_index(origin)
        return
    jobs = int(next((a.split("=")[1] for a in sys.argv if a.startswith("--jobs=")), "1"))
    if jobs > 1 and len(cities) > 1:
        # największe gminy najpierw - równomierne obciążenie procesów
        import subprocess
        sizes = {c: sum(f.stat().st_size for f in (RAW / c).glob("*.json")) for c in cities}
        queue = sorted(cities, key=lambda c: -sizes[c])
        running = []
        while queue or running:
            while queue and len(running) < jobs:
                c = queue.pop(0)
                log = open(RAW / c / "rasterize.log", "w", encoding="utf-8")
                running.append((c, log, subprocess.Popen([sys.executable, __file__, c], stdout=log,
                                                         stderr=subprocess.STDOUT)))
            for item in list(running):
                c, log, proc = item
                if proc.poll() is not None:
                    log.close()
                    running.remove(item)
                    status = "ok" if proc.returncode == 0 else f"BŁĄD {proc.returncode}"
                    print(f"  {CITIES[c]['name']}: {status}  ({len(queue)} w kolejce, {len(running)} w toku)",
                          flush=True)
            import time
            time.sleep(1)
        write_index(origin)
        return
    for c in cities:
        print(f"===== {CITIES[c]['name']} ({c})", flush=True)
        rasterize_city(c, origin)


def rasterize_city(city, origin):
    global MAX_TREES
    info = CITIES[city]
    out_dir = CITY_ASSETS / city
    out_dir.mkdir(parents=True, exist_ok=True)
    POPULATION = info["population"]
    data, rels = load_raw(city)

    boundary = None
    features = []  # (tags, geom, is_area)
    for el in rels:
        tags = el.get("tags", {})
        if tags.get("boundary") == "administrative":
            if tags.get("teryt:terc") == info["terc"]:
                boundary = rel_geom(el)
            continue
        g = rel_geom(el)
        if g is not None:
            features.append((tags, g, True))
    if boundary is None:
        sys.exit(f"Brak granicy gminy {city} w danych relacji")
    nodes = []
    for el in data:
        tags = el.get("tags", {})
        if el["type"] == "node":
            x, y = TO_PL.transform(el["lon"], el["lat"])
            nodes.append((tags, Point(x, y)))
        elif el["type"] == "way":
            g, is_area = way_geom(el)
            if g is not None and not g.is_empty:
                features.append((tags, g, is_area))
    print(f"Obiektów: {len(features)}, węzłów: {len(nodes)}")

    gx0, gy0 = origin
    bminx, bminy, bmaxx, bmaxy = boundary.bounds
    tx0 = (math.floor((bminx - gx0) / TILE) - MARGIN) // ALIGN * ALIGN
    ty0 = (math.floor((gy0 - bmaxy) / TILE) - MARGIN) // ALIGN * ALIGN
    tx1 = -(-(math.ceil((bmaxx - gx0) / TILE) + MARGIN) // ALIGN) * ALIGN
    ty1 = -(-(math.ceil((gy0 - bminy) / TILE) + MARGIN) // ALIGN) * ALIGN
    W, H = tx1 - tx0, ty1 - ty0
    minx, maxy = gx0 + tx0 * TILE, gy0 - ty0 * TILE
    grid = Grid(minx, maxy, W, H, ss=4 if W * H <= 1_500_000 else 2)
    MAX_TREES = int(60_000 * max(1.0, boundary.area / 165e6))
    print(f"Siatka {W} x {H} = {W * H} kafelków ({W * TILE / 1000:.1f} x {H * TILE / 1000:.1f} km), "
          f"położenie w GZM ({tx0}, {ty0})")

    names = [""]
    name_idx = {"": 0}

    def name_id(s):
        if not s:
            return 0
        if s not in name_idx:
            name_idx[s] = len(names)
            names.append(s)
        return name_idx[s]

    names_img = Image.new("I", (W, H), 0)
    names_draw = ImageDraw.Draw(names_img)

    terrain = np.full((H, W), T.EMPTY, dtype=np.uint8)
    height = np.zeros((H, W), dtype=np.uint8)

    areas = [(t, g) for t, g, a in features if a]
    lines = [(t, g) for t, g, a in features if not a]

    # --- podłoże
    for tile, pred in GROUND_CLASSES:
        geoms = [g for t, g in areas if "building" not in t and pred(t)]
        if not geoms:
            continue
        cov = mask_of(grid, geoms)
        terrain[cov >= 0.5] = tile
        for t, g in areas:
            if "building" not in t and pred(t) and t.get("name"):
                grid.draw_poly(names_draw, g, name_id(t["name"]), scale=1)
        print(f"  {T.NAMES_PL[tile]}: {int((cov >= 0.5).sum())} kafelków")

    # strefy z landuse (do klasyfikacji budynków "yes")
    zone_img, zd = grid.new("L", scale=1)
    for t, g in areas:
        z = LANDUSE_ZONE.get(t.get("landuse"))
        if z:
            grid.draw_poly(zd, g, z, scale=1)
    zone_map = np.asarray(zone_img)

    # --- rzeki i potoki
    water_lines = []
    for t, g in lines:
        ww = t.get("waterway")
        if ww in ("river", "canal"):
            water_lines.append(g.buffer(7))
        elif ww in ("stream", "ditch", "drain") and t.get("tunnel") not in ("yes", "culvert"):
            water_lines.append(g.buffer(3))
    if water_lines:
        cov = mask_of(grid, water_lines)
        terrain[cov >= 0.3] = T.WATER
    for t, g in lines:
        if t.get("waterway") in ("river", "canal") and t.get("name"):
            grid.draw_poly(names_draw, g.buffer(7), name_id(t["name"]), scale=1)

    # --- tory
    rails = [g.buffer(3.5) for t, g in lines
             if t.get("railway") in ("rail", "light_rail") and t.get("tunnel") != "yes"
             and t.get("service") not in ("yard",)]
    if rails:
        cov = mask_of(grid, rails)
        terrain[cov >= 0.3] = T.RAIL

    # --- drogi
    road_cov = {T.ROAD: [], T.ROAD_MAJOR: [], T.PLAZA: []}
    vec_lines = []
    for t, g in lines:
        ww = t.get("waterway")
        if ww in ("river", "canal"):
            vec_lines.append(("river", 14, g))
        elif ww in ("stream", "ditch", "drain") and t.get("tunnel") not in ("yes", "culvert"):
            vec_lines.append(("river", 5, g))
        elif t.get("railway") in ("rail", "light_rail") and t.get("tunnel") != "yes":
            vec_lines.append(("rail", 5, g))
    road_names = []
    for t, g in lines:
        hw = t.get("highway")
        if hw not in ROAD_WIDTH or t.get("tunnel") == "yes":
            continue
        if hw == "service" and t.get("service") in SKIP_SERVICE:
            continue
        width, tile = ROAD_WIDTH[hw]
        vec_lines.append(({T.ROAD_MAJOR: "major", T.ROAD: "road", T.PLAZA: "plaza"}[tile],
                          width, g))
        poly = g.buffer(width / 2, cap_style="flat")
        road_cov[tile].append(poly)
        if t.get("name"):
            road_names.append((width, poly, name_id(t["name"])))
    road_mask = np.zeros((H, W), dtype=bool)
    for tile in (T.ROAD, T.PLAZA, T.ROAD_MAJOR):
        if road_cov[tile]:
            cov = mask_of(grid, road_cov[tile])
            m = cov >= 0.3
            terrain[m] = tile
            road_mask |= m
            print(f"  {T.NAMES_PL[tile]}: {int(m.sum())} kafelków")

    # --- budynki
    bld_polys = []  # (tags, poly)
    for t, g in areas:
        if "building" in t and t.get("building") not in ("no", "entrance"):
            bld_polys.append((t, g))
    # usługi zaznaczone węzłem wewnątrz budynku (np. komisariat w kamienicy)
    from shapely.strtree import STRtree
    tree = STRtree([g for _, g in bld_polys])
    for tags, pt in nodes:
        am = tags.get("amenity")
        if am in ("police", "fire_station", "townhall", "library") or am in HEALTH_AM \
                or am in SCHOOL_AM:
            hits = list(tree.query(pt, predicate="intersects"))
            if not hits:  # punkt obok budynku: najbliższy w promieniu 30 m
                near = list(tree.query(pt.buffer(30)))
                if near:
                    hits = [min(near, key=lambda i: bld_polys[i][1].distance(pt))]
            for i in hits:
                bt = bld_polys[i][0]
                if am_priority(am) > am_priority(bt.get("amenity")):
                    bld_polys[i] = ({**bt, "amenity": am, "name": tags.get("name") or bt.get("name", "")},
                                    bld_polys[i][1])
    # budynki na terenie szkoły/szpitala dziedziczą funkcję
    campus = [(t["amenity"], g) for t, g in areas
              if t.get("amenity") in SCHOOL_AM | HEALTH_AM | {"police", "fire_station"}
              and "building" not in t]
    if campus:
        ctree = STRtree([g for _, g in campus])
        for i, (bt, bg) in enumerate(bld_polys):
            if "amenity" in bt or bt.get("building") in OUTBUILDING_TAGS:
                continue
            for j in ctree.query(bg.representative_point(), predicate="intersects"):
                bld_polys[i] = ({**bt, "amenity": campus[j][0]}, bg)
                break

    kinds = [T.BLD_R, T.BLD_C, T.BLD_I, T.SCHOOL, T.HEALTH, T.POLICE, T.FIRE, T.CHURCH,
             T.OUTBUILDING, T.CIVIC, T.POWER]
    kind_imgs = {k: grid.new() for k in kinds}
    lvl_img, lvl_draw = grid.new()
    centroids = []
    stats = {}
    vec_bld = []
    bld_img = Image.new("I", (W, H), 0)
    bld_draw = ImageDraw.Draw(bld_img)
    for t, g in bld_polys:
        area = g.area
        if area < 12:
            continue
        rp = g.representative_point()
        if not boundary.contains(rp):
            continue
        tx, ty = grid.tile_of(rp.x, rp.y)
        zone = int(zone_map[ty, tx]) if 0 <= tx < W and 0 <= ty < H else 0
        kind, lv = classify_building(t, area, zone)
        stats[kind] = stats.get(kind, 0) + 1
        grid.draw_poly(kind_imgs[kind][1], g, 255)
        grid.draw_poly(lvl_draw, g, min(lv, 63))
        bid = len(vec_bld) + 1
        vec_bld.append((bid, kind, lv, g))
        grid.draw_poly(bld_draw, g, bid, scale=1)
        centroids.append((tx, ty, kind, lv, bid))
        nm = t.get("name") or ""
        if not nm and t.get("addr:street") and t.get("addr:housenumber"):
            nm = f"{t['addr:street']} {t['addr:housenumber']}"
        if nm:
            grid.draw_poly(names_draw, g, name_id(nm), scale=1)

    covs = np.stack([grid.coverage(kind_imgs[k][0]) for k in kinds])
    total = covs.sum(axis=0)
    best = np.asarray(kinds, dtype=np.uint8)[covs.argmax(axis=0)]
    lv_arr = np.asarray(lvl_img, dtype=np.uint8).reshape(H, grid.ss, W, grid.ss).max(axis=(1, 3))
    bmask = (total >= 0.35) & (~road_mask | (total >= 0.7))
    # usługi publiczne mają pierwszeństwo przed sąsiednią zabudową
    for k in (T.SCHOOL, T.HEALTH, T.POLICE, T.FIRE):
        ck = covs[kinds.index(k)]
        pri = bmask & (ck >= 0.25)
        best[pri] = k
    service = {T.SCHOOL, T.HEALTH, T.POLICE, T.FIRE}
    bld_arr = np.asarray(bld_img, dtype=np.int64).copy()
    for tx, ty, kind, lv, bid in centroids:  # każdy budynek ma co najmniej 1 kafelek
        if not (0 <= tx < W and 0 <= ty < H):
            continue
        if kind in service or (not bmask[ty, tx] and not road_mask[ty, tx]):
            bmask[ty, tx] = True
            best[ty, tx] = kind
            lv_arr[ty, tx] = max(lv_arr[ty, tx], lv)
            bld_arr[ty, tx] = bid
    terrain[bmask] = best[bmask]
    height[bmask] = np.maximum(lv_arr[bmask], 1) | T.HISTORIC
    print("  Budynki (obiekty):", {T.NAMES_PL[k]: v for k, v in sorted(stats.items())})

    # nazwy ulic na końcu (nadpisują)
    for width, poly, nid in sorted(road_names, key=lambda r: r[0]):
        grid.draw_poly(names_draw, poly, nid, scale=1)

    # --- granica gminy
    bcov = mask_of(grid, [boundary])
    terrain[bcov < 0.5] = T.OUT
    height[bcov < 0.5] = 0

    names_arr = np.asarray(names_img, dtype=np.int64).clip(0, 65535).astype("<u2")
    names_arr[terrain == T.OUT] = 0
    is_bld = np.isin(terrain, list(T.BUILDINGS))
    bld_arr = np.where(is_bld, bld_arr, 0).clip(0, 65535).astype("<u2")

    # --- kalibracja symulacji
    lv = (height & T.LEVEL_MASK).astype(np.int64)
    sum_r = int(lv[terrain == T.BLD_R].sum())
    sum_c = int(lv[terrain == T.BLD_C].sum())
    sum_i = int(lv[terrain == T.BLD_I].sum())
    k_r = POPULATION / max(1, sum_r)
    k_c = 0.22 * POPULATION / max(1, sum_c)
    k_i = 0.18 * POPULATION / max(1, sum_i)

    # punkt startowy kamery: ulica/plac startowy gminy (albo jej środek)
    c0 = boundary.representative_point()
    start = grid.tile_of(c0.x, c0.y)
    for t, g in areas + lines:
        if t.get("name") == info["start_street"] and (t.get("highway") or t.get("place")) \
                and boundary.contains(g.centroid):
            c = g.centroid
            start = grid.tile_of(c.x, c.y)
            break

    counts = {T.NAMES_PL[k]: int((terrain == k).sum()) for k in range(T.COUNT)
              if (terrain == k).any()}
    from shapely import simplify
    outline = simplify(boundary, 60.0)
    rings = []
    for poly in polygons_of(outline):
        xs_, ys_ = poly.exterior.coords.xy
        rings.append([[round((x - gx0) / TILE), round((gy0 - y) / TILE)] for x, y in zip(xs_, ys_)])
    meta = {
        "id": city, "title": info["name"],
        "x": tx0, "y": ty0, "width": W, "height": H, "tile_m": TILE,
        "origin_epsg2180": [minx, maxy], "gzm_origin_epsg2180": list(origin),
        "start": [start[0] + tx0, start[1] + ty0],
        "population": POPULATION,
        "sum_r": sum_r, "sum_c": sum_c, "sum_i": sum_i,
        "k_r": k_r, "k_c": k_c, "k_i": k_i,
        "area_km2": round(float(boundary.area) / 1e6, 1),
        "outline": rings,
        "buildings": int(len(vec_bld)),
        "counts": counts,
        "names": names,
        "attribution": "Dane mapy © OpenStreetMap contributors (ODbL)",
    }
    blob = terrain.tobytes() + height.tobytes() + names_arr.tobytes() + bld_arr.tobytes()
    (out_dir / "map.bin").write_bytes(zlib.compress(blob, 9))
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    print(f"Zapisano mapę ({(out_dir / 'map.bin').stat().st_size // 1024} KiB) i meta ({len(names)} nazw)")
    print(f"Suma kondygnacji R/C/I: {sum_r}/{sum_c}/{sum_i}; k_r={k_r:.2f} k_c={k_c:.2f} k_i={k_i:.2f}")

    export_vectors(grid, boundary, areas, vec_lines, vec_bld, nodes, out_dir, origin)

    write_index(origin)


def write_index(origin):
    """Indeks gmin (menu gry) odtwarzany z plików meta - bezpieczny przy wielu procesach."""
    cities = {}
    for c in ORDER:
        mp = CITY_ASSETS / c / "meta.json"
        if not mp.exists():
            continue
        m = json.loads(mp.read_text(encoding="utf-8"))
        cities[c] = {"title": m["title"], "population": m["population"], "area_km2": m["area_km2"],
                     "x": m["x"], "y": m["y"], "width": m["width"], "height": m["height"],
                     "outline": m.get("outline", []), "buildings": m.get("buildings", 0)}
    index = {"tile_m": TILE, "sector": SECTOR, "origin_epsg2180": list(origin), "cities": cities}
    tmp = CITY_ASSETS / f"index.{os_getpid()}.tmp"
    tmp.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CITY_ASSETS / "index.json")


def os_getpid():
    import os
    return os.getpid()


if __name__ == "__main__":
    main()
