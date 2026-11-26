"""Dane o gminach GZM do menu gry: GUS Bank Danych Lokalnych + Wikidata + dane gry.

Źródła:
  * GUS, Bank Danych Lokalnych (https://bdl.stat.gov.pl/api/v1) - ludność, powierzchnia,
    struktura wieku, ruch naturalny, migracje, budżet, mieszkania, firmy, lasy, drogi rowerowe...
  * Wikidata (via tag wikidata granicy gminy w OSM) - wysokość n.p.m., herb (Wikimedia Commons)
  * dane gry: budynki OSM, przystanki ZTM, stacje kolejowe, linie

Użycie:   python tools/fetch_stats.py [--force]
Wyjście:  app/assets/cities/stats.json, app/assets/cities/<gmina>/herb.png
"""
import datetime
import json
import pathlib
import sys
import time
import urllib.parse
import zlib

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from regions import CITIES, ORDER  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "bdl"
ASSETS = ROOT / "app" / "assets"
CITY_ASSETS = ASSETS / "cities"
API = "https://bdl.stat.gov.pl/api/v1"
UA = {"User-Agent": "simgzm-game/0.3 (educational city-builder; data for game menu)"}
YEARS = list(range(datetime.date.today().year - 6, datetime.date.today().year + 1))

# klucz: (id zmiennej BDL, sposób łączenia dla zestawu gmin)
#   sum - suma; pop - średnia ważona ludnością; area - średnia ważona powierzchnią
VARS = {
    "pop": (72305, "sum"),
    "men": (72300, "sum"),
    "area": (2018, "sum"),
    "pop_change": (458603, "pop"),
    "age_pre": (60567, "pop"),
    "age_work": (60566, "pop"),
    "age_post": (60565, "pop"),
    "births": (450540, "pop"),
    "deaths": (450541, "pop"),
    "natural": (450551, "pop"),
    "migration": (1365239, "pop"),
    "income": (76037, "sum"),
    "regon": (60530, "pop"),
    "flats_new": (747060, "pop"),
    "flats": (410600, "pop"),
    "flat_area": (60573, "pop"),
    "forest": (194828, "area"),
    "urban": (1725015, "pop"),
    "bike": (288080, "sum"),
    "preschool": (458614, "pop"),
    "energy": (634118, "pop"),
}


def log(*a):
    print(*a, flush=True)


def get(url, params=None, cache=None, force=False, tries=5):
    if cache is not None and cache.exists() and not force:
        return json.loads(cache.read_text(encoding="utf-8"))
    delay = 5
    for _ in range(tries):
        r = requests.get(url, params=params, headers=UA, timeout=60)
        if r.status_code == 429 or r.status_code >= 500:   # limit zapytań / chwilowy błąd API
            log(f"    API: HTTP {r.status_code}, czekam {delay} s ...")
            time.sleep(delay)
            delay = min(delay * 2, 120)
            continue
        r.raise_for_status()
        data = r.json()
        if cache is not None:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        time.sleep(1.0)
        return data
    raise RuntimeError(f"API nie odpowiada: {url}")


def by_variable(vid, force):
    """Jedna zmienna dla wszystkich gmin województwa śląskiego: {id jednostki: wartości}."""
    out = {}
    page = 0
    while True:
        data = get(f"{API}/data/by-variable/{vid}",
                   {"unit-parent-id": "012400000000", "unit-level": 6, "year": YEARS,
                    "format": "json", "lang": "pl", "page-size": 100, "page": page},
                   RAW / "vars" / f"{vid}_{page}.json", force, tries=20)
        for r in data.get("results", []):
            out[r["id"]] = r["values"]
        if "next" not in data.get("links", {}):
            return out
        page += 1


def unit_ids(rows_by_unit):
    """Gmina GZM -> id jednostki BDL (koniec id = TERC bez województwa: powiat, gmina, typ)."""
    out = {}
    for cid in ORDER:
        want = CITIES[cid]["terc"][2:]
        hits = [u for u in rows_by_unit if u[2:4] == "24" and u.endswith(want)]
        if len(hits) != 1:
            raise SystemExit(f"{CITIES[cid]['name']}: {len(hits)} jednostek BDL pasuje do TERC")
        out[cid] = hits[0]
    return out


