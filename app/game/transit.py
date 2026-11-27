"""Komunikacja: autobusy i tramwaje (GTFS ZTM GZM) oraz pociągi (GTFS PKP PLK) według rozkładu.

Zegar dobowy gry jest niezależny od kalendarza tygodni ekonomii. Dzień tygodnia
wybiera typ rozkładu (dzień roboczy / sobota / niedziela).
"""
import bisect
import json
import math
import zlib

from . import tiles as T
from .world import CELL

DAY_NAMES = ["pn.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz."]
CLOCK_SPEED = [0, 1, 3, 10, 30, 60, 120]   # sekundy gry na sekundę rzeczywistą (wg tempa symulacji)
DWELL = 20                       # postój na przystanku [s]
ROUTE_NEAR = 4                   # promień (kafelki) dopuszczalny dla przystanku gracza
CAR_LEN = 2.2                    # długość wagonu [kafelki = 10 m]
TRAIN_CARS = {"EIP": 7, "EIC": 8, "IC": 7, "TLK": 8, "EC": 8, "MP": 8, "LEO": 6, "IR": 5}
REGIONAL_CARS = 4


def day_type(weekday):
    return "saturday" if weekday == 5 else "sunday" if weekday == 6 else "weekday"


class Pattern:
    __slots__ = ("route", "flat", "ox10", "oy10", "_pts", "_cum", "stops", "dists", "trips")

    def __init__(self, route, flat, stops, ox10=0, oy10=0):
        self.route = route
        self.flat = flat              # globalne kafelki x10; geometria liczona przy pierwszym użyciu
        self.ox10, self.oy10 = ox10, oy10
        self._pts = None
        self._cum = None
        self.stops = [s for s, _ in stops]
        self.dists = [d for _, d in stops]
        self.trips = {}               # typ dnia -> kursy (do odjazdów z przystanków)

    def _geom(self):
        flat, ox, oy = self.flat, self.ox10, self.oy10
        pts = [((flat[i] - ox) / 10.0, (flat[i + 1] - oy) / 10.0) for i in range(0, len(flat), 2)]
        cum = [0.0]
        hyp = math.hypot
        for i in range(1, len(pts)):
            (x0, y0), (x1, y1) = pts[i - 1], pts[i]
            cum.append(cum[-1] + hyp(x1 - x0, y1 - y0) * 10.0)   # metry
        self._pts, self._cum = pts, cum

    @property
    def pts(self):
        if self._pts is None:
            self._geom()
        return self._pts

    @property
    def cum(self):
        if self._cum is None:
            self._geom()
        return self._cum

    def at(self, dist):
        """Punkt i kierunek (jednostkowy, układ kafelków) w odległości `dist` m od początku."""
        cum = self.cum
        dist = max(0.0, min(cum[-1], dist))
        i = bisect.bisect_right(cum, dist) - 1
        i = max(0, min(len(self.pts) - 2, i))
        (x0, y0), (x1, y1) = self.pts[i], self.pts[i + 1]
        seg = cum[i + 1] - cum[i]
        f = (dist - cum[i]) / seg if seg > 1e-6 else 0.0
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy) or 1.0
        return x0 + dx * f, y0 + dy * f, dx / ln, dy / ln


class Trip:
    __slots__ = ("pattern", "arr", "dep", "start", "end", "info")

    def __init__(self, pattern, arr, dep, info=None):
        self.pattern = pattern
        self.arr = arr
        self.dep = dep
        self.info = info      # pociągi: (nazwa/numer, skąd, dokąd)
        self.start = dep[0]
        self.end = arr[-1]

    def distance(self, t):
        """Odległość wzdłuż trasy w chwili t (s od północy) lub None, gdy kurs nie trwa."""
        if t < self.start or t > self.end:
            return None
        arr, dep, d = self.arr, self.dep, self.pattern.dists
        k = bisect.bisect_right(dep, t) - 1
        if k < 0:
            return d[0]
        if k >= len(dep) - 1:
            return d[-1]
        t0 = dep[k]
        t1 = arr[k + 1]
        span = t1 - t0
        # pociągi mają postój w rozkładzie (przyjazd < odjazd); autobusy - umowny
        dwell = 0 if arr[k] < dep[k] or arr[k + 1] < dep[k + 1] else min(DWELL, span * 0.3)
        if t < t0 + dwell:
            return d[k]
        f = (t - t0 - dwell) / (span - dwell) if span - dwell > 0 else 1.0
        return d[k] + (d[k + 1] - d[k]) * min(1.0, f)


