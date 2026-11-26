"""Pobiera rozkład jazdy ZTM GZM (GTFS) i przelicza go do siatki kafelków metropolii.

Źródło: otwartedane.metropoliagzm.pl - "Rozkłady jazdy i lokalizacja przystanków
GTFS - wersja rozszerzona", licencja CC BY. Każdy plik ZIP obejmuje jeden dzień;
pobieramy dni potrzebne dla trzech typów rozkładu: dzień roboczy, sobota, niedziela.

Wejście:  app/assets/cities/ (siatka GZM i granice gmin z tools/rasterize.py)
Wyjście:  app/assets/transit/bus.bin  (zlib(JSON), globalne współrzędne kafelków x10;
          przy przystanku numer gminy, 0 = poza GZM)

Użycie:   python tools/fetch_gtfs.py [--force]
"""
import bisect
import csv
import datetime
import io
import json
import math
import pathlib
import sys
import zipfile
import zlib

import numpy as np
import requests
from pyproj import Transformer

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "gtfs"
ASSETS = ROOT / "app" / "assets"
API = "https://otwartedane.metropoliagzm.pl/api/3/action/package_show"
DATASET = "317435cc-0075-4d10-b8ef-6e9b0010e90a"
UA = {"User-Agent": "simcity-czeladz-game/0.1 (educational)"}

TILE = 10.0
BORDER_TILES = 15       # przystanki do 150 m za granicą gminy też bierzemy
DAY_TYPES = {"weekday": 2, "saturday": 5, "sunday": 6}   # datetime.weekday()
TYPE_NAMES = {"0": "tram", "3": "bus", "11": "trolley"}

TO_PL = Transformer.from_crs("EPSG:4326", "EPSG:2180", always_xy=True)


def log(*a):
    print(*a, flush=True)


# ------------------------------------------------------------------ pobranie
def list_feeds():
    r = requests.get(API, params={"id": DATASET}, headers=UA, timeout=60)
    r.raise_for_status()
    res = r.json()["result"]["resources"]
    return [x for x in res if (x.get("format") or "").upper() == "ZIP"]


WEEKDAY_COLS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def feed_calendar(path):
    """{data ISO: [service_id, ...]} - aktywne usługi w każdym dniu pliku GTFS."""
    with zipfile.ZipFile(path) as z:
        days = {}
        for r in read_csv(z, "calendar.txt"):
            d0 = datetime.datetime.strptime(r["start_date"], "%Y%m%d").date()
            d1 = datetime.datetime.strptime(r["end_date"], "%Y%m%d").date()
            d = d0
            while d <= d1:
                if r[WEEKDAY_COLS[d.weekday()]] == "1":
                    days.setdefault(d.isoformat(), set()).add(r["service_id"])
                d += datetime.timedelta(days=1)
        for r in read_csv(z, "calendar_dates.txt"):
            d = datetime.datetime.strptime(r["date"], "%Y%m%d").date().isoformat()
            if r["exception_type"] == "1":
                days.setdefault(d, set()).add(r["service_id"])
            elif r["exception_type"] == "2":
                days.get(d, set()).discard(r["service_id"])
    return {d: sorted(v) for d, v in days.items() if v}


def pick(index, have):
    """Uzupełnia `have` {typ: (plik, data, [service_id])} na podstawie indeksu plików."""
    for name in sorted(index):
        if not (RAW / name).exists():
            continue
        for d, services in sorted(index[name].items()):
            wd = datetime.date.fromisoformat(d).weekday()
            for typ, want in DAY_TYPES.items():
                if typ not in have and (wd == want or (typ == "weekday" and wd < 5)):
                    have[typ] = (RAW / name, d, services)


