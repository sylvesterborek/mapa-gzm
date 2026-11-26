"""Rysowanie geometrii OSM w rzucie izometrycznym (budynki, drogi, tereny, drzewa).

Punkt (x, y) w układzie kafelków trafia na ekran tak samo jak górny wierzchołek
kafelka:  sx = ox + (x - y) * w/2,  sy = oy + (x + y) * w/4.
"""
import math

import pygame

from . import tiles as T
from .sprites import lvl_px, shade, mix, MAX_DRAW_LEVELS

INV_SQRT2 = 1 / math.sqrt(2)

# ------------------------------------------------------------------ kolory
BASE_GROUND = (182, 184, 160)
AREA_COLORS = {
    T.FARMLAND: (196, 190, 118),
    T.GRASS: (132, 176, 96),
    T.BROWNFIELD: (160, 148, 124),
    T.CEMETERY: (118, 146, 104),
    T.FOREST: (70, 120, 62),
    T.PARK: (112, 178, 92),
    T.SPORT: (96, 164, 92),
    T.PARKING: (150, 150, 152),
    T.PLAZA: (200, 190, 168),
    T.WATER: (74, 134, 200),
}
LINE_STYLE = {
    # klasa: (kolor, kolor obrzeża lub None)
    "river": ((74, 134, 200), None),
    "rail": ((128, 116, 104), None),
    "plaza": ((204, 194, 172), None),
    "road": ((92, 94, 100), (176, 174, 168)),
    "major": ((72, 74, 80), (170, 168, 160)),
}
LINE_ORDER = {"river": 0, "rail": 1, "plaza": 2, "road": 3, "major": 4}

WALLS = {
    T.BLD_R: [(226, 216, 196), (210, 192, 170), (196, 160, 136), (232, 228, 216)],
    "house": [(236, 228, 210), (222, 206, 180), (240, 236, 226), (214, 196, 168)],
    T.BLD_C: [(160, 184, 206), (196, 200, 206), (214, 204, 184), (140, 170, 196)],
    T.BLD_I: [(194, 188, 172), (176, 176, 170), (204, 194, 164), (186, 174, 150)],
    T.SCHOOL: [(232, 200, 120)], T.HEALTH: [(240, 240, 246)],
    T.POLICE: [(110, 126, 186)], T.FIRE: [(214, 92, 76)],
    T.CHURCH: [(220, 210, 194), (200, 160, 130)], T.OUTBUILDING: [(170, 160, 148), (150, 146, 140)],
    T.CIVIC: [(228, 212, 176), (214, 190, 160)], T.POWER: [(176, 176, 120)],
}
ROOFS = {
    T.BLD_R: [(150, 150, 150), (128, 126, 124), (168, 156, 146), (118, 122, 130)],
    "house": [(178, 82, 60), (150, 72, 56), (122, 94, 84), (190, 112, 80)],
    T.BLD_C: [(190, 196, 204), (170, 176, 184), (204, 200, 190), (150, 160, 172)],
    T.BLD_I: [(150, 150, 150), (136, 136, 140), (164, 160, 150), (126, 130, 128)],
    T.SCHOOL: [(186, 120, 76)], T.HEALTH: [(206, 210, 218)], T.POLICE: [(70, 84, 140)],
    T.FIRE: [(160, 54, 46)], T.CHURCH: [(96, 116, 106), (150, 80, 60)],
    T.OUTBUILDING: [(120, 112, 104), (104, 104, 108)], T.CIVIC: [(120, 140, 120), (160, 90, 70)],
    T.POWER: [(140, 140, 80)],
}


def building_colors(kind, lv, var, has_inner):
    key = "house" if kind == T.BLD_R and (lv <= 2 or has_inner) else kind
    walls = WALLS.get(key, WALLS[T.BLD_R])
    roofs = ROOFS.get(key, ROOFS[T.BLD_R])
    return walls[var % len(walls)], roofs[var % len(roofs)]


