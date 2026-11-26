"""Uproszczona symulacja miasta w stylu SimCity.

1 krok = 1 tydzień. Pola symulacji (zasięg usług, zanieczyszczenie, zieleń,
zadowolenie) liczone są na komórkach 8x8 kafelków i przeliczane etapami
(generator), żeby nie blokować pętli gry w przeglądarce.
"""
import datetime
import math
import random

from . import tiles as T
from .world import CELL

MONTHS = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec",
          "sierpień", "wrzesień", "październik", "listopad", "grudzień"]

SERVICE_RADIUS = {T.SCHOOL: 10, T.HEALTH: 14, T.POLICE: 14, T.FIRE: 18,
                  T.STOP: 5}  # w komórkach (80 m)
SERVICE_WEIGHT = {T.SCHOOL: 15, T.HEALTH: 15, T.POLICE: 10, T.FIRE: 10, T.STOP: 10}

# tygodniowe koszty utrzymania (zł)
UPKEEP_ROAD = 0.25
UPKEEP_SERVICE = 2.0
UPKEEP_PARK = 0.05

SPEEDS = [0, 20, 8, 3, 1.5, 0.6, 0.2]   # sekundy na tydzień ekonomii (0 = pauza)
SPEED_NAMES = ["pauza", "czas rzeczywisty", "bardzo wolno", "wolno", "normalnie", "szybko",
               "bardzo szybko"]
DEFAULT_SPEED = 3