def latest(values):
    vals = [(int(v["year"]), v["val"]) for v in values if v.get("val") is not None]
    return max(vals) if vals else None


def wikidata(force):
    """Wysokość n.p.m. i herb z Wikidata (id z tagu wikidata granicy gminy w OSM)."""
    qids = qid_map()
    if not qids:
        return {}
    values = " ".join(f"wd:{q}" for q in qids.values())
    query = f"""SELECT ?item ?elev ?herb WHERE {{
      VALUES ?item {{ {values} }}
      OPTIONAL {{ ?item wdt:P2044 ?elev }}
      OPTIONAL {{ ?item wdt:P94 ?herb }}
    }}"""
    data = get("https://query.wikidata.org/sparql", {"query": query, "format": "json"},
               RAW / "wikidata.json", force)
    by_q = {}
    for b in data["results"]["bindings"]:
        q = b["item"]["value"].rsplit("/", 1)[-1]
        d = by_q.setdefault(q, {})
        if "elev" in b and "elev" not in d:
            d["elev"] = round(float(b["elev"]["value"]))
        if "herb" in b and "herb" not in d:
            d["herb"] = b["herb"]["value"]
    return {cid: by_q.get(q, {}) | {"qid": q} for cid, q in qids.items()}


def qid_map():
    """Tag wikidata granic gmin z pliku PBF (pyosmium) - zapamiętany w data/raw/bdl/qids.json."""
    path = RAW / "qids.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    try:
        import osmium
    except ImportError:
        log("Brak pyosmium - pomijam Wikidata")
        return {}
    pbf = ROOT / "data" / "raw" / "pbf" / "slaskie-latest.osm.pbf"
    if not pbf.exists():
        log("Brak pliku PBF - pomijam Wikidata")
        return {}
    terc = {CITIES[c]["terc"]: c for c in ORDER}
    out = {}
    for r in osmium.FileProcessor(str(pbf), osmium.osm.RELATION).with_filter(osmium.filter.KeyFilter("teryt:terc")):
        t = r.tags
        if t.get("boundary") == "administrative" and t.get("teryt:terc") in terc and t.get("wikidata"):
            out[terc[t["teryt:terc"]]] = t["wikidata"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out), encoding="utf-8")
    return out


def herb_png(cid, url, force):
    dst = CITY_ASSETS / cid / "herb.png"
    if dst.exists() and not force:
        return True
    name = urllib.parse.unquote(url.rsplit("/", 1)[-1])
    thumb = "https://commons.wikimedia.org/wiki/Special:FilePath/" + urllib.parse.quote(name) + "?width=56"
    for _ in range(3):
        try:
            r = requests.get(thumb, headers=UA, timeout=60)
            if r.status_code == 200 and r.content[:4] == b"\x89PNG":
                dst.write_bytes(r.content)
                time.sleep(0.3)
                return True
            if r.status_code == 429:
                time.sleep(5)
                continue
            return False
        except requests.RequestException:
            time.sleep(2)
    return False


def transit_counts():
    """Przystanki ZTM, stacje kolejowe i linie w każdej gminie (numer gminy przy przystanku)."""
    out = {c: {"stops": 0, "stations": 0, "lines": set(), "rail_lines": set()} for c in ORDER}
    order = list(json.loads((CITY_ASSETS / "index.json").read_text(encoding="utf-8"))["cities"])
    for name, rail in (("bus.bin", False), ("rail.bin", True)):
        p = ASSETS / "transit" / name
        if not p.exists():
            continue
        data = json.loads(zlib.decompress(p.read_bytes()))
        city_of = {}
        for i, s in enumerate(data["stops"]):
            num = s[3]
            if num and 0 < num <= len(order):
                cid = order[num - 1]
                city_of[i] = cid
                out[cid]["stations" if rail else "stops"] += 1
        for r, _flat, stops in data["patterns"]:
            num = data["routes"][r][0]
            for s, _d in stops:
                if s >= 0 and s in city_of:
                    out[city_of[s]]["rail_lines" if rail else "lines"].add(num)
    return out


