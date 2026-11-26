"""Renderowanie mapy: wektory OSM + kafelki gracza, w chunkach z pamięcią podręczną.

Każdy chunk (C x C kafelków) ma dwie powierzchnie:
  * podłoże - tereny, drogi, rzeka, tory (wektorowo) i kafelki zmienione przez
    gracza; przycięte do rombu chunka, więc sąsiednie chunki się nie nadpisują,
  * bryły - budynki OSM (wyciągnięte obrysy), budynki gracza i drzewa,
    posortowane po głębokości; obiekt należy do chunka, w którym leży jego środek.
W klatce rysowane są najpierw podłoża wszystkich widocznych chunków, potem bryły.
"""
import time
from collections import OrderedDict

import pygame

from . import tiles as T
from .sprites import SpriteSet, margin_px
from .world import MODIFIED
from . import vector_draw as V
from .iso import rect_origin

CHUNK_TILES = {4: 64, 8: 64, 16: 32, 32: 16, 64: 8}
PIXEL_BUDGET = 28_000_000
FRAME_BUDGET_S = 0.018
BG = T.COLORS[T.OUT]
PAD_TILES = 4   # zapas przy szukaniu widocznych chunków (bryły wystają poza chunk)


def palette():
    pal = [BG] * 256
    for k, c in T.COLORS.items():
        pal[k] = c
    return pal


