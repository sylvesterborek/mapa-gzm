"""Pobiera rozkład pociągów (GTFS PKP PLK, opracowanie mkuran.pl) i wycina kursy w regionie.

Źródło: https://mkuran.pl/gtfs/polish_trains.zip - rozkłady wszystkich przewoźników
kolejowych w Polsce (Koleje Śląskie, PolRegio, PKP Intercity, ...) na podstawie danych
PKP Polskie Linie Kolejowe S.A. (warunki ponownego wykorzystywania informacji sektora
publicznego PKP PLK). Plik obejmuje ok. miesiąc i ma tylko calendar_dates.txt.

Wejście:  app/assets/cities/ (siatka GZM)
Wyjście:  app/assets/transit/rail.bin  (format jak bus.bin, typ linii "rail")

Użycie:   python tools/fetch_rail.py [--force]
"""
import bisect
import datetime
import json
import math
import pathlib
import sys
import zipfile
import zlib

import numpy as np
import requests
from pyproj import Transformer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fetch_gtfs import ASSETS, Area, TILE, UA, log, project, read_csv, secs  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "rail"
URL = "https://mkuran.pl/gtfs/polish_trains.zip"
FEED = RAW / "polish_trains.zip"
DAY_TYPES = {"weekday": 2, "saturday": 5, "sunday": 6}
PAD_TILES = 40          # kształt w obrębie mapy + 400 m
CLIP_MARGIN = 400.0     # [m] trasa wycięta do obszaru mapy z takim zapasem

TO_WGS = Transformer.from_crs("EPSG:2180", "EPSG:4326", always_xy=True)
TO_PL = Transformer.from_crs("EPSG:4326", "EPSG:2180", always_xy=True)


def download(force):
    RAW.mkdir(parents=True, exist_ok=True)
    fresh = FEED.exists() and (datetime.datetime.now().timestamp() - FEED.stat().st_mtime) < 3 * 86400
    if fresh and not force:
        return
    log(f"Pobieram {URL} ...")
    with requests.get(URL, headers=UA, timeout=900, stream=True) as r:
        r.raise_for_status()
        tmp = FEED.with_suffix(".part")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        tmp.replace(FEED)
    log(f"  {FEED.stat().st_size // 1024 // 1024} MB")


def pick_days(z):
    """{typ_dnia: (data, set(service_id))} - najbliższe od dziś dni każdego typu."""
    days = {}
    for r in read_csv(z, "calendar_dates.txt"):
        if r["exception_type"] == "1":
            days.setdefault(r["date"], set()).add(r["service_id"])
    today = datetime.date.today()
    dates = sorted(datetime.datetime.strptime(d, "%Y%m%d").date() for d in days)
    later = [d for d in dates if d >= today] or dates
    out = {}
    for typ, wd in DAY_TYPES.items():
        cand = [d for d in later if d.weekday() == wd] or \
               [d for d in later if (d.weekday() < 5) == (wd < 5)] or later
        d = cand[0]
        out[typ] = (d.isoformat(), days[d.strftime("%Y%m%d")])
    return out


