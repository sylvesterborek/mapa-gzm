"""Pobiera dane OpenStreetMap dla miasta z Overpass API.

Użycie:   python tools/fetch_osm.py <miasto> [--force]     (miasto: czeladz, katowice)
Wynik:    data/raw/<miasto>/osm.json  (linie i węzły z geometrią)
          data/raw/<miasto>/rel.json  (granica gminy i multipoligony)

Duże miasta pobierane są w kafelkach (Overpass nie przyjmie całości naraz),
a wyniki są łączone bez duplikatów. Dane © OpenStreetMap contributors (ODbL).
"""
import json
import math
import pathlib
import sys
import time

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from regions import CITIES  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
UA = {"User-Agent": "simcity-czeladz-game/0.1 (educational)"}
TILE_DEG = 0.05          # bok kafelka zapytania (ok. 5 km)
PAD_DEG = 0.004          # zapas wokół granicy gminy

HIGHWAYS = ("motorway|trunk|primary|secondary|tertiary|unclassified|residential|"
            "living_street|service|pedestrian")
AMENITY = ("school|kindergarten|college|university|hospital|clinic|doctors|nursing_home|"
           "social_facility|dentist|grave_yard|police|fire_station|townhall|library|"
           "community_centre|arts_centre|theatre|cinema|place_of_worship|courthouse|"
           "post_office|social_centre")


def ways_query(bbox):
    return f"""
[out:json][timeout:300][bbox:{bbox}];
(
  way["highway"~"^({HIGHWAYS})(_link)?$"];
  way["railway"~"^(rail|tram|light_rail)$"];
  way["building"];
  way["landuse"];
  way["leisure"];
  way["natural"];
  way["waterway"];
  way["amenity"~"^(parking|{AMENITY})$"];
  way["power"="plant"];
  node["amenity"~"^({AMENITY})$"];
  node["tourism"="museum"];
);
out geom;
"""


def rels_query(terc, bbox):
    return f"""
[out:json][timeout:300][bbox:{bbox}];
(
  rel["boundary"="administrative"]["teryt:terc"="{terc}"];
  rel["building"];
  rel["landuse"];
  rel["leisure"];
  rel["natural"];
  rel["amenity"];
);
out geom;
"""


def run(query):
    delay = 10
    for attempt in range(1, 7):
        for url in ENDPOINTS:
            try:
                r = requests.post(url, data={"data": query}, headers=UA, timeout=400)
            except requests.RequestException as e:
                print(f"  [{attempt}] {url}: {type(e).__name__}", flush=True)
                continue
            if r.status_code == 200:
                try:
                    data = r.json()
                except ValueError:
                    print(f"  [{attempt}] {url}: odpowiedź nie jest JSON-em", flush=True)
                    continue
                if "remark" in data and "error" in data["remark"].lower():
                    print(f"  [{attempt}] {url}: {data['remark'][:100]}", flush=True)
                    continue
                return data
            print(f"  [{attempt}] {url}: HTTP {r.status_code}", flush=True)
        print(f"  serwery zajęte, czekam {delay} s ...", flush=True)
        time.sleep(delay)
        delay = min(delay * 2, 120)
    raise SystemExit("Nie udało się pobrać danych z Overpass API")


def boundary_bounds(terc):
    q = f'[out:json][timeout:60];rel["boundary"="administrative"]["teryt:terc"="{terc}"];out tags bb;'
    b = run(q)["elements"][0]["bounds"]
    return b["minlat"], b["minlon"], b["maxlat"], b["maxlon"]


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args or args[0] not in CITIES:
        raise SystemExit(f"Użycie: python tools/fetch_osm.py <{'|'.join(CITIES)}> [--force]")
    key = args[0]
    city = CITIES[key]
    force = "--force" in sys.argv
    raw = ROOT / "data" / "raw" / key
    raw.mkdir(parents=True, exist_ok=True)
    out_ways, out_rels = raw / "osm.json", raw / "rel.json"
    if out_ways.exists() and out_rels.exists() and not force:
        print(f"Cache istnieje: {raw} (użyj --force aby pobrać ponownie)")
        return

    print(f"Granica gminy {city['name']} (TERYT {city['terc']}) ...", flush=True)
    s, w, n, e = boundary_bounds(city["terc"])
    s, w, n, e = s - PAD_DEG, w - PAD_DEG, n + PAD_DEG, e + PAD_DEG
    bbox = f"{s:.5f},{w:.5f},{n:.5f},{e:.5f}"
    print(f"  bbox {bbox}", flush=True)

    if not out_rels.exists() or force:
        print("Relacje (granica, multipoligony) ...", flush=True)
        rels = run(rels_query(city["terc"], bbox))
        out_rels.write_text(json.dumps(rels, ensure_ascii=False), encoding="utf-8")
        print(f"  {len(rels['elements'])} relacji", flush=True)

    ny = max(1, math.ceil((n - s) / TILE_DEG))
    nx = max(1, math.ceil((e - w) / (TILE_DEG * 1.5)))
    seen = set()
    elements = []
    tiles_dir = raw / "tiles"
    tiles_dir.mkdir(exist_ok=True)
    for iy in range(ny):
        for ix in range(nx):
            ts = s + (n - s) * iy / ny
            tn = s + (n - s) * (iy + 1) / ny
            tw = w + (e - w) * ix / nx
            te = w + (e - w) * (ix + 1) / nx
            tile_file = tiles_dir / f"{iy}_{ix}.json"
            if tile_file.exists() and not force:
                data = json.loads(tile_file.read_text(encoding="utf-8"))
            else:
                print(f"Kafelek {iy * nx + ix + 1}/{nx * ny} ...", flush=True)
                data = run(ways_query(f"{ts:.5f},{tw:.5f},{tn:.5f},{te:.5f}"))
                tile_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            for el in data["elements"]:
                k = (el["type"], el["id"])
                if k not in seen:
                    seen.add(k)
                    elements.append(el)
            print(f"  razem {len(elements)} elementów", flush=True)
    out_ways.write_text(json.dumps({"elements": elements}, ensure_ascii=False), encoding="utf-8")
    for f in tiles_dir.glob("*.json"):
        f.unlink()
    tiles_dir.rmdir()
    print(f"Zapisano {out_ways} ({out_ways.stat().st_size // 1024 // 1024} MB)")


if __name__ == "__main__":
    main()