# ------------------------------------------------------------------ helpers
class Iso:
    """Przelicznik układ kafelków -> piksele powierzchni (z obrotem widoku rot = 0..3).

    view*: kafelki (x, y) -> widok (u, v); proj*: widok -> piksele; pt/pts: oba naraz.
    """
    __slots__ = ("w", "hw", "hh", "ox", "oy", "rot")

    def __init__(self, w, ox, oy, rot=0):
        self.w = w
        self.hw = w / 2
        self.hh = w / 4
        self.ox = ox
        self.oy = oy
        self.rot = rot

    def view(self, x, y):
        r = self.rot
        if r == 0:
            return x, y
        if r == 1:
            return y, -x
        if r == 2:
            return -x, -y
        return -y, x

    def view_pts(self, ps):
        r = self.rot
        if r == 0:
            return list(ps)
        if r == 1:
            return [(y, -x) for x, y in ps]
        if r == 2:
            return [(-x, -y) for x, y in ps]
        return [(-y, x) for x, y in ps]

    def proj_pts(self, uv):
        ox, oy, hw, hh = self.ox, self.oy, self.hw, self.hh
        return [(ox + (u - v) * hw, oy + (u + v) * hh) for u, v in uv]

    def pt(self, x, y):
        u, v = self.view(x, y)
        return (self.ox + (u - v) * self.hw, self.oy + (u + v) * self.hh)

    def pts(self, ps):
        return self.proj_pts(self.view_pts(ps))


def draw_area(surf, iso, tile, ext, holes, hole_color):
    col = AREA_COLORS.get(tile)
    if col is None:
        return
    pygame.draw.polygon(surf, col, iso.pts(ext))
    for h in holes:
        pygame.draw.polygon(surf, hole_color, iso.pts(h))


def _band(surf, iso, ps, width, color):
    """Gładki pas o szerokości `width` (kafelki) wzdłuż linii łamanej."""
    w = iso.w
    if width * w * 0.7 < 1.5:
        if len(ps) >= 2:
            pygame.draw.lines(surf, color, False, iso.pts(ps), 1)
        return
    half = width / 2
    rx = half * w * INV_SQRT2
    ry = rx / 2
    for i in range(len(ps) - 1):
        x0, y0 = ps[i]
        x1, y1 = ps[i + 1]
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy)
        if ln < 1e-6:
            continue
        nx, ny = -dy / ln * half, dx / ln * half
        quad = iso.pts([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)])
        pygame.draw.polygon(surf, color, quad)
    if rx >= 1.5:
        for x, y in ps:
            cx, cy = iso.pt(x, y)
            pygame.draw.ellipse(surf, color, (cx - rx, cy - ry, 2 * rx, 2 * ry))


