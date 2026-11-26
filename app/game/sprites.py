"""Proceduralne sprite'y izometryczne (bez plików graficznych)."""
import pygame

from . import tiles as T

MAX_DRAW_LEVELS = 20


def lvl_px(w):
    """Wysokość jednej kondygnacji w pikselach przy szerokości kafelka w."""
    return max(1, round(w * 0.17))


def margin_px(w):
    return MAX_DRAW_LEVELS * lvl_px(w) + w


def shade(c, f):
    return (max(0, min(255, int(c[0] * f))), max(0, min(255, int(c[1] * f))),
            max(0, min(255, int(c[2] * f))))


def mix(a, b, t):
    return (int(a[0] + (b[0] - a[0]) * t), int(a[1] + (b[1] - a[1]) * t),
            int(a[2] + (b[2] - a[2]) * t))


GROUND_UNDER_BUILDING = (150, 150, 140)
ROOF = {
    T.BLD_R: (186, 88, 64),
    T.BLD_C: (170, 196, 222),
    T.BLD_I: (150, 146, 140),
    T.SCHOOL: (196, 120, 70),
    T.HEALTH: (230, 230, 236),
    T.POLICE: (60, 76, 140),
    T.FIRE: (170, 50, 44),
    T.CHURCH: (110, 120, 110),
    T.OUTBUILDING: (120, 112, 104),
    T.CIVIC: (120, 140, 120),
    T.POWER: (140, 140, 70),
}
WALL = {
    T.BLD_R: (226, 206, 176),
    T.BLD_C: (120, 160, 210),
    T.BLD_I: (196, 176, 120),
    T.SCHOOL: (232, 196, 110),
    T.HEALTH: (240, 240, 246),
    T.POLICE: (90, 110, 180),
    T.FIRE: (210, 80, 66),
    T.CHURCH: (214, 204, 188),
    T.OUTBUILDING: (168, 158, 146),
    T.CIVIC: (226, 208, 170),
    T.POWER: (176, 176, 90),
}
TREE = (40, 104, 48)
TREE_LIGHT = (70, 140, 64)