def combine(rows):
    """Wartości zestawu gmin: sumy lub średnie ważone (ludnością / powierzchnią)."""
    out = {}
    for key, (_vid, how) in VARS.items():
        num = den = 0.0
        years = []
        for r in rows:
            v = r.get(key)
            if v is None:
                continue
            years.append(v[1])
            if how == "sum":
                num += v[0]
            else:
                w = (r.get("pop") if how == "pop" else r.get("area")) or [0]
                num += v[0] * w[0]
                den += w[0]
        if not years:
            continue
        val = num if how == "sum" else (num / den if den else None)
        if val is not None:
            out[key] = [round(val, 2), max(years)]
    for k in ("buildings", "stops", "stations"):
        out[k] = sum(r.get(k, 0) for r in rows)
    out["lines"] = len(set().union(*(set(r.get("line_set", [])) for r in rows)))
    out["rail_lines"] = len(set().union(*(set(r.get("rail_set", [])) for r in rows)))
    return out


def main():
    force = "--force" in sys.argv
    index = json.loads((CITY_ASSETS / "index.json").read_text(encoding="utf-8"))
    tc = transit_counts()
    wd = wikidata(force)
    cities = {}
    data = {}
    for key, (vid, _how) in VARS.items():
        data[key] = by_variable(vid, force)
        log(f"  zmienna {vid} ({key}): {len(data[key])} jednostek")
    units = unit_ids(data["pop"])
    for cid in ORDER:
        unit = units[cid]
        row = {"bdl": unit}
        for key in VARS:
            v = latest(data[key].get(unit, []))
            if v:
                row[key] = [v[1], v[0]]
        row["buildings"] = index["cities"].get(cid, {}).get("buildings", 0)
        row["stops"] = tc[cid]["stops"]
        row["stations"] = tc[cid]["stations"]
        row["line_set"] = sorted(tc[cid]["lines"])
        row["rail_set"] = sorted(tc[cid]["rail_lines"])
        row["lines"] = len(tc[cid]["lines"])
        row["rail_lines"] = len(tc[cid]["rail_lines"])
        w = wd.get(cid, {})
        if "elev" in w:
            row["elev"] = w["elev"]
        if w.get("herb") and herb_png(cid, w["herb"], force):
            row["herb"] = True
        if w.get("qid"):
            row["wikidata"] = w["qid"]
        terc = CITIES[cid]["terc"]
        row["kind"] = ("miasto na prawach powiatu" if int(terc[2:4]) >= 61 else
                       {"1": "gmina miejska", "2": "gmina wiejska", "3": "gmina miejsko-wiejska"}[terc[-1]])
        cities[cid] = row
        pop = row.get("pop", [0, 0])
        log(f"  {CITIES[cid]['name']:22s} {unit}  ludność {pop[0]:>8,} ({pop[1]})  "
            f"pow. {row.get('area', ['?'])[0]} km²  herb {'tak' if row.get('herb') else '-'}".replace(",", " "))
    gzm = combine(list(cities.values()))
    for r in cities.values():      # listy linii potrzebne tylko do agregatów
        r.pop("line_set", None)
        r.pop("rail_set", None)
    years = sorted({v[1] for r in cities.values() for k, v in r.items()
                    if k in VARS and isinstance(v, list)})
    out = {
        "source": "GUS, Bank Danych Lokalnych; Wikidata; OpenStreetMap; ZTM GZM; PKP PLK",
        "fetched": datetime.date.today().isoformat(),
        "years": [years[0], years[-1]] if years else [],
        "vars": {k: {"bdl": v, "agg": h} for k, (v, h) in VARS.items()},
        "cities": cities,
        "gzm": gzm,
    }
    (CITY_ASSETS / "stats.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    log(f"GZM: ludność {gzm.get('pop', [0])[0]:,.0f}, powierzchnia {gzm.get('area', [0])[0]:.1f} km², "
        f"lata danych {out['years']}".replace(",", " "))
    log(f"Zapisano {CITY_ASSETS / 'stats.json'}")


if __name__ == "__main__":
    main()