def draw_lines(surf, iso, lines):
    """lines: lista (klasa, szerokość, punkty). Rysuje w kolejności klas."""
    w = iso.w
    # szerokości z OSM są „w liniach rozgraniczających” - na rysunku węższe
    lines = sorted(((c, wd * (0.75 if c in ('road', 'major') else 1.0), ps) for c, wd, ps in lines),
                   key=lambda l: LINE_ORDER.get(l[0], 9))
    # obrzeża (chodniki) pod wszystkimi drogami
    if w >= 32:
        for cls, width, ps in lines:
            col, edge = LINE_STYLE[cls]
            if edge:
                _band(surf, iso, ps, width + 0.22, edge)
    for cls, width, ps in lines:
        col, edge = LINE_STYLE[cls]
        _band(surf, iso, ps, width if cls != "rail" else width * 0.8, col)
        if cls == "rail" and w >= 16:
            for off in (-0.12, 0.12):
                _offset_line(surf, iso, ps, off, (70, 60, 54), max(1, w // 32))
    # linie środkowe na drogach głównych
    if w >= 32:
        for cls, width, ps in lines:
            if cls == "major":
                _dashed(surf, iso, ps, (236, 226, 170), max(1, w // 32))
            elif cls == "road" and w >= 64:
                _dashed(surf, iso, ps, (200, 200, 200), 1)


def _offset_line(surf, iso, ps, off, color, width):
    out = []
    for i in range(len(ps) - 1):
        x0, y0 = ps[i]
        x1, y1 = ps[i + 1]
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy) or 1
        nx, ny = -dy / ln * off, dx / ln * off
        out.append(((x0 + nx, y0 + ny), (x1 + nx, y1 + ny)))
    for a, b in out:
        pygame.draw.line(surf, color, iso.pt(*a), iso.pt(*b), width)


def _dashed(surf, iso, ps, color, width, dash=0.6, gap=0.6):
    for i in range(len(ps) - 1):
        x0, y0 = ps[i]
        x1, y1 = ps[i + 1]
        ln = math.hypot(x1 - x0, y1 - y0)
        if ln < 1e-6:
            continue
        t = 0.0
        while t < ln:
            t1 = min(ln, t + dash)
            a = (x0 + (x1 - x0) * t / ln, y0 + (y1 - y0) * t / ln)
            b = (x0 + (x1 - x0) * t1 / ln, y0 + (y1 - y0) * t1 / ln)
            pygame.draw.line(surf, color, iso.pt(*a), iso.pt(*b), width)
            t += dash + gap


# ------------------------------------------------------------------ budynki
def building_extent(b, iso):
    """Prostokąt (x0, y0, x1, y1) zajmowany przez budynek na powierzchni."""
    P = iso.pts(b[4])
    H = min(b[2], MAX_DRAW_LEVELS) * lvl_px(iso.w) + iso.w // 4 + 2
    xs = [p[0] for p in P]
    ys = [p[1] for p in P]
    return min(xs), min(ys) - H, max(xs), max(ys)


def draw_building(surf, iso, b):
    bid, kind, lv, var, outer, inner, cx, cy = b
    w = iso.w
    lp = lvl_px(w)
    lvd = max(1, min(lv, MAX_DRAW_LEVELS))
    H = lvd * lp
    wall, roof = building_colors(kind, lv, var, inner is not None)
    VW = iso.view_pts(outer)      # widok (u, v): ściany i głębokość względem obróconej kamery
    P = iso.proj_pts(VW)
    n = len(outer)
    walls = []
    for i in range(n):
        j = (i + 1) % n
        x0, y0 = VW[i]
        x1, y1 = VW[j]
        ex, ey = x1 - x0, y1 - y0
        nx, ny = ey, -ex           # normalna zewnętrzna (orientacja dodatnia)
        if nx + ny <= 1e-9:
            continue               # ściana odwrócona od widza
        t = (nx - ny) / (abs(nx) + abs(ny))
        walls.append((x0 + y0 + x1 + y1, i, j, 0.80 + 0.12 * t))
    walls.sort()
    detail = w >= 32
    for _, i, j, f in walls:
        a, b2 = P[i], P[j]
        col = shade(wall, f)
        pygame.draw.polygon(surf, col, [a, b2, (b2[0], b2[1] - H), (a[0], a[1] - H)])
        if detail and abs(b2[0] - a[0]) > 4:
            # paski okien na każdej kondygnacji
            glass = shade(wall, f * 0.62) if kind != T.BLD_C else shade((90, 120, 150), f)
            ww = max(1, lp // 3)
            ax = a[0] + (b2[0] - a[0]) * 0.12
            ay = a[1] + (b2[1] - a[1]) * 0.12
            bx = a[0] + (b2[0] - a[0]) * 0.88
            by = a[1] + (b2[1] - a[1]) * 0.88
            for k in range(lvd):
                off = (k + 0.55) * lp
                pygame.draw.line(surf, glass, (ax, ay - off), (bx, by - off), ww)
        elif w >= 16:
            pygame.draw.line(surf, shade(col, 0.85), (a[0], a[1] - H), (a[0], a[1]), 1)
    R = [(x, y - H) for x, y in P]
    if inner is not None and w >= 8:
        # dach kopertowy: obrzeże ciemniejsze, środek wyżej i jaśniejszy
        ridge = max(2, int(lp * 1.3))
        Q = [(x, y - H - ridge) for x, y in iso.pts(inner)]
        pygame.draw.polygon(surf, shade(roof, 0.82), R)
        pygame.draw.polygon(surf, roof, Q)
        if w >= 32:
            pygame.draw.polygon(surf, shade(roof, 0.7), Q, 1)
    else:
        pygame.draw.polygon(surf, roof, R)
        if w >= 16:
            pygame.draw.polygon(surf, shade(roof, 0.78), R, 1)
            if w >= 32 and kind in (T.BLD_R, T.BLD_C, T.BLD_I) and lv >= 3:
                # attyka / urządzenia na dachu
                mx = cx_screen(R) + ((bid * 7) % 5 - 2) * w / 16
                my = cy_screen(R) + ((bid * 3) % 3 - 1) * w / 32
                s = max(2, w // 16)
                pygame.draw.rect(surf, shade(roof, 0.7), (mx - s, my - s, 2 * s, s + 1))
    if kind == T.CHURCH and lv >= 1 and w >= 16:
        # wieża w środku obrysu
        sx, sy = iso.pt(cx, cy)
        tw = max(2, w // 8)
        th = lp * 5
        pygame.draw.rect(surf, shade(wall, 0.9), (sx - tw, sy - H - th, tw * 2, th))
        pygame.draw.polygon(surf, (90, 110, 100), [(sx - tw, sy - H - th), (sx + tw, sy - H - th),
                                                   (sx, sy - H - th - max(4, w // 4))])


def cx_screen(R):
    return sum(p[0] for p in R) / len(R)


def cy_screen(R):
    return sum(p[1] for p in R) / len(R)


# ------------------------------------------------------------------ pojazdy
VEHICLE = {"bus": (1.2, 0.26, (236, 196, 40)), "trolley": (1.2, 0.26, (60, 150, 90)),
           "tram": (2.8, 0.25, (200, 40, 40)),
           "rail": (2.05, 0.3, (40, 120, 200))}   # długość, szerokość [kafelki], kolor; rail = wagon


def draw_vehicle(surf, iso, x, y, dx, dy, kind, color, label=None):
    """Pojazd jako prostopadłościan zorientowany wzdłuż (dx, dy) - układ kafelków."""
    L, Wd, base_col = VEHICLE.get(kind, VEHICLE["bus"])
    col = color if color and sum(color) > 180 else base_col   # zbyt ciemne kolory linii -> domyślny
    w = iso.w
    H = max(2, int(lvl_px(w) * 1.05))
    x, y = iso.view(x, y)          # dalej wszystko w układzie widoku (u, v)
    dx, dy = iso.view(dx, dy)
    nx, ny = -dy, dx
    # pas ruchu: prawa strona drogi (pociągi jadą po osi toru)
    if kind != "rail":
        x += nx * 0.18
        y += ny * 0.18
    hl, hw = L / 2, Wd / 2
    corners = [(x + dx * hl + nx * hw, y + dy * hl + ny * hw),
               (x - dx * hl + nx * hw, y - dy * hl + ny * hw),
               (x - dx * hl - nx * hw, y - dy * hl - ny * hw),
               (x + dx * hl - nx * hw, y + dy * hl - ny * hw)]
    # orientacja dodatnia (jak budynki), żeby wybrać ściany widoczne
    a = 0.0
    for i in range(4):
        (x0, y0), (x1, y1) = corners[i], corners[(i + 1) % 4]
        a += x0 * y1 - x1 * y0
    if a < 0:
        corners.reverse()
    P = iso.proj_pts(corners)
    if w <= 8:
        pygame.draw.polygon(surf, col, [(p[0], p[1] - H) for p in P])
        return
    walls = []
    for i in range(4):
        j = (i + 1) % 4
        (x0, y0), (x1, y1) = corners[i], corners[j]
        ex, ey = x1 - x0, y1 - y0
        nnx, nny = ey, -ex
        if nnx + nny <= 1e-9:
            continue
        t = (nnx - nny) / (abs(nnx) + abs(nny))
        walls.append((x0 + y0 + x1 + y1, i, j, 0.78 + 0.14 * t))
    walls.sort()
    glass = (54, 70, 90)
    for _, i, j, f in walls:
        p, q = P[i], P[j]
        pygame.draw.polygon(surf, shade(col, f), [p, q, (q[0], q[1] - H), (p[0], p[1] - H)])
        if w >= 32:
            pygame.draw.line(surf, glass, (p[0], p[1] - H * 0.62), (q[0], q[1] - H * 0.62),
                             max(1, H // 3))
    R = [(p[0], p[1] - H) for p in P]
    pygame.draw.polygon(surf, shade(col, 1.08), R)
    if w >= 32:
        pygame.draw.polygon(surf, shade(col, 0.7), R, 1)
    if label is not None:
        cx = sum(p[0] for p in R) / 4
        cy = sum(p[1] for p in R) / 4
        surf.blit(label, label.get_rect(midbottom=(cx, cy - 2)))


def draw_station(surf, iso, x, y):
    """Znak stacji kolejowej (biała tablica z ciemnoniebieskim polem)."""
    sx, sy = iso.pt(x, y)
    w = iso.w
    pole = max(8, int(w * 0.7))
    s = max(7, w // 4)
    pygame.draw.line(surf, (60, 60, 64), (sx, sy), (sx, sy - pole), max(1, w // 24))
    r = pygame.Rect(sx - s, sy - pole - s, 2 * s, s + 2)
    pygame.draw.rect(surf, (250, 250, 250), r.inflate(2, 2))
    pygame.draw.rect(surf, (20, 50, 120), r)
    # stylizowany pociąg: dwa kółka i belka
    pygame.draw.line(surf, (250, 250, 250), (r.x + 3, r.centery), (r.right - 4, r.centery), max(1, s // 5))
    return r.inflate(4, pole)


def draw_stop(surf, iso, x, y):
    """Słupek przystanku z tabliczką."""
    sx, sy = iso.pt(x, y)
    w = iso.w
    pole = max(6, int(w * 0.45))
    s = max(4, w // 6)
    pygame.draw.line(surf, (60, 60, 64), (sx, sy), (sx, sy - pole), max(1, w // 32))
    pygame.draw.rect(surf, (250, 250, 250), (sx - s // 2 - 1, sy - pole - 1, s + 2, s + 2))
    pygame.draw.rect(surf, (70, 110, 200), (sx - s // 2, sy - pole, s, s))
    return pygame.Rect(sx - s, sy - pole - s, 2 * s, pole + s)


# ------------------------------------------------------------------ drzewa
class TreeSprites:
    def __init__(self, w):
        self.sprites = []
        for k, (size, col) in enumerate(((0.13, (58, 112, 56)), (0.17, (70, 128, 62)),
                                         (0.21, (50, 100, 50)))):
            r = max(2, int(w * size))
            s = pygame.Surface((r * 2 + 2, r * 3 + 2), pygame.SRCALPHA)
            cx = r + 1
            base = r * 3 + 1
            pygame.draw.line(s, (92, 72, 52), (cx, base), (cx, base - r), max(1, r // 3))
            pygame.draw.circle(s, shade(col, 0.75), (cx, base - int(r * 1.7)), r)
            pygame.draw.circle(s, col, (cx - r // 4, base - int(r * 1.85)), max(1, int(r * 0.75)))
            pygame.draw.circle(s, shade(col, 1.25), (cx - r // 3, base - int(r * 2.0)), max(1, r // 3))
            self.sprites.append((s, cx, base))

    def get(self, i):
        return self.sprites[i % len(self.sprites)]
