"""Wycina dane OSM dla gmin Metropolii GZM z pliku Geofabrik (województwo śląskie).

Zamiast setek zapytań do Overpass: jeden plik .osm.pbf przetwarzany lokalnie (pyosmium).
Wynik ma ten sam format co tools/fetch_osm.py (JSON jak z Overpass "out geom"), więc
tools/rasterize.py czyta go bez zmian.

Użycie:   python tools/extract_osm.py [miasto ...] [--download]
Wejście:  data/raw/pbf/slaskie-latest.osm.pbf  (https://download.geofabrik.de/europe/poland/)
Wyjście:  data/raw/<miasto>/osm.json, rel.json
          data/raw/gzm_boundaries.json   (granice gmin, lat/lon - menu gry, siatka)

Dane © OpenStreetMap contributors, licencja ODbL.
"""
import json
import pathlib
import re
import sys
import time

import osmium

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from regions import CITIES, ORDER  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
PBF = RAW / "pbf" / "slaskie-latest.osm.pbf"
URL = "https://download.geofabrik.de/europe/poland/slaskie-latest.osm.pbf"
PAD_DEG = 0.004
GRID_DEG = 0.05

HIGHWAY_RE = re.compile(r"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|"
                        r"living_street|service|pedestrian)(_link)?$")
RAILWAY = {"rail", "tram", "light_rail"}
AMENITY = {"school", "kindergarten", "college", "university", "hospital", "clinic", "doctors",
           "nursing_home", "social_facility", "dentist", "grave_yard", "police", "fire_station",
           "townhall", "library", "community_centre", "arts_centre", "theatre", "cinema",
           "place_of_worship", "courthouse", "post_office", "social_centre"}
AREA_KEYS = ("building", "landuse", "leisure", "natural", "amenity")


def log(*a):
    print(*a, flush=True)


def way_wanted(t):
    hw = t.get("highway")
    if hw and HIGHWAY_RE.match(hw):
        return True
    if t.get("railway") in RAILWAY:
        return True
    for k in ("building", "landuse", "leisure", "natural", "waterway"):
        if k in t:
            return True
    am = t.get("amenity")
    if am == "parking" or am in AMENITY:
        return True
    return t.get("power") == "plant"


def node_wanted(t):
    return t.get("amenity") in AMENITY or t.get("tourism") == "museum"


def tags_of(o):
    return {t.k: t.v for t in o.tags}


