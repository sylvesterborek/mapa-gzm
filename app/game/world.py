"""Model mapy: warstwy kafelków sklejone z wybranych gmin GZM + liczniki symulacji.

Każda gmina jest przygotowana osobno (tools/rasterize.py) we wspólnej siatce
metropolii, więc dowolny zestaw gmin skleja się przez wklejenie ich warstw w jeden
prostokąt. Geometria do rysowania (budynki, drogi, drzewa) leży w sektorach
128x128 kafelków i jest doczytywana dopiero, gdy kamera do niej dojedzie.

Bez numpy (pygbag/WebAssembly) działa wolniej, ale działa: warstwy to bytearray / array.
"""
import json
import os
import struct
import zlib
from array import array
from collections import OrderedDict

from . import tiles as T

CELL = 8  # rozmiar komórki symulacji (8x8 kafelków = 80 m)
BUCKET = 8  # rozmiar kubełka indeksu przestrzennego wektorów (kafelki)
MODIFIED = 1  # flaga: kafelek zmieniony przez gracza (rysowany kafelkiem, nie wektorem)
MAX_SECTORS = 320  # ile sektorów wektorów trzymać w pamięci naraz


def load_index(assets):
    with open(os.path.join(assets, "cities", "index.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def _bucket_bbox(bucket, i, ps, pad=0):
    xs = [p[0] for p in ps]
    ys = [p[1] for p in ps]
    for by in range((int(min(ys)) - pad) // BUCKET, (int(max(ys)) + pad) // BUCKET + 1):
        for bx in range((int(min(xs)) - pad) // BUCKET, (int(max(xs)) + pad) // BUCKET + 1):
            bucket.setdefault((bx, by), []).append(i)


class Sector:
    """Geometria jednego sektora (ze wszystkich wybranych gmin), w kafelkach mapy (float)."""
    __slots__ = ("buildings", "bld_bucket", "areas", "area_bucket", "lines", "line_bucket",
                 "trees", "tree_bucket")

    def __init__(self):
        self.buildings = {}
        self.bld_bucket = {}
        self.areas = []
        self.area_bucket = {}
        self.lines = []
        self.line_bucket = {}
        self.trees = []
        self.tree_bucket = {}

    def add(self, data, ox, oy, base):
        """Dodaje dane sektora jednej gminy; ox, oy - przesunięcie (globalne -> mapa)."""
        def pts(flat):
            return [(flat[i] / 10.0 - ox, flat[i + 1] / 10.0 - oy) for i in range(0, len(flat), 2)]

        for bid, kind, lv, var, outer, inner in data["buildings"]:
            o = pts(outer)
            cx = sum(p[0] for p in o) / len(o)
            cy = sum(p[1] for p in o) / len(o)
            gid = base | bid
            self.buildings[gid] = (gid, kind, lv, var, o, pts(inner) if inner else None, cx, cy)
            self.bld_bucket.setdefault((int(cx) // BUCKET, int(cy) // BUCKET), []).append(gid)
        for tile, ext, holes in data["areas"]:
            e = pts(ext)
            i = len(self.areas)
            self.areas.append((tile, e, [pts(h) for h in holes]))
            _bucket_bbox(self.area_bucket, i, e)
        for cls, width, flat in data["lines"]:
            ps = pts(flat)
            i = len(self.lines)
            self.lines.append((cls, width / 10.0, ps))
            _bucket_bbox(self.line_bucket, i, ps, pad=2)
        tr = data["trees"]
        for k in range(0, len(tr), 2):
            x, y = tr[k] / 10.0 - ox, tr[k + 1] / 10.0 - oy
            self.tree_bucket.setdefault((int(x) // BUCKET, int(y) // BUCKET), []).append(len(self.trees))
            self.trees.append((x, y))


class Vectors:
    """Leniwy dostęp do sektorów wektorów wybranych gmin."""

    def __init__(self, sources, ox, oy, sector=128):
        # sources: [(ścieżka vec.bin, baza id budynków)]
        self.ox, self.oy = ox, oy
        self.S = sector
        self.files = []
        self.pois = []
        for path, base in sources:
            with open(path, "rb") as f:
                magic = f.read(4)
                if magic != b"VEC2":
                    raise ValueError(f"{path}: nieznany format wektorów")
                n = struct.unpack("<I", f.read(4))[0]
                head = json.loads(f.read(n).decode("utf-8"))
            secs = {tuple(int(v) for v in k.split(",")): tuple(v) for k, v in head["sectors"].items()}
            self.files.append((path, 8 + n, secs, base))
            self.pois += [(x / 10.0 - ox, y / 10.0 - oy, typ, name) for x, y, typ, name in head["pois"]]
        self.cache = OrderedDict()
        self.loads = 0

    def sector(self, x, y):
        """Sektor zawierający kafelek mapy (x, y)."""
        key = ((int(x) + self.ox) // self.S, (int(y) + self.oy) // self.S)
        s = self.cache.get(key)
        if s is not None:
            self.cache.move_to_end(key)
            return s
        s = Sector()
        for path, data_off, secs, base in self.files:
            loc = secs.get(key)
            if loc is None:
                continue
            with open(path, "rb") as f:
                f.seek(data_off + loc[0])
                blob = f.read(loc[1])
            s.add(json.loads(zlib.decompress(blob).decode("utf-8")), self.ox, self.oy, base)
        self.loads += 1
        self.cache[key] = s
        while len(self.cache) > MAX_SECTORS:
            self.cache.popitem(last=False)
        return s

    @staticmethod
    def query(bucket, x0, y0, x1, y1):
        """Unikalne id z kubełków pokrywających prostokąt kafelków [x0, x1) x [y0, y1)."""
        out = []
        seen = set()
        for by in range(int(y0) // BUCKET, (int(y1) - 1) // BUCKET + 1):
            for bx in range(int(x0) // BUCKET, (int(x1) - 1) // BUCKET + 1):
                for i in bucket.get((bx, by), ()):
                    if i not in seen:
                        seen.add(i)
                        out.append(i)
        return out


def selection_key(ids, order):
    """Krótki identyfikator zestawu gmin (do zapisu gry)."""
    ids = [c for c in order if c in ids]
    if len(ids) == len(order):
        return "gzm"
    if len(ids) <= 3:
        return "+".join(ids)
    return f"{len(ids)}g_" + format(zlib.crc32(",".join(ids).encode()), "08x")


def selection_title(ids, index):
    names = [index["cities"][c]["title"] for c in index["cities"] if c in ids]
    if len(names) == len(index["cities"]):
        return "Metropolia GZM"
    if len(names) <= 2:
        return " + ".join(names)
    return f"{names[0]} + {len(names) - 1} gmin"


class World:
    def __init__(self, assets, ids):
        index = load_index(assets)
        order = list(index["cities"])
        ids = [c for c in order if c in ids]
        if not ids:
            raise ValueError("Nie wybrano żadnej gminy")
        S = index.get("sector", 128)
        infos = [index["cities"][c] for c in ids]
        # prostokąt mapy w siatce GZM, początek wyrównany do sektora
        X0 = min(i["x"] for i in infos) // S * S
        Y0 = min(i["y"] for i in infos) // S * S
        X1 = max(i["x"] + i["width"] for i in infos)
        Y1 = max(i["y"] + i["height"] for i in infos)
        self.ox, self.oy = X0, Y0
        self.w = W = X1 - X0
        self.h = H = Y1 - Y0
        n = W * H
        self.terrain = bytearray(n)            # T.OUT == 0
        self.height = bytearray(n)
        self.flags = bytearray(n)
        self.city = bytearray(n)               # numer gminy (pozycja w indeksie + 1), 0 = poza
        self.names = array("H", bytes(2 * n))
        self.bld = array("H", bytes(2 * n))
        self.removed = set()                   # id budynków OSM wyburzonych przez gracza
        self.city_ids = ids
        self.city_title = {}                   # numer -> nazwa gminy
        self.city_key = {}                     # numer -> identyfikator gminy (np. "katowice")
        self.city_names = {}                   # numer -> lista nazw (ulice, adresy, obiekty)
        pop = sum_r = sum_c = sum_i = 0
        starts = []
        try:   # prawdziwa liczba mieszkańców (GUS BDL, tools/fetch_stats.py) zamiast szacunku
            with open(os.path.join(assets, "cities", "stats.json"), "r", encoding="utf-8") as f:
                gus = {c: r["pop"][0] for c, r in json.load(f)["cities"].items() if r.get("pop")}
        except (OSError, ValueError, KeyError):
            gus = {}
        vec_sources = []
        for cid in ids:
            info = index["cities"][cid]
            num = order.index(cid) + 1
            d = os.path.join(assets, "cities", cid)
            with open(os.path.join(d, "meta.json"), "r", encoding="utf-8") as f:
                meta = json.load(f)
            with open(os.path.join(d, "map.bin"), "rb") as f:
                blob = zlib.decompress(f.read())
            self._paste(blob, meta["x"] - X0, meta["y"] - Y0, meta["width"], meta["height"], num,
                        single=len(ids) == 1)
            self.city_title[num] = meta["title"]
            self.city_key[num] = cid
            self.city_names[num] = meta["names"]
            meta["population"] = int(gus.get(cid, meta["population"]))
            pop += meta["population"]
            sum_r += meta["sum_r"]
            sum_c += meta["sum_c"]
            sum_i += meta["sum_i"]
            starts.append((meta["population"], meta["start"]))
            vec_sources.append((os.path.join(d, "vec.bin"), num << 16))
        start = max(starts)[1]
        self.meta = {
            "width": W, "height": H, "region": selection_key(ids, order),
            "title": selection_title(ids, index), "cities": ids,
            "population": pop,
            "k_r": pop / max(1, sum_r), "k_c": 0.22 * pop / max(1, sum_c), "k_i": 0.18 * pop / max(1, sum_i),
            "start": [start[0] - X0, start[1] - Y0],
            "area_km2": round(sum(i["area_km2"] for i in infos), 1),
        }
        self.vec = Vectors(vec_sources, X0, Y0, S)
        self.static_svc = {}      # stałe liczniki usług w komórkach (np. przystanki GTFS)
        self.route_cells = None   # komórki (8x8) w pobliżu tras komunikacji (liczone przy pierwszym użyciu)
        self.route_builder = None

        self.cw = (W + CELL - 1) // CELL
        self.ch = (H + CELL - 1) // CELL
        self.listeners = []  # wywoływane (x, y) po zmianie kafelka
        self.recount()

    def _paste(self, blob, x, y, w, h, num, single):
        """Wkleja warstwy gminy (w, h) w punkt (x, y) mapy - tylko kafelki w jej granicach."""
        n = w * h
        W = self.w
        try:
            import numpy as np
        except ImportError:
            np = None
        if np is not None:
            ter = np.frombuffer(blob, dtype=np.uint8, count=n).reshape(h, w)
            hgt = np.frombuffer(blob, dtype=np.uint8, count=n, offset=n).reshape(h, w)
            nam = np.frombuffer(blob, dtype="<u2", count=n, offset=2 * n).reshape(h, w)
            bld = np.frombuffer(blob, dtype="<u2", count=n, offset=4 * n).reshape(h, w)
            m = ter != T.OUT
            for dst, src in ((self.terrain, ter), (self.height, hgt)):
                v = np.frombuffer(dst, dtype=np.uint8).reshape(self.h, W)[y:y + h, x:x + w]
                v[m] = src[m]
            for dst, src in ((self.names, nam), (self.bld, bld)):
                v = np.frombuffer(dst, dtype=np.uint16).reshape(self.h, W)[y:y + h, x:x + w]
                v[m] = src[m]
            np.frombuffer(self.city, dtype=np.uint8).reshape(self.h, W)[y:y + h, x:x + w][m] = num
            return
        names = array("H")
        names.frombytes(blob[2 * n:4 * n])
        bld = array("H")
        bld.frombytes(blob[4 * n:6 * n])
        for r in range(h):
            s0 = r * w
            d0 = (y + r) * W + x
            if single:   # jedna gmina: całe wiersze
                self.terrain[d0:d0 + w] = blob[s0:s0 + w]
                self.height[d0:d0 + w] = blob[n + s0:n + s0 + w]
                self.names[d0:d0 + w] = names[s0:s0 + w]
                self.bld[d0:d0 + w] = bld[s0:s0 + w]
                row = blob[s0:s0 + w]
                self.city[d0:d0 + w] = bytes(num if t else 0 for t in row)
                continue
            for k in range(w):
                t = blob[s0 + k]
                if t != T.OUT:
                    self.terrain[d0 + k] = t
                    self.height[d0 + k] = blob[n + s0 + k]
                    self.names[d0 + k] = names[s0 + k]
                    self.bld[d0 + k] = bld[s0 + k]
                    self.city[d0 + k] = num

    # ------------------------------------------------------------ dostęp
    def inside(self, x, y):
        return 0 <= x < self.w and 0 <= y < self.h

    def get(self, x, y):
        return self.terrain[y * self.w + x]

    def levels(self, x, y):
        return self.height[y * self.w + x] & T.LEVEL_MASK

    def is_historic(self, x, y):
        return bool(self.height[y * self.w + x] & T.HISTORIC)

    def name(self, x, y):
        i = y * self.w + x
        lst = self.city_names.get(self.city[i])
        k = self.names[i]
        return lst[k] if lst and k < len(lst) else ""

    def city_name(self, x, y):
        return self.city_title.get(self.city[y * self.w + x], "")

    def set(self, x, y, tile, levels=0, historic=False):
        i = y * self.w + x
        self._account(i, -1)
        self.terrain[i] = tile
        self.height[i] = (levels & T.LEVEL_MASK) | (T.HISTORIC if historic else 0)
        self.flags[i] |= MODIFIED
        if tile not in T.BUILDINGS and tile not in T.ROADS:
            self.names[i] = 0 if tile in (T.EMPTY, T.ZONE_R, T.ZONE_C, T.ZONE_I) else self.names[i]
        self._account(i, +1)
        for cb in self.listeners:
            cb(x, y)

    def building_id(self, x, y):
        i = y * self.w + x
        b = self.bld[i]
        if not b:
            return 0
        gid = (self.city[i] << 16) | b
        return gid if gid not in self.removed else 0

    def building_tiles(self, gid, x, y):
        """Kafelki budynku OSM: spójny obszar o tym samym id wokół (x, y)."""
        W, H = self.w, self.h
        num, b = gid >> 16, gid & 0xFFFF
        bld, city = self.bld, self.city
        seen = {y * W + x}
        stack = [y * W + x]
        out = []
        while stack and len(out) < 20000:
            i = stack.pop()
            if bld[i] != b or city[i] != num:
                continue
            out.append(i)
            cx, cy = i % W, i // W
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    xx, yy = cx + dx, cy + dy
                    if 0 <= xx < W and 0 <= yy < H:
                        j = yy * W + xx
                        if j not in seen:
                            seen.add(j)
                            stack.append(j)
        return out

    def remove_building(self, gid, x, y):
        """Wyburza cały budynek OSM (wszystkie jego kafelki)."""
        if not gid or gid in self.removed:
            return
        self.removed.add(gid)
        W = self.w
        for i in self.building_tiles(gid, x, y):
            if self.terrain[i] in T.BUILDINGS and self.height[i] & T.HISTORIC:
                self.set(i % W, i // W, T.EMPTY)

    def near_route(self, x, y):
        if self.route_cells is None and self.route_builder is not None:
            self.route_builder()
        if self.route_cells is None:
            return False
        cx, cy = x // CELL, y // CELL
        cw = self.cw
        rc = self.route_cells
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                xx, yy = cx + dx, cy + dy
                if 0 <= xx < cw and 0 <= yy < self.ch and rc[yy * cw + xx]:
                    return True
        return False

    # ------------------------------------------------------- liczniki
    def recount(self):
        self.count = [0] * T.COUNT
        self.lv_sum = [0] * T.COUNT          # suma kondygnacji wg typu
        ncell = self.cw * self.ch
        self.cell_ind = [0.0] * ncell        # kondygnacje przemysłu w komórce
        self.cell_green = [0] * ncell        # kafelki zieleni w komórce
        self.cell_road = [0] * ncell
        self.cell_land = [0] * ncell         # kafelki w granicach miasta
        self.cell_svc = {k: [0] * ncell for k in T.SERVICES}
        try:
            self._recount_numpy()
        except ImportError:
            for i in range(self.w * self.h):
                self._account(i, +1)

    def _recount_numpy(self):
        """Szybkie liczenie statystyk (numpy) - przy dużych mapach pętla trwa za długo."""
        import numpy as np
        W, H, C = self.w, self.h, CELL
        ter = np.frombuffer(self.terrain, dtype=np.uint8).reshape(H, W)
        lv = (np.frombuffer(self.height, dtype=np.uint8) & T.LEVEL_MASK).reshape(H, W)
        self.count = np.bincount(ter.ravel(), minlength=T.COUNT)[:T.COUNT].tolist()
        self.lv_sum = np.bincount(ter.ravel(), weights=lv.ravel(), minlength=T.COUNT)[:T.COUNT] \
            .astype(np.int64).tolist()
        ph, pw = self.ch * C - H, self.cw * C - W

        def cells(a):
            a = np.pad(a, ((0, ph), (0, pw)))
            return a.reshape(self.ch, C, self.cw, C).sum(axis=(1, 3), dtype=np.int64).ravel().tolist()

        self.cell_land = cells(ter != T.OUT)
        self.cell_green = cells(np.isin(ter, list(T.GREEN)))
        self.cell_road = cells(np.isin(ter, list(T.ROADS)))
        self.cell_ind = [float(v) for v in cells(np.where(ter == T.BLD_I, lv, 0))]
        for k in self.cell_svc:
            self.cell_svc[k] = cells(ter == k)

    def _account(self, i, sign):
        t = self.terrain[i]
        self.count[t] += sign
        lv = self.height[i] & T.LEVEL_MASK
        if lv:
            self.lv_sum[t] += sign * lv
        if t == T.OUT:
            return
        x = i % self.w
        y = i // self.w
        c = (y // CELL) * self.cw + (x // CELL)
        self.cell_land[c] += sign
        if t == T.BLD_I:
            self.cell_ind[c] += sign * lv
        elif t in T.GREEN:
            self.cell_green[c] += sign
        elif t in T.ROADS:
            self.cell_road[c] += sign
        elif t in self.cell_svc:
            self.cell_svc[t][c] += sign

    def cell_of(self, x, y):
        return (y // CELL) * self.cw + (x // CELL)

    # ------------------------------------------------------- pomocnicze
    def has_road_access(self, x, y, r=3):
        W, H, ter = self.w, self.h, self.terrain
        for yy in range(max(0, y - r), min(H, y + r + 1)):
            row = yy * W
            for xx in range(max(0, x - r), min(W, x + r + 1)):
                t = ter[row + xx]
                if t == T.ROAD or t == T.ROAD_MAJOR or t == T.PLAZA:
                    return True
        return False

    # ------------------------------------------------------- zapis
    def modified(self):
        """Indeksy kafelków zmienionych przez gracza."""
        fl = self.flags
        try:
            import numpy as np
            return np.flatnonzero(np.frombuffer(fl, dtype=np.uint8) & MODIFIED).tolist()
        except ImportError:
            out = []
            i = fl.find(MODIFIED)
            while i >= 0:
                out.append(i)
                i = fl.find(MODIFIED, i + 1)
            return out

    def dump_changes(self):
        """Tylko zmienione kafelki: indeks (u32), teren, wysokość - mały zapis nawet dla całej GZM."""
        idx = self.modified()
        ia = array("I", idx)
        vals = bytes(self.terrain[i] for i in idx) + bytes(self.height[i] for i in idx)
        return zlib.compress(struct.pack("<I", len(idx)) + ia.tobytes() + vals, 6)

    def load_changes(self, blob, removed=()):
        raw = zlib.decompress(blob)
        k = struct.unpack("<I", raw[:4])[0]
        ia = array("I")
        ia.frombytes(raw[4:4 + 4 * k])
        ter = raw[4 + 4 * k:4 + 5 * k]
        hgt = raw[4 + 5 * k:4 + 6 * k]
        n = self.w * self.h
        for j, i in enumerate(ia):
            if i >= n:
                raise ValueError("Zapis nie pasuje do mapy")
            self.terrain[i] = ter[j]
            self.height[i] = hgt[j]
            self.flags[i] |= MODIFIED
        self.removed = set(removed)
        self.recount()