def fetch_day_feeds(force):
    """Zwraca {typ_dnia: (ścieżka ZIP, data, service_ids)}."""
    RAW.mkdir(parents=True, exist_ok=True)
    index_path = RAW / "index.json"
    index = {}
    if index_path.exists() and not force:
        index = json.loads(index_path.read_text())
        index = {k: v for k, v in index.items() if isinstance(v, dict)}
    have = {}
    pick(index, have)
    if len(have) < len(DAY_TYPES):
        feeds = list_feeds()
        log(f"Dostępnych plików GTFS: {len(feeds)}")
        for res in feeds:
            name = res["url"].rsplit("/", 1)[-1]
            p = RAW / name
            if name in index and not p.exists():
                continue        # już sprawdzony i niepotrzebny
            if not p.exists():
                log(f"Pobieram {name} ({int(res.get('size') or 0) // 1024 // 1024} MB) ...")
                with requests.get(res["url"], headers=UA, timeout=600, stream=True) as r:
                    r.raise_for_status()
                    with open(p, "wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
            index[name] = feed_calendar(p)
            index_path.write_text(json.dumps(index, indent=1))
            before = set(have)
            pick(index, have)
            log(f"  {name}: dni {', '.join(index[name])}"
                + (f" -> {', '.join(sorted(set(have) - before))}" if set(have) - before else ""))
            if p not in [h[0] for h in have.values()]:
                p.unlink(missing_ok=True)
            if len(have) == len(DAY_TYPES):
                break
    for typ in DAY_TYPES:
        if typ not in have:
            log(f"UWAGA: brak rozkładu typu {typ}, używam dnia roboczego")
            have[typ] = have["weekday"]
    log("Rozkłady: " + ", ".join(f"{t}={h[1]} ({h[0].name})" for t, h in have.items()))
    return have


# ------------------------------------------------------------------ przetwarzanie
class Area:
    """Siatka kafelków GZM: numer gminy w każdym kafelku + maska obszaru (gminy + bufor)."""

    def __init__(self):
        index = json.loads((ASSETS / "cities" / "index.json").read_text(encoding="utf-8"))
        order = list(index["cities"])
        self.minx, self.maxy = index["origin_epsg2180"]
        self.W = max(c["x"] + c["width"] for c in index["cities"].values())
        self.H = max(c["y"] + c["height"] for c in index["cities"].values())
        city = np.zeros((self.H, self.W), dtype=np.uint8)
        for cid, c in index["cities"].items():
            meta = json.loads((ASSETS / "cities" / cid / "meta.json").read_text(encoding="utf-8"))
            w, h = meta["width"], meta["height"]
            blob = zlib.decompress((ASSETS / "cities" / cid / "map.bin").read_bytes())
            ter = np.frombuffer(blob[:w * h], dtype=np.uint8).reshape(h, w)
            view = city[c["y"]:c["y"] + h, c["x"]:c["x"] + w]
            view[ter != 0] = order.index(cid) + 1
        inside = city != 0
        m = inside.copy()
        for _ in range(BORDER_TILES):   # dylatacja o BORDER_TILES (kwadrat)
            g = m.copy()
            g[1:, :] |= m[:-1, :]
            g[:-1, :] |= m[1:, :]
            g[:, 1:] |= m[:, :-1]
            g[:, :-1] |= m[:, 1:]
            m = g
        self.city = city
        self.inside = inside
        self.near = m

    def tile(self, lat, lon):
        x, y = TO_PL.transform(lon, lat)
        return (x - self.minx) / TILE, (self.maxy - y) / TILE

    def is_near(self, tx, ty):
        """Numer gminy przystanku (najbliższej w promieniu BORDER_TILES) albo 0."""
        ix, iy = int(tx), int(ty)
        if not (0 <= ix < self.W and 0 <= iy < self.H) or not self.near[iy, ix]:
            return 0
        if self.city[iy, ix]:
            return int(self.city[iy, ix])
        r = BORDER_TILES + 1
        win = self.city[max(0, iy - r):iy + r + 1, max(0, ix - r):ix + r + 1]
        ys, xs = np.nonzero(win)
        if len(xs) == 0:
            return 0
        k = int(np.argmin((ys - min(r, iy)) ** 2 + (xs - min(r, ix)) ** 2))
        return int(win[ys[k], xs[k]])

    def in_view(self, tx, ty, pad=40):
        return -pad <= tx < self.W + pad and -pad <= ty < self.H + pad


def read_csv(z, name):
    return csv.DictReader(io.TextIOWrapper(z.open(name), "utf-8-sig"))


def secs(t):
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def process_feed(path, area, out, day_type, services):
    """Dodaje do `out` przystanki, linie, wzorce i kursy z jednego pliku GTFS."""
    log(f"[{day_type}] {path.name}, usługi {services}")
    z = zipfile.ZipFile(path)
    stops = {}
    for r in read_csv(z, "stops.txt"):
        tx, ty = area.tile(float(r["stop_lat"]), float(r["stop_lon"]))
        stops[r["stop_id"]] = (tx, ty, r["stop_name"], area.is_near(tx, ty))
    routes = {r["route_id"]: r for r in read_csv(z, "routes.txt")}
    services = set(services)
    trips = {r["trip_id"]: r for r in read_csv(z, "trips.txt") if r["service_id"] in services}

    # stop_times: tylko kursy dotykające Czeladzi
    seq = {}
    for r in read_csv(z, "stop_times.txt"):
        if r["trip_id"] not in trips:
            continue
        seq.setdefault(r["trip_id"], []).append(
            (int(r["stop_sequence"]), r["stop_id"], secs(r["arrival_time"]), secs(r["departure_time"]),
             float(r["shape_dist_traveled"] or 0) * 1000.0,
             r["pickup_type"] == "1" and r["drop_off_type"] == "1"))
    log(f"  kursów w pliku: {len(seq)}")
    keep = {}
    for tid, st in seq.items():
        st.sort()
        near = [i for i, s in enumerate(st) if stops[s[1]][3]]
        if not near:
            continue
        a = max(0, near[0] - 1)
        b = min(len(st) - 1, near[-1] + 1)
        keep[tid] = st[a:b + 1]
    log(f"  kursów w regionie: {len(keep)}")
    shape_ids = {trips[t]["shape_id"] for t in keep}
    shapes = {}
    for r in read_csv(z, "shapes.txt"):
        if r["shape_id"] in shape_ids:
            shapes.setdefault(r["shape_id"], []).append(
                (int(r["shape_pt_sequence"]), float(r["shape_pt_lat"]), float(r["shape_pt_lon"])))
    shape_xy = {}
    for sid, pts in shapes.items():
        pts.sort()
        xy = [area.tile(lat, lon) for _, lat, lon in pts]
        cum = [0.0]
        for i in range(1, len(xy)):
            cum.append(cum[-1] + math.hypot(xy[i][0] - xy[i - 1][0], xy[i][1] - xy[i - 1][1]) * TILE)
        shape_xy[sid] = (xy, cum)

    for tid, st in keep.items():
        trip = trips[tid]
        route = routes[trip["route_id"]]
        rkey = route["route_short_name"]
        if rkey not in out["route_idx"]:
            out["route_idx"][rkey] = len(out["routes"])
            out["routes"].append([rkey, TYPE_NAMES.get(route["route_type"], "bus"),
                                  route.get("route_color") or "", route.get("route_long_name", "")])
        sid = trip["shape_id"]
        if sid not in shape_xy:
            continue
        xy, cum = shape_xy[sid]
        pkey = (sid, tuple(s[1] for s in st))
        if pkey not in out["pattern_idx"]:
            # odległość przystanków na trasie (m): rzut przystanku na kształt, monotonicznie
            dists = []
            j = 0
            for s_ in st:
                sx, sy = stops[s_[1]][0], stops[s_[1]][1]
                # start szukania: wskazówka z shape_dist_traveled (GTFS) minus zapas
                hint = max(0, bisect.bisect_left(cum, s_[4] - 1500.0) - 1)
                d, j = project(xy, cum, sx, sy, max(j, min(hint, len(xy) - 2)))
                dists.append(d)
            d_first, d_last = dists[0], dists[-1]
            # wycinek kształtu między pierwszym a ostatnim przystankiem fragmentu
            i0 = max(0, bisect.bisect_left(cum, d_first) - 1)
            i1 = min(len(xy), bisect.bisect_right(cum, d_last) + 1)
            piece = xy[i0:i1]
            if len(piece) < 2:
                continue
            base = cum[i0]
            stop_list = []
            for s, dist in zip(st, dists):
                sx, sy, name, near = stops[s[1]]
                if s[5]:
                    stop_idx = -1      # punkt kontrolny (granica), nie przystanek
                else:
                    if s[1] not in out["stop_idx"]:
                        out["stop_idx"][s[1]] = len(out["stops"])
                        out["stops"].append([round(sx * 10), round(sy * 10), name, int(near)])   # near = nr gminy
                    stop_idx = out["stop_idx"][s[1]]
                stop_list.append([stop_idx, round(dist - base, 1)])
            out["pattern_idx"][pkey] = len(out["patterns"])
            out["patterns"].append([out["route_idx"][rkey],
                                    [c for p in piece for c in (round(p[0] * 10), round(p[1] * 10))],
                                    stop_list])
        times = [s[3] if k < len(st) - 1 else s[2] for k, s in enumerate(st)]
        arrivals = [s[2] for s in st]
        out["trips"].append([out["pattern_idx"][pkey], day_type, arrivals, times])


def project(xy, cum, px, py, j0, window_m=4000.0):
    """Rzut punktu na łamaną od odcinka j0 w przód (do window_m metrów). Zwraca (dystans, odcinek)."""
    best = (float("inf"), cum[j0], j0)
    limit = cum[j0] + window_m
    for j in range(j0, len(xy) - 1):
        if cum[j] > limit:
            break
        (x0, y0), (x1, y1) = xy[j], xy[j + 1]
        dx, dy = x1 - x0, y1 - y0
        ll = dx * dx + dy * dy
        t = 0.0 if ll < 1e-12 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / ll))
        qx, qy = x0 + dx * t, y0 + dy * t
        e = (qx - px) ** 2 + (qy - py) ** 2
        if e < best[0] - 1e-9:
            best = (e, cum[j] + (cum[j + 1] - cum[j]) * t, j)
    return best[1], best[2]