class SpriteSet:
    """Sprite'y dla jednej szerokości kafelka w (wysokość h = w/2)."""

    def __init__(self, w):
        self.w = w
        self.h = w // 2
        self.lp = lvl_px(w)
        self.cache = {}

    def get(self, tile, levels, variant):
        key = (tile, levels, variant)
        s = self.cache.get(key)
        if s is None:
            s = self.cache[key] = self._make(tile, levels, variant)
        return s

    def ground(self, tile, variant):
        """Sam romb podłoża kafelka (bez bryły)."""
        key = ("g", tile, variant)
        s = self.cache.get(key)
        if s is None:
            if tile in T.BUILDINGS or tile == T.STOP:
                s = self._surface(0)
                self._diamond(s, GROUND_UNDER_BUILDING, 0)
            elif tile in (T.FOREST, T.PARK):
                s = self._ground(T.COLORS[tile], variant)
            else:
                s, extra = self._make(tile, 0, variant)
                if extra:
                    s = s.subsurface((0, extra, self.w, self.h)).copy()
            self.cache[key] = s
        return s

    def upright(self, tile, levels, variant):
        """Bryła kafelka (budynek gracza, drzewo) lub None. Zwraca (surface, extra)."""
        key = ("u", tile, levels, variant)
        if key in self.cache:
            return self.cache[key]
        r = None
        w = self.w
        if tile in T.BUILDINGS:
            r = self._building(tile, levels, variant, ground=False)
        elif tile == T.FOREST and w >= 8:
            extra = int(w * 0.6)
            s = self._surface(extra)
            for fx, fy, sz in ((0.3, 0.5, 0.14), (0.65, 0.45, 0.16), (0.5, 0.75, 0.13))[: 2 + variant % 2]:
                self._tree(s, extra, fx, fy, sz, TREE if variant else TREE_LIGHT)
            r = (s, extra)
        elif tile == T.STOP and w >= 16:
            extra = int(w * 0.55)
            s = self._surface(extra)
            cx, base = w // 2, extra + self.h // 2
            pole = int(w * 0.45)
            pygame.draw.line(s, (70, 70, 74), (cx, base), (cx, base - pole), max(1, w // 32))
            sw = max(4, w // 6)
            pygame.draw.rect(s, (250, 250, 250), (cx - sw // 2 - 1, base - pole - 1, sw + 2, sw + 2))
            pygame.draw.rect(s, T.COLORS[T.STOP], (cx - sw // 2, base - pole, sw, sw))
            # wiata
            pygame.draw.rect(s, (150, 190, 220), (cx + 2, base - int(w * 0.25), max(3, w // 5), int(w * 0.2)), 1)
            r = (s, extra)
        elif tile == T.PARK and w >= 16 and variant == 0:
            extra = int(w * 0.6)
            s = self._surface(extra)
            self._tree(s, extra, 0.5, 0.6, 0.15, TREE_LIGHT)
            r = (s, extra)
        self.cache[key] = r
        return r

    # ------------------------------------------------------------ helpers
    def _surface(self, extra):
        surf = pygame.Surface((self.w, self.h + extra), pygame.SRCALPHA)
        return surf

    def _diamond(self, surf, color, top, inset=0.0, outline=None):
        w, h = self.w, self.h
        cx, cy = w / 2, top + h / 2
        hw, hh = w / 2 * (1 - inset), h / 2 * (1 - inset)
        pts = [(cx, cy - hh), (cx + hw, cy), (cx, cy + hh), (cx - hw, cy)]
        pygame.draw.polygon(surf, color, pts)
        if outline:
            pygame.draw.polygon(surf, outline, pts, 1)
        return pts

    def _ground(self, color, variant, extra=0):
        surf = self._surface(extra)
        f = (0.96, 1.0, 1.04)[variant % 3]
        self._diamond(surf, shade(color, f), extra)
        return surf

    def _box(self, surf, top, wall, roof, height, inset, windows=True, pitched=False):
        """Rysuje prostopadłościan stojący na kafelku. top = y górnego wierzchołka kafelka."""
        w, h = self.w, self.h
        cx, cy = w / 2, top + h / 2
        hw, hh = w / 2 * (1 - inset), h / 2 * (1 - inset)
        L = (cx - hw, cy)
        B = (cx, cy + hh)
        R = (cx + hw, cy)
        Tt = (cx, cy - hh)
        up = lambda p: (p[0], p[1] - height)  # noqa: E731
        left = [L, B, up(B), up(L)]
        right = [B, R, up(R), up(B)]
        pygame.draw.polygon(surf, shade(wall, 0.72), left)
        pygame.draw.polygon(surf, shade(wall, 0.9), right)
        if windows and w >= 32 and height >= self.lp:
            self._windows(surf, L, B, R, height, wall)
        if pitched:
            ridge = max(2, int(h * 0.45))
            mid = ((L[0] + B[0]) / 2, (L[1] + B[1]) / 2 - height)
            mid2 = ((Tt[0] + R[0]) / 2, (Tt[1] + R[1]) / 2 - height)
            r1 = (mid[0], mid[1] - ridge)
            r2 = (mid2[0], mid2[1] - ridge)
            pygame.draw.polygon(surf, shade(roof, 0.8), [up(L), up(B), mid, r1])
            pygame.draw.polygon(surf, shade(roof, 0.8), [up(Tt), up(L), r1, r2])
            pygame.draw.polygon(surf, roof, [up(B), up(R), r2, r1])
            pygame.draw.polygon(surf, shade(roof, 1.08), [up(R), up(Tt), r2])
        else:
            pygame.draw.polygon(surf, roof, [up(L), up(B), up(R), up(Tt)])
            if w >= 32:
                pygame.draw.polygon(surf, shade(roof, 0.8), [up(L), up(B), up(R), up(Tt)], 1)

    def _windows(self, surf, L, B, R, height, wall):
        lp = self.lp
        n = max(1, int(height // lp))
        glass = (70, 90, 120) if sum(wall) > 300 else (210, 220, 150)
        for face, (p0, p1) in enumerate(((L, B), (B, R))):
            for lvl in range(n):
                yb = lvl * lp + lp * 0.3
                for k in (0.25, 0.5, 0.75):
                    x = p0[0] + (p1[0] - p0[0]) * k
                    y = p0[1] + (p1[1] - p0[1]) * k - yb - lp * 0.5
                    pygame.draw.rect(surf, shade(glass, 0.85 if face == 0 else 1.0),
                                     (int(x) - 1, int(y), max(2, self.w // 32 * 2), max(2, lp // 2)))

    def _tree(self, surf, top, fx, fy, size, color):
        w, h = self.w, self.h
        x = w * fx
        y = top + h * fy
        r = max(2, int(w * size))
        pygame.draw.line(surf, (90, 70, 50), (x, y), (x, y - r), max(1, r // 3))
        pygame.draw.circle(surf, shade(color, 0.85), (int(x), int(y - r * 1.4)), r)
        pygame.draw.circle(surf, color, (int(x - r * 0.25), int(y - r * 1.6)), max(1, int(r * 0.7)))

    # ------------------------------------------------------------ main
    def _make(self, t, levels, variant):
        w, h = self.w, self.h
        col = T.COLORS[t]
        if t in T.BUILDINGS:
            return self._building(t, levels, variant)
        if t == T.FOREST:
            extra = int(w * 0.6)
            s = self._ground(col, variant, extra)
            if w >= 8:
                for fx, fy, sz in ((0.3, 0.5, 0.14), (0.65, 0.45, 0.16), (0.5, 0.75, 0.13))[: 2 + variant % 2]:
                    self._tree(s, extra, fx, fy, sz, TREE if variant else TREE_LIGHT)
            return s, extra
        if t == T.PARK:
            extra = int(w * 0.6)
            s = self._ground(col, variant, extra)
            if w >= 16 and variant == 0:
                self._tree(s, extra, 0.5, 0.6, 0.15, TREE_LIGHT)
            return s, extra
        if t == T.CEMETERY:
            s = self._ground(col, variant)
            if w >= 32:
                for fx, fy in ((0.35, 0.45), (0.55, 0.55), (0.45, 0.7)):
                    pygame.draw.rect(s, (200, 200, 200), (int(w * fx), int(h * fy) - 3, 2, 4))
            return s, 0
        if t == T.WATER:
            s = self._ground(col, variant)
            if w >= 16:
                y = h // 2 + (variant - 1) * h // 5
                pygame.draw.line(s, shade(col, 1.25), (w * 0.35, y), (w * 0.55, y), 1)
            return s, 0
        if t in (T.ZONE_R, T.ZONE_C, T.ZONE_I):
            s = self._surface(0)
            self._diamond(s, mix(T.COLORS[T.EMPTY], col, 0.55), 0)
            self._diamond(s, shade(col, 0.75), 0, inset=0.12, outline=shade(col, 0.6))
            self._diamond(s, mix(T.COLORS[T.EMPTY], col, 0.7), 0, inset=0.2)
            return s, 0
        if t == T.FARMLAND:
            s = self._ground(col, variant)
            if w >= 16:
                for k in (0.25, 0.5, 0.75):
                    sx, sy = k * w / 2, h / 2 - k * h / 2   # punkt na krawędzi L->T
                    pygame.draw.line(s, shade(col, 0.82), (sx, sy), (sx + w / 2, sy + h / 2), 1)
            return s, 0
        if t == T.SPORT:
            s = self._ground(col, variant)
            if w >= 16:
                pygame.draw.line(s, (235, 235, 235), (w * 0.25, h * 0.5), (w * 0.75, h * 0.5), 1)
            return s, 0
        if t == T.PARKING:
            s = self._ground(col, variant)
            if w >= 32:
                pygame.draw.line(s, (230, 230, 230), (w * 0.4, h * 0.35), (w * 0.6, h * 0.65), 1)
            return s, 0
        if t == T.RAIL:
            s = self._ground((150, 140, 130), variant)
            if w >= 16:
                pygame.draw.line(s, (80, 60, 50), (w * 0.2, h * 0.4), (w * 0.7, h * 0.9), 2)
                pygame.draw.line(s, (80, 60, 50), (w * 0.3, h * 0.1), (w * 0.8, h * 0.6), 2)
            return s, 0
        if t == T.ROAD_MAJOR:
            s = self._ground(col, 1)
            if w >= 32:
                pygame.draw.circle(s, (200, 190, 120), (w // 2, h // 2), 1)
            return s, 0
        return self._ground(col, variant), 0

    def _building(self, t, levels, variant, ground=True):
        w, h, lp = self.w, self.h, self.lp
        lv = max(1, min(levels, MAX_DRAW_LEVELS))
        height = lv * lp
        wall = WALL[t]
        roof = ROOF[t]
        pitched = False
        inset = 0.0
        if t == T.BLD_R and lv <= 2:
            inset, pitched = 0.18, True
            wall = (mix(wall, (255, 255, 255), 0.3), wall, shade(wall, 0.92))[variant % 3]
        elif t == T.OUTBUILDING:
            inset = 0.15
        elif t == T.BLD_C:
            roof = (roof, shade(roof, 0.9), (196, 196, 190))[variant % 3]
        elif t == T.BLD_I:
            roof = (roof, shade(roof, 1.1), (130, 130, 136))[variant % 3]
        extra = height + (int(h * 0.5) if pitched else 2)
        if t == T.CHURCH:
            extra += lp * 4
        if t == T.POWER:
            extra += lp * 6
        s = self._surface(extra)
        if ground:
            self._diamond(s, GROUND_UNDER_BUILDING if inset == 0
                          else mix(T.COLORS[T.EMPTY], (120, 160, 90), 0.4), extra)
        self._box(s, extra, wall, roof, height, inset, pitched=pitched)
        if t == T.CHURCH and variant == 0:
            # wieża
            sub = self._surface(0)
            cx = w // 2
            top = extra + h // 2 - height
            pygame.draw.rect(s, shade(wall, 0.85), (cx - max(1, w // 12), top - lp * 4, max(2, w // 6), lp * 4))
            pygame.draw.polygon(s, (90, 110, 100), [(cx - max(1, w // 12), top - lp * 4),
                                                    (cx + max(1, w // 12), top - lp * 4),
                                                    (cx, top - lp * 4 - max(3, w // 5))])
            del sub
        if t == T.POWER and variant == 0:
            cx = w // 2
            top = extra + h // 2 - height
            pygame.draw.rect(s, (120, 110, 100), (cx - max(1, w // 16), top - lp * 6, max(2, w // 8), lp * 6))
        if t in (T.SCHOOL, T.HEALTH, T.POLICE, T.FIRE) and w >= 32 and variant == 1:
            cx = w // 2
            top = extra + h // 2 - height
            sign = {T.SCHOOL: (40, 40, 160), T.HEALTH: (220, 40, 40),
                    T.POLICE: (240, 240, 240), T.FIRE: (250, 220, 60)}[t]
            pygame.draw.circle(s, sign, (cx, int(top - 2)), max(2, w // 10))
        return s, extra