class Transit:
    def __init__(self, paths, world):
        if isinstance(paths, str):
            paths = [paths]
        self.world = world
        self.sources = []
        self.stops = []      # (x, y, nazwa, w_regionie)
        self.routes = []
        self.patterns = []
        self.trips = {"weekday": [], "saturday": [], "sunday": []}
        # dane w globalnej siatce GZM -> tylko trasy przecinające mapę, w jej układzie
        ox10, oy10 = getattr(world, "ox", 0) * 10, getattr(world, "oy", 0) * 10
        W10, H10 = world.w * 10, world.h * 10
        pad = 400   # 40 kafelków
        selected = set(getattr(world, "city_title", {}) or ())
        for path in paths:
            with open(path, "rb") as f:
                data = json.loads(zlib.decompress(f.read()).decode("utf-8"))
            self.sources.append(data.get("source", ""))
            r0 = len(self.routes)
            self.routes += [{"num": r[0], "type": r[1], "color": _hex(r[2]),
                             "name": r[3] if len(r) > 3 else ""} for r in data["routes"]]
            stop_map = {}
            raw_stops = data["stops"]
            pat_map = {}
            for k, (r, flat, stops) in enumerate(data["patterns"]):
                xs, ys = flat[0::2], flat[1::2]
                if not xs or max(xs) - ox10 < -pad or min(xs) - ox10 > W10 + pad                         or max(ys) - oy10 < -pad or min(ys) - oy10 > H10 + pad:
                    continue
                st = []
                for s_, d in stops:
                    if s_ >= 0:
                        if s_ not in stop_map:
                            x, y, name, city = raw_stops[s_]
                            stop_map[s_] = len(self.stops)
                            inside = bool(city) and (city in selected if selected else True)
                            self.stops.append(((x - ox10) / 10.0, (y - oy10) / 10.0, name, inside))
                        s_ = stop_map[s_]
                    st.append((s_, d))
                pat_map[k] = len(self.patterns)
                self.patterns.append(Pattern(r + r0, flat, st, ox10, oy10))
            infos = data.get("infos", [])
            for t in data["trips"]:
                q = pat_map.get(t[0])
                if q is not None:
                    info = tuple(infos[t[4]]) if len(t) > 4 and t[4] < len(infos) else None
                    pat = self.patterns[q]
                    trip = Trip(pat, t[2], t[3], info)
                    self.trips[t[1]].append(trip)
                    pat.trips.setdefault(t[1], []).append(trip)
        self.is_rail_stop = [False] * len(self.stops)
        for p in self.patterns:
            if self.routes[p.route]["type"] == "rail":
                for s in p.stops:
                    if s >= 0:
                        self.is_rail_stop[s] = True
        # liczba wagonów pociągu wg kategorii
        for r in self.routes:
            r["cars"] = TRAIN_CARS.get(r["num"], REGIONAL_CARS) if r["type"] == "rail" else 1
        for lst in self.trips.values():
            lst.sort(key=lambda t: t.start)
        self.max_len = {k: max((t.end - t.start for t in v), default=0) for k, v in self.trips.items()}
        self.starts = {k: [t.start for t in v] for k, v in self.trips.items()}
        # odjazdy liczone dopiero dla przystanku pod kursorem (szybki start, ważne w przeglądarce)
        self.stop_pats = {}           # przystanek -> [(wzorzec, pozycja na trasie)]
        for p in self.patterns:
            for k, s in enumerate(p.stops):
                if s >= 0:
                    self.stop_pats.setdefault(s, []).append((p, k))
        self._deps = {}
        # zegar
        self.day_s = 6 * 3600 + 30 * 60
        self.weekday = 2
        self.active = []     # [(x, y, dx, dy, route, czoło, kurs|None)] - kurs przy czole pojazdu
        self.n_vehicles = 0
        self.hover_trip = None   # kurs pod kursorem (ustawia draw_transit)
        self.follow = None       # śledzony kurs (kamera + trasa na mapie)
        world.route_cells = None
        world.route_builder = self._mark_routes   # potrzebne tylko przy stawianiu przystanku (gra)
        self._stop_cells()

    # ------------------------------------------------------------ mapa
    def _mark_routes(self):
        """Komórki (8x8 kafelków), przez które przebiegają trasy - dla przystanków gracza."""
        world = self.world
        cw, ch = world.cw, world.ch
        cells = bytearray(cw * ch)
        step = CELL / 2.0
        for p in self.patterns:
            if self.routes[p.route]["type"] == "rail":
                continue      # przystanek gracza jest autobusowy
            for i in range(len(p.pts) - 1):
                (x0, y0), (x1, y1) = p.pts[i], p.pts[i + 1]
                n = max(1, int(math.hypot(x1 - x0, y1 - y0) / step))
                for k in range(n + 1):
                    cx = int(x0 + (x1 - x0) * k / n) // CELL
                    cy = int(y0 + (y1 - y0) * k / n) // CELL
                    if 0 <= cx < cw and 0 <= cy < ch:
                        cells[cy * cw + cx] = 1
        world.route_cells = cells

    def _stop_cells(self):
        """Statyczne liczniki komórek z przystankami GTFS (zasięg komunikacji)."""
        world = self.world
        counts = [0] * (world.cw * world.ch)
        for x, y, name, inside in self.stops:
            ix, iy = int(x), int(y)
            if inside and world.inside(ix, iy):
                counts[(iy // CELL) * world.cw + ix // CELL] += 1
        world.static_svc = {T.STOP: counts}

    # ------------------------------------------------------------ zegar
    def clock_text(self):
        m = int(self.day_s // 60)
        return f"{DAY_NAMES[self.weekday]} {m // 60:02d}:{m % 60:02d}"

    def update(self, dt, speed):
        self.day_s += dt * CLOCK_SPEED[speed]
        while self.day_s >= 86400:
            self.day_s -= 86400
            self.weekday = (self.weekday + 1) % 7
        self._update_active()

    def _update_active(self):
        out = []
        routes = self.routes
        t = self.day_s
        dt_now = day_type(self.weekday)
        dt_prev = day_type((self.weekday - 1) % 7)
        # kursy z dzisiejszego rozkładu oraz nocne z poprzedniego (czasy > 24:00)
        for typ, tt in ((dt_now, t), (dt_prev, t + 86400)):
            lst = self.trips[typ]
            starts = self.starts[typ]
            lo = bisect.bisect_left(starts, tt - self.max_len[typ])
            hi = bisect.bisect_right(starts, tt)
            for tr in lst[lo:hi]:
                d = tr.distance(tt)
                if d is None:
                    continue
                p = tr.pattern
                cars = routes[p.route]["cars"]
                if cars == 1:
                    x, y, dx, dy = p.at(d)
                    out.append((x, y, dx, dy, p.route, True, tr))
                    continue
                # pociąg: wagony jeden za drugim wzdłuż toru (czoło w punkcie d)
                for c in range(cars):
                    x, y, dx, dy = p.at(d - (c + 0.5) * CAR_LEN * 10.0)
                    out.append((x, y, dx, dy, p.route, c == 0, tr if c == 0 else None))
        # tylko pojazdy w granicach miasta
        world = self.world
        W, H = world.w, world.h
        ter = world.terrain
        self.active = [a for a in out
                       if 0 <= a[0] < W and 0 <= a[1] < H and ter[int(a[1]) * W + int(a[0])] != T.OUT]
        self.n_vehicles = sum(1 for a in self.active if a[5])

    def train_text(self, trip):
        """Relacja pociągu do dymka, np. "IC 3120/1 Karłowicz: Kraków Główny – Warszawa Wschodnia"."""
        num = self.routes[trip.pattern.route]["num"]
        if not trip.info:
            return num
        name, src, dst = trip.info
        head = f"{num} {name}" if name and not name.startswith(num) else (name or num)
        return f"{head}: {src} – {dst}"

    def trip_text(self, trip):
        """Opis kursu do paska śledzenia, np. "Tramwaj 6 – kierunek Bytom Plac Sikorskiego"."""
        r = self.routes[trip.pattern.route]
        if r["type"] == "rail":
            return self.train_text(trip)
        kind = {"tram": "Tramwaj", "trolley": "Trolejbus"}.get(r["type"], "Autobus")
        last = next((self.stops[s][2] for s in reversed(trip.pattern.stops) if s >= 0), "")
        return f"{kind} {r['num']} – kierunek {last}" if last else f"{kind} {r['num']}"

    def trip_color(self, trip):
        """Kolor podświetlenia trasy: kolor linii, a gdy za ciemny (np. czarny) - jaskrawy pomarańcz."""
        r, g, b = self.routes[trip.pattern.route]["color"][:3]
        return (r, g, b) if 0.3 * r + 0.59 * g + 0.11 * b > 90 else (255, 176, 40)

    def trip_pos(self, trip):
        """Bieżąca pozycja (x, y, metry od początku trasy) kursu albo None, gdy kurs nie trwa (dojechał do pętli)."""
        for tt in (self.day_s, self.day_s + 86400):
            d = trip.distance(tt)
            if d is not None:
                x, y, _, _ = trip.pattern.at(d)
                return x, y, d
        return None

    def _stop_deps(self, stop, dt):
        """Posortowane (czas, linia) odjazdów z przystanku w danym typie dnia (z pamięcią)."""
        key = (stop, dt)
        lst = self._deps.get(key)
        if lst is None:
            lst = []
            for p, k in self.stop_pats.get(stop, ()):
                num = self.routes[p.route]["num"]
                for tr in p.trips.get(dt, ()):
                    if k < len(tr.dep) - 1:
                        lst.append((tr.dep[k], num))
            lst.sort()
            self._deps[key] = lst
        return lst

    def departures(self, stop, n=3):
        lst = self._stop_deps(stop, day_type(self.weekday))
        i = bisect.bisect_left(lst, (self.day_s, ""))
        out = lst[i:i + n]
        if len(out) < n:   # po północy: początek następnego dnia
            nxt = self._stop_deps(stop, day_type((self.weekday + 1) % 7))
            out += nxt[:n - len(out)]
        return [(num, f"{int(t // 3600) % 24:02d}:{int(t % 3600 // 60):02d}") for t, num in out]

    # ------------------------------------------------------------ zapis
    def state(self):
        return {"day_s": self.day_s, "weekday": self.weekday}

    def load_state(self, s):
        self.day_s = float(s.get("day_s", self.day_s))
        self.weekday = int(s.get("weekday", self.weekday))


def _hex(s):
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)) if len(s) == 6 else None
    except ValueError:
        return None