def main():
    force = "--force" in sys.argv
    feeds = fetch_day_feeds(force)
    region_dir = ASSETS / "transit"
    region_dir.mkdir(parents=True, exist_ok=True)
    area = Area()
    out = {"stops": [], "routes": [], "patterns": [], "trips": [],
           "stop_idx": {}, "route_idx": {}, "pattern_idx": {}}
    done = {}
    for day_type, (path, date, services) in feeds.items():
        key = (path, tuple(services))
        if key in done:    # ten sam rozkład dla dwóch typów dni: kopiuj kursy
            src = done[key]
            out["trips"].extend([[t[0], day_type, t[2], t[3]] for t in out["trips"] if t[1] == src])
            continue
        process_feed(path, area, out, day_type, services)
        done[key] = day_type
    data = {k: out[k] for k in ("stops", "routes", "patterns", "trips")}
    data["source"] = "Rozkład: ZTM GZM, otwartedane.metropoliagzm.pl (CC BY)"
    data["dates"] = {k: v[1] for k, v in feeds.items()}
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    (region_dir / "bus.bin").write_bytes(zlib.compress(raw, 9))
    per_day = {t: sum(1 for x in data["trips"] if x[1] == t) for t in DAY_TYPES}
    lines = sorted({r[0] for r in data["routes"]}, key=lambda s: (len(s), s))
    log(f"Linie ({len(lines)}): {', '.join(lines)}")
    log(f"Kursy: {per_day}; przystanki: {len(data['stops'])} "
        f"(w granicach regionu: {sum(1 for s in data['stops'] if s[3])}); wzorce: {len(data['patterns'])}")
    log(f"Zapisano {region_dir.name}/bus.bin: {(region_dir / 'bus.bin').stat().st_size // 1024} KiB "
        f"(JSON {len(raw) // 1024} KiB)")


if __name__ == "__main__":
    main()
