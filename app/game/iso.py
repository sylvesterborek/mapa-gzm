"""Kamera i przeliczenia współrzędnych izometrycznych (z obrotem widoku o 90°).

Kafelek (x, y) najpierw przechodzi przez obrót widoku rot (0..3) do współrzędnych
widoku (u, v), a dopiero one są rzutowane:
    sx = offx + (u - v) * w/2
    sy = offy + (u + v) * h/2       (h = w/2)
"""
import math

ZOOMS = [4, 8, 16, 32, 64]
VIEW_NAMES = ["od południa", "od zachodu", "od północy", "od wschodu"]


def view(x, y, rot):
    """(x, y) kafelków -> (u, v) widoku."""
    if rot == 0:
        return x, y
    if rot == 1:
        return y, -x
    if rot == 2:
        return -x, -y
    return -y, x


view_vec = view   # obrót jest liniowy - dla wektorów kierunku to samo


def unview(u, v, rot):
    """Odwrotność view()."""
    if rot == 0:
        return u, v
    if rot == 1:
        return -v, u
    if rot == 2:
        return -u, -v
    return v, -u


def rect_origin(x, y, sx, sy, rot):
    """Najmniejsze (u, v) prostokąta kafelków [x, x+sx] x [y, y+sy] po obrocie."""
    if rot == 0:
        return x, y
    if rot == 1:
        return y, -x - sx
    if rot == 2:
        return -x - sx, -y - sy
    return -y - sy, x


class Camera:
    def __init__(self, cx, cy, screen_w, screen_h, zi=3, rot=0):
        self.cx = float(cx)
        self.cy = float(cy)
        self.sw = screen_w
        self.sh = screen_h
        self.zi = zi
        self.rot = rot

    @property
    def w(self):
        return ZOOMS[self.zi]

    @property
    def h(self):
        return ZOOMS[self.zi] // 2

    def offset(self):
        w, h = self.w, self.h
        u, v = view(self.cx, self.cy, self.rot)
        return (round(self.sw / 2 - (u - v) * w / 2),
                round(self.sh / 2 - (u + v) * h / 2))

    def iso(self):
        from .vector_draw import Iso
        return Iso(self.w, *self.offset(), self.rot)

    def view_to_screen(self, u, v):
        ox, oy = self.offset()
        return ox + (u - v) * (self.w // 2), oy + (u + v) * (self.h // 2)

    def to_screen(self, x, y):
        return self.view_to_screen(*view(x, y, self.rot))

    def chunk_origin(self, ccx, ccy, C):
        return rect_origin(ccx * C, ccy * C, C, C, self.rot)

    def to_tile_f(self, px, py):
        ox, oy = self.offset()
        a = (px - ox) / (self.w / 2)
        b = (py - oy) / (self.h / 2)
        return unview((a + b) / 2, (b - a) / 2, self.rot)

    def to_tile(self, px, py):
        fx, fy = self.to_tile_f(px, py)
        return math.floor(fx), math.floor(fy)

    def pan_pixels(self, dx, dy):
        """Przesuwa widok o (dx, dy) pikseli ekranu."""
        a = dx / (self.w / 2)
        b = dy / (self.h / 2)
        ddx, ddy = unview((a + b) / 2, (b - a) / 2, self.rot)
        self.cx -= ddx
        self.cy -= ddy

    def rotate(self, delta):
        """Obrót widoku o 90° wokół środka ekranu."""
        self.rot = (self.rot + delta) % 4

    def zoom(self, delta, anchor=None):
        nz = max(0, min(len(ZOOMS) - 1, self.zi + delta))
        if nz == self.zi:
            return
        if anchor:
            before = self.to_tile_f(*anchor)
            self.zi = nz
            after = self.to_tile_f(*anchor)
            self.cx += before[0] - after[0]
            self.cy += before[1] - after[1]
        else:
            self.zi = nz

    def clamp(self, W, H):
        self.cx = max(0.0, min(float(W), self.cx))
        self.cy = max(0.0, min(float(H), self.cy))

    def tile_polygon(self, x0, y0, x1, y1):
        """Romb/równoległobok obejmujący prostokąt kafelków [x0..x1] x [y0..y1]."""
        if x1 < x0:
            x0, x1 = x1, x0
        if y1 < y0:
            y0, y1 = y1, y0
        return [self.to_screen(x0, y0), self.to_screen(x1 + 1, y0),
                self.to_screen(x1 + 1, y1 + 1), self.to_screen(x0, y1 + 1)]