class Simulation:
    def __init__(self, world):
        self.world = world
        m = world.meta
        self.k_r, self.k_c, self.k_i = m["k_r"], m["k_c"], m["k_i"]
        # kasa startowa proporcjonalna do liczby mieszkańców (Czeladź: 200 tys. zł)
        self.money = int(round(200_000 * m.get("population", 30_500) / 30_500, -3))
        self.tax = 9
        self.week = 0
        self.speed = DEFAULT_SPEED
        self.last_speed = DEFAULT_SPEED   # do czego wraca Spacja po pauzie
        self.acc = 0.0
        self.start = datetime.date(2026, 1, 1)
        self.demand = {"R": 0.0, "C": 0.0, "I": 0.0}
        self.last_income = 0.0
        self.last_expense = 0.0
        self.messages = []          # (tekst, czas_do_końca)
        self.growable = []          # indeksy kafelków stref gracza
        self.growable_set = set()
        n = world.cw * world.ch
        self.cov = {k: [0.0] * n for k in T.SERVICES}
        self.pollution = [0.0] * n
        self.green = [0.0] * n
        self.happy = [50.0] * n
        self.avg_happy = 50.0
        self.fields_job = None
        self.fields_dirty = True
        world.listeners.append(self._on_change)
        self._recompute_now()
        self._update_demand()
        self._budget(apply=False)

    # ------------------------------------------------------------ zdarzenia
    def _on_change(self, x, y):
        self.fields_dirty = True
        t = self.world.get(x, y)
        if t in T.ZONES or (t in T.BUILDING_ZONE and not self.world.is_historic(x, y)):
            i = y * self.world.w + x
            if i not in self.growable_set:
                self.growable_set.add(i)
                self.growable.append(i)

    def message(self, text, secs=4.0):
        self.messages.append([text, secs])
        self.messages = self.messages[-4:]

    # ------------------------------------------------------------ wskaźniki
    @property
    def population(self):
        return int(self.world.lv_sum[T.BLD_R] * self.k_r)

    @property
    def jobs_c(self):
        return int(self.world.lv_sum[T.BLD_C] * self.k_c)

    @property
    def jobs_i(self):
        return int(self.world.lv_sum[T.BLD_I] * self.k_i)

    @property
    def jobs_public(self):
        c = self.world.count
        return 3 * (c[T.SCHOOL] + c[T.HEALTH] + c[T.POLICE] + c[T.FIRE] + c[T.CIVIC])

    def date_text(self):
        d = self.start + datetime.timedelta(weeks=self.week)
        return f"{d.day} {MONTHS[d.month - 1]} {d.year}"

    def residents_at(self, x, y):
        t = self.world.get(x, y)
        lv = self.world.levels(x, y)
        if t == T.BLD_R:
            return round(lv * self.k_r, 1), 0
        if t == T.BLD_C:
            return 0, round(lv * self.k_c, 1)
        if t == T.BLD_I:
            return 0, round(lv * self.k_i, 1)
        return 0, 0

    def happiness_at(self, x, y):
        return self.happy[self.world.cell_of(x, y)]

    # ------------------------------------------------------------ pola
    def _recompute_now(self):
        for _ in self._fields_gen():
            pass

    def _fields_gen(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            return (yield from self._fields_gen_py())
        return (yield from self._fields_gen_np())

    def _fields_gen_np(self):
        """To samo co _fields_gen_py, wektorowo (duże mapy: setki tysięcy komórek), w krótkich krokach."""
        import numpy as np
        world = self.world
        cw, ch = world.cw, world.ch
        shape = (ch, cw)
        covs = {}
        for svc, R in SERVICE_RADIUS.items():
            counts = np.asarray(world.cell_svc[svc], dtype=np.int32).reshape(shape)
            static = world.static_svc.get(svc)
            if static:
                counts = counts + np.asarray(static, dtype=np.int32).reshape(shape)
            src = counts > 0
            cov = np.zeros(shape, dtype=np.float32)
            yield
            if src.any():
                ys, xs = np.nonzero(src)
                y0, y1 = max(0, ys.min() - R), min(ch, ys.max() + R + 1)
                x0, x1 = max(0, xs.min() - R), min(cw, xs.max() + R + 1)
                sub_src = src[y0:y1, x0:x1]
                sub = cov[y0:y1, x0:x1]
                hh, ww = sub.shape
                k = 0
                for dy in range(-R, R + 1):
                    for dx in range(-R, R + 1):
                        if dx * dx + dy * dy > R * R:
                            continue
                        v = 1.0 - math.hypot(dx, dy) / (R + 1)
                        # cel (y, x) = źródło (y - dy, x - dx)
                        ty0, ty1 = max(0, dy), min(hh, hh + dy)
                        tx0, tx1 = max(0, dx), min(ww, ww + dx)
                        if ty1 <= ty0 or tx1 <= tx0:
                            continue
                        s_ = sub_src[ty0 - dy:ty1 - dy, tx0 - dx:tx1 - dx]
                        t_ = sub[ty0:ty1, tx0:tx1]
                        np.maximum(t_, np.where(s_, np.float32(v), np.float32(0)), out=t_)
                        k += 1
                        if k % 24 == 0:
                            yield
            covs[svc] = cov
            yield

        def blur(a, r):
            a = np.asarray(a, dtype=np.float64).reshape(shape)
            p = np.pad(a, r)
            c = np.cumsum(np.cumsum(p, axis=0), axis=1)
            c = np.pad(c, ((1, 0), (1, 0)))
            k = 2 * r + 1
            return c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]

        pollution = np.minimum(1.0, blur(world.cell_ind, 3) / 30.0)
        yield
        green = np.minimum(1.0, blur(world.cell_green, 2) / float(CELL * CELL) * 1.6)
        yield
        tax_pen = (self.tax - 9) * 2.0
        h = np.full(shape, 30.0)
        for svc, wgt in SERVICE_WEIGHT.items():
            h += wgt * covs[svc]
        h += 25 * green - 45 * pollution - tax_pen
        happy = np.clip(h, 0.0, 100.0)
        land = np.asarray(world.cell_land, dtype=np.float64).reshape(shape)
        wsum = land.sum()
        self.avg_happy = float((happy * land).sum() / wsum) if wsum else 50.0
        yield
        for svc, cov in covs.items():
            self.cov[svc] = cov.ravel().astype(np.float64).tolist()
            yield
        self.pollution = pollution.ravel().tolist()
        self.green = green.ravel().tolist()
        yield
        self.happy = happy.ravel().tolist()
        yield

    def _fields_gen_py(self):
        world = self.world
        cw, ch = world.cw, world.ch
        n = cw * ch
        # zasięg usług
        for svc, R in SERVICE_RADIUS.items():
            cov = [0.0] * n
            counts = world.cell_svc[svc]
            static = world.static_svc.get(svc)
            if static:
                counts = [a + b for a, b in zip(counts, static)]
            disk = [(dx, dy, 1.0 - math.hypot(dx, dy) / (R + 1))
                    for dy in range(-R, R + 1) for dx in range(-R, R + 1)
                    if dx * dx + dy * dy <= R * R]
            stamped = 0
            for c in range(n):
                if counts[c] <= 0:
                    continue
                stamped += len(disk)
                if stamped > 20000:     # krótkie kroki: oddaj sterowanie pętli gry
                    stamped = 0
                    yield
                cx, cy = c % cw, c // cw
                for dx, dy, v in disk:
                    x, y = cx + dx, cy + dy
                    if 0 <= x < cw and 0 <= y < ch:
                        j = y * cw + x
                        if v > cov[j]:
                            cov[j] = v
            self.cov[svc] = cov
            yield
        # zanieczyszczenie i zieleń (rozmycie pudełkowe)
        blur = yield from _box_blur_gen(world.cell_ind, cw, ch, 3)
        pollution = [min(1.0, v / 30.0) for v in blur]
        yield
        area = float(CELL * CELL)
        blur = yield from _box_blur_gen(world.cell_green, cw, ch, 2)
        green = [min(1.0, v / area * 1.6) for v in blur]
        self.pollution = pollution
        self.green = green
        yield
        tax_pen = (self.tax - 9) * 2.0
        happy = [0.0] * n
        total = 0.0
        wsum = 0.0
        for c in range(n):
            if c % 8192 == 0:
                yield
            h = 30.0
            for svc, wgt in SERVICE_WEIGHT.items():
                h += wgt * self.cov[svc][c]
            h += 25 * self.green[c] - 45 * self.pollution[c] - tax_pen
            h = max(0.0, min(100.0, h))
            happy[c] = h
            land = world.cell_land[c]
            if land:
                total += h * land
                wsum += land
        self.happy = happy
        self.avg_happy = total / wsum if wsum else 50.0
        yield

    def advance_fields(self):
        """Wykonuje kolejny etap przeliczania pól (wołane co klatkę)."""
        if self.fields_job is None:
            if not self.fields_dirty:
                return
            self.fields_dirty = False
            self.fields_job = self._fields_gen()
        try:
            next(self.fields_job)
        except StopIteration:
            self.fields_job = None

    # ------------------------------------------------------------ krok
    def update(self, dt):
        for m in self.messages:
            m[1] -= dt
        self.messages = [m for m in self.messages if m[1] > 0]
        self.advance_fields()
        period = SPEEDS[self.speed]
        if period == 0:
            return
        self.acc += dt
        if self.acc >= period:
            self.acc -= period
            if self.acc > period:
                self.acc = 0.0
            self.tick()

    def set_speed(self, n):
        """Ustawia stopień tempa (0 = pauza); zwraca opis do komunikatu."""
        n = max(0, min(len(SPEEDS) - 1, n))
        self.speed = n
        if n:
            self.last_speed = n
        return self.speed_text()

    def toggle_pause(self):
        return self.set_speed(0 if self.speed else self.last_speed)

    def speed_text(self):
        from .transit import CLOCK_SPEED
        n = self.speed
        if n == 0:
            return "Tempo: pauza"
        return (f"Tempo: {SPEED_NAMES[n]} - zegar x{CLOCK_SPEED[n]}, "
                f"tydzień co {SPEEDS[n]:g} s".replace(".", ","))

    def _update_demand(self):
        pop = self.population
        jobs = self.jobs_c + self.jobs_i + self.jobs_public
        tax_pen = (self.tax - 9) * 0.06
        workers = 0.45 * pop
        happy_term = (self.avg_happy - 50) / 100
        r = 0.25 + 2 * (jobs - workers) / (workers + 100) - tax_pen + happy_term
        c = 0.1 + 2 * (0.22 * pop - self.jobs_c) / (0.22 * pop + 100) - tax_pen
        i = 0.05 + 2 * (0.18 * pop - self.jobs_i) / (0.18 * pop + 100) - tax_pen
        clamp = lambda v: max(-1.0, min(1.0, v))  # noqa: E731
        self.demand = {"R": clamp(r), "C": clamp(c), "I": clamp(i)}

    def tick(self):
        self.week += 1
        self._update_demand()
        self._grow()
        self._budget()

    def _grow(self):
        world = self.world
        W = world.w
        ter, hgt = world.terrain, world.height
        if len(self.growable) > 4 * len(self.growable_set) + 100:
            self.growable = [i for i in self.growable if i in self.growable_set]
        sample = self.growable if len(self.growable) <= 300 else random.sample(self.growable, 300)
        rnd = random.random
        for i in sample:
            t = ter[i]
            x, y = i % W, i // W
            if t in T.ZONES:
                key = T.ZONES[t]
                d = self.demand[key]
                if d <= 0:
                    continue
                h = self.happy[world.cell_of(x, y)]
                if h < 20 or not world.has_road_access(x, y):
                    continue
                if rnd() < d * (0.3 + h / 100) * 0.5:
                    world.set(x, y, T.ZONE_BUILDING[t], 1)
            elif t in T.BUILDING_ZONE and not (hgt[i] & T.HISTORIC):
                key = T.ZONES[T.BUILDING_ZONE[t]]
                d = self.demand[key]
                lv = hgt[i] & T.LEVEL_MASK
                h = self.happy[world.cell_of(x, y)]
                if t == T.BLD_R:
                    maxlv = 1 + int(h // 12)
                elif t == T.BLD_C:
                    maxlv = 1 + int(h // 15)
                else:
                    maxlv = 3
                if d > 0.15 and lv < maxlv and rnd() < d * 0.08:
                    world.set(x, y, t, lv + 1)
                elif (d < -0.2 or h < 15) and rnd() < 0.05:
                    if lv > 1:
                        world.set(x, y, t, lv - 1)
                    else:
                        world.set(x, y, T.BUILDING_ZONE[t], 0)
            else:
                self.growable_set.discard(i)

    def _budget(self, apply=True):
        c = self.world.count
        tax = self.tax / 100.0
        income = self.population * tax * 2.2 + (self.jobs_c + self.jobs_i) * tax * 3.0
        services = c[T.SCHOOL] + c[T.HEALTH] + c[T.POLICE] + c[T.FIRE] + c[T.CIVIC] + c[T.STOP]
        expense = (UPKEEP_ROAD * (c[T.ROAD] + c[T.ROAD_MAJOR])
                   + UPKEEP_SERVICE * services + UPKEEP_PARK * c[T.PARK])
        self.last_income = income
        self.last_expense = expense
        if not apply:
            return
        was_positive = self.money >= 0
        self.money += income - expense
        if was_positive and self.money < 0:
            self.message("Budżet miasta jest na minusie! Podnieś podatki lub ogranicz wydatki.", 6)

    # ------------------------------------------------------------ zapis
    def state(self):
        s = {"money": self.money, "tax": self.tax, "week": self.week,
             "growable": sorted(self.growable_set)}
        if getattr(self, "transit", None) is not None:
            s["clock"] = self.transit.state()
        return s

    def load_state(self, s):
        self.money = s["money"]
        self.tax = s["tax"]
        self.week = s["week"]
        self.growable_set = set(s.get("growable", []))
        self.growable = list(self.growable_set)
        if getattr(self, "transit", None) is not None and "clock" in s:
            self.transit.load_state(s["clock"])
        self.fields_dirty = True
        self._recompute_now()
        self._update_demand()


def _box_blur_gen(src, w, h, r):
    """Jak _box_blur, ale oddaje sterowanie co kilkadziesiąt wierszy (generator)."""
    tmp = [0.0] * (w * h)
    for y in range(h):
        if y % 64 == 0:
            yield
        row = y * w
        acc = 0.0
        for x in range(-r, w + r):
            if 0 <= x + r < w:
                acc += src[row + x + r]
            if 0 <= x - r - 1 < w:
                acc -= src[row + x - r - 1]
            if 0 <= x < w:
                tmp[row + x] = acc
    out = [0.0] * (w * h)
    for x in range(w):
        if x % 64 == 0:
            yield
        acc = 0.0
        for y in range(-r, h + r):
            if 0 <= y + r < h:
                acc += tmp[(y + r) * w + x]
            if 0 <= y - r - 1 < h:
                acc -= tmp[(y - r - 1) * w + x]
            if 0 <= y < h:
                out[y * w + x] = acc
    return out


def _box_blur(src, w, h, r):
    """Rozmycie pudełkowe (separowalne) listy w x h; zwraca sumy w oknie."""
    tmp = [0.0] * (w * h)
    for y in range(h):
        row = y * w
        acc = 0.0
        for x in range(-r, w + r):
            if x + r < w and x + r >= 0:
                acc += src[row + x + r]
            if 0 <= x - r - 1 < w:
                acc -= src[row + x - r - 1]
            if 0 <= x < w:
                tmp[row + x] = acc
    out = [0.0] * (w * h)
    for x in range(w):
        acc = 0.0
        for y in range(-r, h + r):
            if 0 <= y + r < h:
                acc += tmp[(y + r) * w + x]
            if 0 <= y - r - 1 < h:
                acc -= tmp[(y - r - 1) * w + x]
            if 0 <= y < h:
                out[y * w + x] = acc
    return out