class Renderer:
    def __init__(self, world):
        self.world = world
        self.sprites = {}
        self.trees = {}
        self.cache = OrderedDict()   # (w, ccx, ccy) -> (ground, upright|None, ux, uy)
        self.pixels = 0
        self.dirty = set()
        self.masks = {}
        self.erasers = {}
        world.listeners.append(self.invalidate_tile)
        self.rendered_last_frame = 0

    # ------------------------------------------------------------ cache
    def invalidate_tile(self, x, y):
        for w, C in CHUNK_TILES.items():
            for rot in range(4):
                key = (w, rot, x // C, y // C)
                if key in self.cache:
                    self.dirty.add(key)

    def clear(self):
        self.cache.clear()
        self.pixels = 0
        self.dirty.clear()

    @staticmethod
    def _px(entry):
        g, u = entry[0], entry[1]
        n = g.get_width() * g.get_height()
        if u is not None:
            n += u.get_width() * u.get_height()
        return n

    def _store(self, key, entry):
        old = self.cache.pop(key, None)
        if old is not None:
            self.pixels -= self._px(old)
        self.cache[key] = entry
        self.pixels += self._px(entry)
        while self.pixels > PIXEL_BUDGET and len(self.cache) > 1:
            k, e = self.cache.popitem(last=False)
            self.pixels -= self._px(e)
            self.dirty.discard(k)

    # ------------------------------------------------------------ pomocnicze
    def _sprites(self, w):
        s = self.sprites.get(w)
        if s is None:
            s = self.sprites[w] = SpriteSet(w)
        return s

    def _mask(self, w):
        """Maska rombu chunka: 255 wewnątrz, 0 na zewnątrz (BLEND_RGBA_MULT)."""
        m = self.masks.get(w)
        if m is None:
            C = CHUNK_TILES[w]
            cw, ch = C * w, C * w // 2
            m = pygame.Surface((cw, ch), pygame.SRCALPHA)
            m.fill((0, 0, 0, 0))
            pygame.draw.polygon(m, (255, 255, 255, 255),
                                [(cw / 2, 0), (cw, ch / 2), (cw / 2, ch), (0, ch / 2)])
            self.masks[w] = m
        return m

    def _eraser(self, w):
        """Sprite czyszczący romb kafelka (poza miastem) przez BLEND_RGBA_MULT."""
        e = self.erasers.get(w)
        if e is None:
            # o 1 px większy niż romb kafelka (blit z przesunięciem -1, -1): bez szczelin między sąsiadami
            h = w // 2
            e = pygame.Surface((w + 2, h + 2), pygame.SRCALPHA)
            e.fill((255, 255, 255, 255))
            pygame.draw.polygon(e, (0, 0, 0, 0), [(w / 2 + 1, 0), (w + 2, h / 2 + 1),
                                                  (w / 2 + 1, h + 2), (0, h / 2 + 1)])
            self.erasers[w] = e
        return e

    def _trees(self, w):
        t = self.trees.get(w)
        if t is None:
            t = self.trees[w] = V.TreeSprites(w)
        return t

    # ------------------------------------------------------------ render chunka
    def render_chunk(self, w, rot, ccx, ccy):
        world = self.world
        vec = world.vec
        C = CHUNK_TILES[w]
        h = w // 2
        hw, hh = w // 2, h // 2
        W, H = world.w, world.h
        ter, hgt, flags = world.terrain, world.height, world.flags
        x0, y0 = ccx * C, ccy * C
        x1, y1 = min(W, x0 + C), min(H, y0 + C)
        ss = self._sprites(w)
        cxo = C * w // 2
        u0, v0 = rect_origin(x0, y0, C, C, rot)     # górny róg rombu chunka w układzie widoku
        iso = V.Iso(w, cxo - (u0 - v0) * hw, -(u0 + v0) * hh, rot)

        # ---- podłoże
        ground = pygame.Surface((C * w, C * h), pygame.SRCALPHA)
        ground.fill((0, 0, 0, 0))
        if all(ter[y * W + x0:y * W + x1].count(T.OUT) == x1 - x0 for y in range(y0, y1)):
            return ground, None, 0, 0       # cały chunk poza wybranymi gminami
        pygame.draw.polygon(ground, V.BASE_GROUND,
                            [(cxo, 0), (C * w, C * h / 2), (cxo, C * h), (0, C * h / 2)])
        sec = vec.sector(x0, y0) if vec is not None else None   # chunk leży w jednym sektorze
        if sec is not None:
            for i in vec.query(sec.area_bucket, x0, y0, x0 + C, y0 + C):
                tile, ext, holes = sec.areas[i]
                V.draw_area(ground, iso, tile, ext, holes, V.BASE_GROUND)
            lines = [sec.lines[i] for i in vec.query(sec.line_bucket, x0, y0, x0 + C, y0 + C)]
            V.draw_lines(ground, iso, lines)
        blits = []
        erase = []
        ers = self._eraser(w)
        for y in range(y0, y0 + C):
            row = y * W
            for x in range(x0, x0 + C):
                outside = x >= W or y >= H      # część chunka poza prostokątem mapy
                i = row + x
                t = T.OUT if outside else ter[i]
                tu, tv = rect_origin(x, y, 1, 1, rot)
                lx, ly = tu - u0, tv - v0
                pos = ((lx - ly) * hw + cxo - hw, (lx + ly) * hh)
                if t == T.OUT:
                    erase.append((ers, (pos[0] - 1, pos[1] - 1), None, pygame.BLEND_RGBA_MULT))
                elif flags[i] & MODIFIED or vec is None:
                    blits.append((ss.ground(t, (x * 7 + y * 13) % 3), pos))
        # kafelki gracza w kolejności głębokości (romby nachodzą na siebie o 1 px)
        blits.sort(key=lambda b: b[1][1])
        ground.blits(blits, doreturn=False)
        if erase:
            ground.blits(erase, doreturn=False)
        ground.blit(self._mask(w), (0, 0), special_flags=pygame.BLEND_RGBA_MULT)

        # ---- bryły
        items = []   # (głębokość, rodzaj, dane, (x0, y0, x1, y1) w układzie podłoża)
        if sec is not None:
            for bid in vec.query(sec.bld_bucket, x0, y0, x0 + C, y0 + C):
                if bid in world.removed:
                    continue
                b = sec.buildings[bid]
                if not (x0 <= b[6] < x0 + C and y0 <= b[7] < y0 + C):
                    continue
                bu, bv = iso.view(b[6], b[7])
                items.append((bu + bv, 0, b, V.building_extent(b, iso)))
            if w >= 16:
                tsp = self._trees(w)
                for ti in vec.query(sec.tree_bucket, x0, y0, x0 + C, y0 + C):
                    tx, ty = sec.trees[ti]
                    if not (x0 <= tx < x0 + C and y0 <= ty < y0 + C):
                        continue
                    k = int(ty) * W + int(tx)
                    if flags[k] & MODIFIED or ter[k] in T.BUILDINGS or ter[k] in T.ROADS:
                        continue
                    spr, ax, ay = tsp.get(ti)
                    sx, sy = iso.pt(tx, ty)
                    tu, tv = iso.view(tx, ty)
                    items.append((tu + tv, 1, (spr, sx - ax, sy - ay),
                                  (sx - ax, sy - ay, sx - ax + spr.get_width(), sy - ay + spr.get_height())))
        for y in range(y0, y1):
            row = y * W
            for x in range(x0, x1):
                i = row + x
                if not (flags[i] & MODIFIED or vec is None):
                    continue
                t = ter[i]
                if t == T.OUT:
                    continue
                lv = hgt[i] & T.LEVEL_MASK if t in T.BUILDINGS else 0
                up = ss.upright(t, lv, (x * 7 + y * 13) % 3)
                if up is None:
                    continue
                spr, extra = up
                tu, tv = rect_origin(x, y, 1, 1, rot)
                lx, ly = tu - u0, tv - v0
                px, py = (lx - ly) * hw + cxo - hw, (lx + ly) * hh - extra
                items.append((tu + tv + 1, 1, (spr, px, py),
                              (px, py, px + spr.get_width(), py + spr.get_height())))
        upright = None
        ux = uy = 0
        if items:
            bx0 = int(min(it[3][0] for it in items)) - 2
            by0 = int(min(it[3][1] for it in items)) - 2
            bx1 = int(max(it[3][2] for it in items)) + 2
            by1 = int(max(it[3][3] for it in items)) + 2
            upright = pygame.Surface((bx1 - bx0, by1 - by0), pygame.SRCALPHA)
            upright.fill((0, 0, 0, 0))
            iso2 = V.Iso(w, iso.ox - bx0, iso.oy - by0, rot)
            items.sort(key=lambda it: it[0])
            for _, kind, data, _ in items:
                if kind == 0:
                    V.draw_building(upright, iso2, data)
                else:
                    spr, px, py = data
                    upright.blit(spr, (px - bx0, py - by0))
            ux, uy = bx0, by0
        return ground, upright, ux, uy

    # ------------------------------------------------------------ draw
    def visible_chunks(self, cam):
        w = cam.w
        C = CHUNK_TILES[w]
        m = margin_px(w)
        corners = [cam.to_tile_f(0, 0), cam.to_tile_f(cam.sw, 0),
                   cam.to_tile_f(0, cam.sh + m), cam.to_tile_f(cam.sw, cam.sh + m)]
        xs = [c[0] for c in corners]
        ys = [c[1] for c in corners]
        cx0 = max(0, int(min(xs) - PAD_TILES) // C)
        cx1 = min((self.world.w - 1) // C, int(max(xs) + PAD_TILES) // C)
        cy0 = max(0, int(min(ys) - PAD_TILES) // C)
        cy1 = min((self.world.h - 1) // C, int(max(ys) + PAD_TILES) // C)
        cw_px = C * w
        ch_px = C * (w // 2)
        padx = PAD_TILES * w
        out = []
        for ccy in range(cy0, cy1 + 1):
            for ccx in range(cx0, cx1 + 1):
                u0, v0 = cam.chunk_origin(ccx, ccy, C)
                sx, sy = cam.view_to_screen(u0, v0)
                rx, ry = sx - cw_px // 2, sy
                if (rx + cw_px + padx < 0 or ry + ch_px < 0 or rx - padx > cam.sw
                        or ry - m > cam.sh):
                    continue
                out.append((u0 + v0, ccx, ccy, rx, ry))
        out.sort()
        return out

    def draw(self, screen, cam, between=None):
        """Rysuje widoczne chunki; `between(screen)` wołane po podłożach, przed bryłami."""
        w = cam.w
        rot = cam.rot
        vis = self.visible_chunks(cam)
        deadline = time.perf_counter() + FRAME_BUDGET_S
        rendered = 0
        for _, ccx, ccy, _, _ in vis:
            key = (w, rot, ccx, ccy)
            if key not in self.cache and (rendered == 0 or time.perf_counter() < deadline):
                self._store(key, self.render_chunk(w, rot, ccx, ccy))
                self.dirty.discard(key)
                rendered += 1
        for _, ccx, ccy, _, _ in vis:
            key = (w, rot, ccx, ccy)
            if key in self.dirty and time.perf_counter() < deadline:
                self._store(key, self.render_chunk(w, rot, ccx, ccy))
                self.dirty.discard(key)
                rendered += 1
        grounds = []
        ups = []
        for _, ccx, ccy, rx, ry in vis:
            e = self.cache.get((w, rot, ccx, ccy))
            if e is None:
                continue
            self.cache.move_to_end((w, rot, ccx, ccy))
            grounds.append((e[0], (rx, ry)))
            if e[1] is not None:
                ups.append((e[1], (rx + e[2], ry + e[3])))
        screen.blits(grounds, doreturn=False)
        if between is not None:
            between(screen)
        screen.blits(ups, doreturn=False)
        self.rendered_last_frame = rendered
        return sum(1 for _, a, b, _, _ in vis if (w, rot, a, b) not in self.cache)




class Minimap:
    """Widok całej mapy jako romb izometryczny (zgodny z orientacją gry)."""

    def __init__(self, world, width=240):
        self.world = world
        self.width = width
        self.height = width // 2
        W, H = world.w, world.h
        # romb mapy W x H nie jest kwadratem: skala kafelka
        self.tw = width / ((W + H) / 2)   # "szerokość kafelka" na minimapie
        self.surface = None
        self.dirty = True
        self.overlay = None
        self.rot = 0
        world.listeners.append(self._mark)

    def _mark(self, x, y):
        self.dirty = True

    def _norm(self, x, y):
        """Kafelki -> współrzędne obróconej mapy (dodatnie), wymiary (Wr, Hr)."""
        W, H = self.world.w, self.world.h
        r = self.rot
        if r == 0:
            return x, y
        if r == 1:
            return y, W - x
        if r == 2:
            return W - x, H - y
        return H - y, x

    def _unnorm(self, u, v):
        W, H = self.world.w, self.world.h
        r = self.rot
        if r == 0:
            return u, v
        if r == 1:
            return W - v, u
        if r == 2:
            return W - u, H - v
        return v, H - u

    def set_rotation(self, rot):
        if rot != self.rot:
            self.rot = rot
            self.dirty = True

    def rebuild(self, overlay_surface=None):
        W, H = self.world.w, self.world.h
        src = pygame.image.frombytes(bytes(self.world.terrain), (W, H), "P")
        src.set_palette(palette())
        # duże mapy: zmniejsz przed obrotem (szybciej)
        k = min(1.0, 700 / max(W, H))
        sw, sh = max(1, int(W * k)), max(1, int(H * k))
        if k < 1.0:
            src = pygame.transform.scale(src, (sw, sh))
        src.set_colorkey(T.OUT)
        s = src.convert_alpha()
        if overlay_surface is not None:
            ov = pygame.transform.scale(overlay_surface, (sw, sh))
            s.blit(ov, (0, 0))
        if self.rot:
            s = pygame.transform.rotate(s, (90, 180, 270)[self.rot - 1])   # przeciwnie do zegara
        s = pygame.transform.rotate(s, -45)
        size_w = int((W + H) * self.tw / 2)
        size_h = size_w // 2
        self.surface = pygame.transform.smoothscale(s, (size_w, size_h))
        self.dirty = False

    def _hr(self):
        return self.world.h if self.rot % 2 == 0 else self.world.w

    def tile_to_px(self, x, y):
        u, v = self._norm(x, y)
        tw = self.tw
        return (self._hr() * tw / 2 + (u - v) * tw / 2, (u + v) * tw / 4)

    def px_to_tile(self, px, py):
        tw = self.tw
        a = (px - self._hr() * tw / 2) / (tw / 2)
        b = py / (tw / 4)
        return self._unnorm((a + b) / 2, (b - a) / 2)