def main():
    force = "--force" in sys.argv
    region_dir = ASSETS / "transit"
    region_dir.mkdir(parents=True, exist_ok=True)
    download(force)
    area = Area()
    z = zipfile.ZipFile(FEED)
    days = pick_days(z)
    log("Rozkłady: " + ", ".join(f"{t}={d}" for t, (d, _) in days.items()))

    # obszar mapy w stopniach (do szybkiego wstępnego filtra kształtów)
    pad = PAD_TILES * TILE
    xs = [area.minx - pad, area.minx + area.W * TILE + pad]
    ys = [area.maxy - area.H * TILE - pad, area.maxy + pad]
    lon, lat = TO_WGS.transform([xs[0], xs[1], xs[0], xs[1]], [ys[0], ys[0], ys[1], ys[1]])
    lat0, lat1, lon0, lon1 = min(lat), max(lat), min(lon), max(lon)

    routes = {r["route_id"]: r for r in read_csv(z, "routes.txt") if r["route_type"] == "2"}
    all_services = set().union(*(s for _, s in days.values()))
    trips = {r["trip_id"]: r for r in read_csv(z, "trips.txt")
             if r["route_id"] in routes and r["service_id"] in all_services}
    log(f"Kursów pociągów w wybranych dniach (cała Polska): {len(trips)}")
    want_shapes = {t["shape_id"] for t in trips.values()}

    # kształty: najpierw które dotykają obszaru, potem pełne punkty tylko tych
    near_shapes = set()
    for r in read_csv(z, "shapes.txt"):
        sid = r["shape_id"]
        if sid in want_shapes and sid not in near_shapes:
            la, lo = float(r["shape_pt_lat"]), float(r["shape_pt_lon"])
            if lat0 <= la <= lat1 and lon0 <= lo <= lon1:
                near_shapes.add(sid)
    raw = {}
    for r in read_csv(z, "shapes.txt"):
        if r["shape_id"] in near_shapes:
            raw.setdefault(r["shape_id"], []).append(
                (int(r["shape_pt_sequence"]), float(r["shape_pt_lat"]), float(r["shape_pt_lon"])))
    shapes = {}     # sid -> (xy, cum, d_in0, d_in1)
    for sid, pts in raw.items():
        pts.sort()
        la = np.array([p[1] for p in pts])
        lo = np.array([p[2] for p in pts])
        X, Y = TO_PL.transform(lo, la)
        tx = (X - area.minx) / TILE
        ty = (area.maxy - Y) / TILE
        seg = np.hypot(np.diff(tx), np.diff(ty)) * TILE
        cum = np.concatenate([[0.0], np.cumsum(seg)])
        ix = np.clip(tx.astype(int), 0, area.W - 1)
        iy = np.clip(ty.astype(int), 0, area.H - 1)
        inr = (tx >= 0) & (tx < area.W) & (ty >= 0) & (ty < area.H)
        inside = inr & area.near[iy, ix]
        if not inside.any():
            continue
        d_in = cum[inside]
        shapes[sid] = (list(zip(tx.tolist(), ty.tolist())), cum.tolist(), float(d_in.min()), float(d_in.max()))
    log(f"Kształtów tras przez region: {len(shapes)}")

    stops = {}
    for r in read_csv(z, "stops.txt"):
        stops[r["stop_id"]] = r
    stop_xy = {}

    def stop_key(sid):
        """Stacja (parent_station) - perony jednej stacji są jednym przystankiem w grze."""
        r = stops[sid]
        key = r["parent_station"] or sid
        if key not in stop_xy:
            p = stops.get(key, r)
            tx, ty = area.tile(float(p["stop_lat"]), float(p["stop_lon"]))
            stop_xy[key] = (tx, ty, p["stop_name"], area.is_near(tx, ty))
        return key

    seq = {}
    cand = {tid for tid, t in trips.items() if t["shape_id"] in shapes}
    for r in read_csv(z, "stop_times.txt"):
        if r["trip_id"] in cand:
            seq.setdefault(r["trip_id"], []).append(
                (int(r["stop_sequence"]), r["stop_id"], secs(r["arrival_time"]), secs(r["departure_time"]),
                 float(r["shape_dist_traveled"] or 0) * 1000.0))
    log(f"Kursów przez region (dzień dowolnego typu): {len(seq)}")

    out = {"stops": [], "routes": [], "patterns": [], "trips": [], "infos": []}
    info_idx = {}

    def station_name(sid):
        r = stops[sid]
        return stops.get(r["parent_station"] or sid, r)["stop_name"]

    def trip_info(tid, st):
        """[nazwa pociągu, skąd, dokąd] - relacja całego kursu (nie tylko fragmentu na mapie)."""
        t = trips[tid]
        info = (t.get("trip_short_name") or "", station_name(st[0][1]),
                t.get("trip_headsign") or station_name(st[-1][1]))
        if info not in info_idx:
            info_idx[info] = len(out["infos"])
            out["infos"].append(list(info))
        return info_idx[info]
    stop_idx, route_idx, pattern_idx = {}, {}, {}
    trip_days = {}
    for typ, (_, services) in days.items():
        for tid in seq:
            if trips[tid]["service_id"] in services:
                trip_days.setdefault(tid, []).append(typ)

    for tid, st in seq.items():
        if tid not in trip_days:
            continue
        st.sort()
        trip = trips[tid]
        xy, cum, d_in0, d_in1 = shapes[trip["shape_id"]]
        gd = [s[4] for s in st]
        # przystanki w zasięgu kształtu w regionie + po jednym przed i za
        a = bisect.bisect_left(gd, d_in0) - 1
        b = bisect.bisect_right(gd, d_in1)
        a, b = max(0, a), min(len(st) - 1, b)
        if b <= a:
            continue
        frag = st[a:b + 1]
        pkey = (trip["shape_id"], tuple(s[1] for s in frag))
        if pkey not in pattern_idx:
            dists = []
            j = 0
            for s_ in frag:
                key = stop_key(s_[1])
                sx, sy = stop_xy[key][0], stop_xy[key][1]
                hint = max(0, bisect.bisect_left(cum, s_[4] - 3000.0) - 1)
                d, j = project(xy, cum, sx, sy, max(j, min(hint, len(xy) - 2)), window_m=8000.0)
                dists.append(d)
            # przycięcie do obszaru mapy: punkty wirtualne (bez postoju) na krańcach
            c0 = max(dists[0], d_in0 - CLIP_MARGIN)
            c1 = min(dists[-1], d_in1 + CLIP_MARGIN)
            if c1 - c0 < 50:
                pattern_idx[pkey] = None
                continue
            i0 = max(0, bisect.bisect_left(cum, c0) - 1)
            i1 = min(len(xy), bisect.bisect_right(cum, c1) + 1)
            piece = xy[i0:i1]
            base = cum[i0]
            route = routes[trip["route_id"]]
            rkey = trip["route_id"]
            if rkey not in route_idx:
                route_idx[rkey] = len(out["routes"])
                out["routes"].append([route["route_short_name"], "rail", route.get("route_color") or "",
                                      route.get("route_long_name", "")])
            stop_list = []
            for s_, dist in zip(frag, dists):
                if dist < c0 - 1 or dist > c1 + 1:
                    continue
                key = stop_key(s_[1])
                if key not in stop_idx:
                    sx, sy, name, near = stop_xy[key]
                    stop_idx[key] = len(out["stops"])
                    out["stops"].append([round(sx * 10), round(sy * 10), name, int(near)])
                stop_list.append([stop_idx[key], round(dist - base, 1)])
            pattern_idx[pkey] = (len(out["patterns"]), dists, c0, c1, base)
            out["patterns"].append([route_idx[rkey], [c for p in piece for c in (round(p[0] * 10), round(p[1] * 10))],
                                    stop_list])
        info = pattern_idx[pkey]
        if info is None:
            continue
        pi, dists, c0, c1, base = info
        pat_stops = out["patterns"][pi][2]
        # czasy przyjazdu/odjazdu; punkty wirtualne interpolowane liniowo w czasie
        arr, dep = [], []
        clipped_start = dists[0] < c0 - 1
        clipped_end = dists[-1] > c1 + 1

        def t_at(d):
            for k in range(len(dists) - 1):
                if dists[k] <= d <= dists[k + 1]:
                    span = dists[k + 1] - dists[k]
                    f = (d - dists[k]) / span if span > 0 else 0.0
                    return frag[k][3] + (frag[k + 1][2] - frag[k][3]) * f
            return frag[0][3] if d < dists[0] else frag[-1][2]

        for s_, dist in zip(frag, dists):
            if c0 - 1 <= dist <= c1 + 1:
                arr.append(s_[2])
                dep.append(s_[3])
        if clipped_start:
            t = round(t_at(c0))
            arr.insert(0, t)
            dep.insert(0, t)
        if clipped_end:
            t = round(t_at(c1))
            arr.append(t)
            dep.append(t)
        # wirtualne krańce trafiają do wzorca tylko raz (przy pierwszym kursie)
        if len(pat_stops) != len(arr):
            if clipped_start:
                pat_stops.insert(0, [-1, round(c0 - base, 1)])
            if clipped_end:
                pat_stops.append([-1, round(c1 - base, 1)])
        if len(pat_stops) != len(arr):
            continue
        dep[-1] = arr[-1]
        ii = trip_info(tid, st)
        for typ in trip_days[tid]:
            out["trips"].append([pi, typ, arr, dep, ii])

    if not out["trips"]:
        (region_dir / "rail.bin").unlink(missing_ok=True)
        log("Brak pociągów pasażerskich w regionie - rail.bin nie jest tworzony.")
        return
    out["source"] = "Pociągi: PKP PLK S.A. (opracowanie GTFS: mkuran.pl)"
    out["dates"] = {k: v[0] for k, v in days.items()}
    rawj = json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    (region_dir / "rail.bin").write_bytes(zlib.compress(rawj, 9))
    per_day = {t: sum(1 for x in out["trips"] if x[1] == t) for t in DAY_TYPES}
    lines = sorted({r[0] for r in out["routes"]})
    log(f"Linie ({len(lines)}): {', '.join(lines)}")
    log(f"Kursy: {per_day}; stacje: {len(out['stops'])} "
        f"(w GZM: {sum(1 for s in out['stops'] if s[3])}); "
        f"wzorce: {len(out['patterns'])}")
    log(f"Zapisano {region_dir.name}/rail.bin: {(region_dir / 'rail.bin').stat().st_size // 1024} KiB")


if __name__ == "__main__":
    main()