class Router:
    """Przypisanie obiektu (bbox w stopniach) do gmin, których bbox (+zapas) go przecina."""

    def __init__(self, bboxes):
        self.bboxes = bboxes
        self.grid = {}
        for cid, (s, w, n, e) in bboxes.items():
            for gy in range(int(s // GRID_DEG), int(n // GRID_DEG) + 1):
                for gx in range(int(w // GRID_DEG), int(e // GRID_DEG) + 1):
                    self.grid.setdefault((gx, gy), []).append(cid)

    def cities(self, s, w, n, e):
        out = set()
        for gy in range(int(s // GRID_DEG), int(n // GRID_DEG) + 1):
            for gx in range(int(w // GRID_DEG), int(e // GRID_DEG) + 1):
                for cid in self.grid.get((gx, gy), ()):
                    bs, bw, bn, be = self.bboxes[cid]
                    if s <= bn and n >= bs and w <= be and e >= bw:
                        out.add(cid)
        return out


class Writer:
    """Strumieniowy zapis {"elements": [...]} do wielu plików naraz."""

    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.tmp = path.with_suffix(".part")
        self.path = path
        self.f = open(self.tmp, "w", encoding="utf-8")
        self.f.write('{"elements":[')
        self.n = 0

    def add(self, el):
        if self.n:
            self.f.write(",")
        self.f.write(json.dumps(el, ensure_ascii=False, separators=(",", ":")))
        self.n += 1

    def close(self):
        self.f.write("]}")
        self.f.close()
        self.tmp.replace(self.path)


def ring_geom(ring):
    return [{"lat": round(n.lat, 7), "lon": round(n.lon, 7)} for n in ring]


def area_members(a):
    members = []
    for outer in a.outer_rings():
        members.append({"type": "way", "role": "outer", "geometry": ring_geom(outer)})
        for inner in a.inner_rings(outer):
            members.append({"type": "way", "role": "inner", "geometry": ring_geom(inner)})
    return members


def boundaries(cities):
    """Granice gmin (pierścienie lat/lon) z relacji boundary=administrative + teryt:terc."""
    want = {CITIES[c]["terc"]: c for c in cities}
    out = {}
    fp = osmium.FileProcessor(str(PBF)).with_areas(osmium.filter.KeyFilter("boundary")) \
        .with_filter(osmium.filter.EntityFilter(osmium.osm.AREA))
    for a in fp:
        if a.from_way():
            continue
        t = a.tags
        if t.get("boundary") != "administrative" or t.get("teryt:terc") not in want:
            continue
        cid = want[t["teryt:terc"]]
        out[cid] = {"name": CITIES[cid]["name"], "relation": a.orig_id(), "wikidata": t.get("wikidata"),
                    "rings": [[(round(n.lon, 6), round(n.lat, 6)) for n in r] for r in a.outer_rings()]}
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    cities = args or ORDER
    for c in cities:
        if c not in CITIES:
            sys.exit(f"Nieznana gmina {c}; dostępne: {', '.join(ORDER)}")
    if "--download" in sys.argv or not PBF.exists():
        import requests
        PBF.parent.mkdir(parents=True, exist_ok=True)
        log(f"Pobieram {URL} ...")
        with requests.get(URL, timeout=1800, stream=True,
                          headers={"User-Agent": "simcity-gzm-game/0.2 (educational)"}) as r:
            r.raise_for_status()
            with open(PBF, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)

    t0 = time.time()
    bpath = RAW / "gzm_boundaries.json"
    known = json.loads(bpath.read_text(encoding="utf-8")) if bpath.exists() else {}
    missing = [c for c in ORDER if c not in known]
    if missing:
        log(f"Granice gmin ({len(missing)}) ...")
        known.update(boundaries(missing))
        bpath.write_text(json.dumps({c: known[c] for c in ORDER if c in known}, ensure_ascii=False),
                         encoding="utf-8")
    lost = [c for c in cities if c not in known]
    if lost:
        sys.exit(f"Brak granic w pliku PBF: {lost}")
    bboxes = {}
    for c in cities:
        lons = [p[0] for r in known[c]["rings"] for p in r]
        lats = [p[1] for r in known[c]["rings"] for p in r]
        bboxes[c] = (min(lats) - PAD_DEG, min(lons) - PAD_DEG, max(lats) + PAD_DEG, max(lons) + PAD_DEG)
    router = Router(bboxes)
    log(f"  {time.time() - t0:.0f} s")

    terc = {CITIES[c]["terc"] for c in cities}
    ways = {c: Writer(RAW / c / "osm.json") for c in cities}
    rels = {c: Writer(RAW / c / "rel.json") for c in cities}
    n_way = n_node = n_rel = 0
    log("Obiekty (węzły, linie, multipoligony) ...")
    fp = osmium.FileProcessor(str(PBF)).with_areas(osmium.filter.KeyFilter("boundary", *AREA_KEYS))
    for o in fp:
        if o.is_node():
            if not o.tags:
                continue
            t = tags_of(o)
            if not node_wanted(t) or not o.location.valid():
                continue
            lat, lon = o.location.lat, o.location.lon
            for c in router.cities(lat, lon, lat, lon):
                ways[c].add({"type": "node", "id": o.id, "lat": round(lat, 7), "lon": round(lon, 7), "tags": t})
                n_node += 1
        elif o.is_way():
            if not o.tags:
                continue
            t = tags_of(o)
            if not way_wanted(t):
                continue
            try:
                geom = [{"lat": round(n.lat, 7), "lon": round(n.lon, 7)} for n in o.nodes]
            except osmium.InvalidLocationError:
                continue
            if len(geom) < 2:
                continue
            lats = [g["lat"] for g in geom]
            lons = [g["lon"] for g in geom]
            cs = router.cities(min(lats), min(lons), max(lats), max(lons))
            if not cs:
                continue
            el = {"type": "way", "id": o.id, "tags": t, "geometry": geom}
            for c in cs:
                ways[c].add(el)
                n_way += 1
        elif o.is_area():
            if o.from_way():
                continue
            t = tags_of(o)
            if t.get("boundary") == "administrative":
                if t.get("teryt:terc") not in terc:
                    continue
            elif not any(k in t for k in AREA_KEYS):
                continue
            members = area_members(o)
            if not members:
                continue
            lats = [g["lat"] for m in members for g in m["geometry"]]
            lons = [g["lon"] for m in members for g in m["geometry"]]
            cs = router.cities(min(lats), min(lons), max(lats), max(lons))
            if not cs:
                continue
            el = {"type": "relation", "id": o.orig_id(), "tags": t, "members": members}
            for c in cs:
                rels[c].add(el)
                n_rel += 1
    for w in list(ways.values()) + list(rels.values()):
        w.close()
    log(f"Zapisano: {n_way} linii, {n_node} węzłów, {n_rel} relacji (z powtórzeniami między gminami) "
        f"w {time.time() - t0:.0f} s")
    for c in cities:
        mb = (RAW / c / "osm.json").stat().st_size / 1e6
        log(f"  {c:15s} {ways[c].n:8d} el. {mb:7.1f} MB, relacji {rels[c].n}")


if __name__ == "__main__":
    main()
