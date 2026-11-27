"""Mapa GZM - wersja bez gry: oglądanie prawdziwego miasta i komunikacji według rozkładu.

Bez symulacji, narzędzi, budżetu i zapisu. Te same dane i rysowanie co w grze
(World, Renderer, Transit, overlays), własny prosty interfejs.
"""
import asyncio
import json
import os
import time

import pygame

from . import tiles as T
from .hud import PANEL, PANEL_LIGHT, TEXT, MUTED, TOP_H, draw_minimap
from .iso import Camera
from .overlays import (draw_loading, draw_pois, draw_transit, draw_stations, rotate_view,
                       stop_text, draw_label)
from .renderer import Renderer, Minimap, BG
from .transit import Transit, CLOCK_SPEED
from .world import World

PAN_SPEED = 900
TEMPO_NAMES = ["pauza", "czas rzeczywisty", "bardzo wolno", "wolno", "normalnie", "szybko", "bardzo szybko"]
DEFAULT_TEMPO = 3


def _num(v, dec=0):
    return f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")


class TimeControl:
    """Tempo zegara rozkładu jazdy (bez ekonomii) + komunikaty na ekranie."""

    def __init__(self):
        self.speed = DEFAULT_TEMPO
        self.last_speed = DEFAULT_TEMPO
        self.messages = []          # [tekst, czas_do_końca]

    def message(self, text, secs=2.0):
        self.messages = [m for m in self.messages if m[0] != text][-2:] + [[text, secs]]

    def update(self, dt):
        for m in self.messages:
            m[1] -= dt
        self.messages = [m for m in self.messages if m[1] > 0]

    def set_speed(self, n):
        self.speed = max(0, min(len(CLOCK_SPEED) - 1, n))
        if self.speed:
            self.last_speed = self.speed
        self.message(self.speed_text())

    def step(self, d):
        self.set_speed(max(1, min(len(CLOCK_SPEED) - 1, self.speed + d)))

    def toggle_pause(self):
        self.set_speed(0 if self.speed else self.last_speed)

    def speed_text(self):
        if self.speed == 0:
            return "Rozkład: pauza"
        return f"Rozkład: {TEMPO_NAMES[self.speed]} (zegar x{CLOCK_SPEED[self.speed]})"


class ViewerHud:
    def __init__(self, screen_size, title, stats):
        self.sw, self.sh = screen_size
        self.font = pygame.font.Font(None, 20)
        self.font_small = pygame.font.Font(None, 16)
        self.font_big = pygame.font.Font(None, 30)
        self.title = title
        self.stats = (stats or {}).get("cities", {})
        self.buttons = {}
        self.minimap_rect = pygame.Rect(0, 0, 0, 0)
        self.show_help = False
        self._cache = {}

    def text(self, s, color=TEXT, font=None):
        font = font or self.font
        key = (s, color, id(font))
        t = self._cache.get(key)
        if t is None:
            if len(self._cache) > 600:
                self._cache.clear()
            t = self._cache[key] = font.render(s, True, color)
        return t

    def hit(self, pos):
        return pos[1] < TOP_H or any(r.collidepoint(pos) for r in self.buttons.values()) or \
            self.minimap_rect.inflate(16, 16).collidepoint(pos)

    def click(self, pos, tc):
        for name, r in self.buttons.items():
            if r.collidepoint(pos):
                if name == "pause":
                    tc.toggle_pause()
                elif name in ("speed-", "speed+"):
                    tc.step(-1 if name == "speed-" else 1)
                elif name == "help":
                    self.show_help = not self.show_help
                return name
        return None

    # ------------------------------------------------------------ rysowanie
    def draw(self, screen, world, hover, minimap, cam, fps, transit, tc):
        self.buttons = {}
        self._top_bar(screen, transit, tc)
        self._info(screen, world, hover)
        draw_minimap(self, screen, minimap, cam, "Kliknij, aby przenieść widok")
        self._messages(screen, tc)
        src = "Dane mapy © OpenStreetMap contributors (ODbL)"
        if transit is not None:
            src += "  ·  Rozkład: ZTM GZM (CC BY)"
            if any(r["type"] == "rail" for r in transit.routes):
                src += "  ·  Pociągi: PKP PLK S.A., mkuran.pl"
        src += "  ·  GUS BDL"
        attr = self.text(src, MUTED, self.font_small)
        ar = attr.get_rect(bottomleft=(8, self.sh - 4)).inflate(8, 4)
        pygame.draw.rect(screen, PANEL, ar, border_radius=3)
        screen.blit(attr, attr.get_rect(center=ar.center))
        f = self.text(f"{fps:.0f} FPS", MUTED, self.font_small)
        screen.blit(f, (self.sw - f.get_width() - 6, TOP_H + 4))
        if self.show_help:
            self._help(screen)

    def _top_bar(self, screen, transit, tc):
        pygame.draw.rect(screen, PANEL, (0, 0, self.sw, TOP_H))
        x = 12
        t = self.text(self.title, (255, 214, 120), self.font_big)
        screen.blit(t, (x, (TOP_H - t.get_height()) // 2))
        x += t.get_width() + 22
        if transit is not None:
            t = self.text(transit.clock_text(), (255, 230, 160))
            screen.blit(t, (x, (TOP_H - t.get_height()) // 2))
            x += t.get_width() + 14
            mouse = pygame.mouse.get_pos()
            n = tc.speed
            label = f"x{CLOCK_SPEED[n if n else tc.last_speed]}"
            hot = None
            for key, txt, wdt in (("pause", "II", 28), ("speed-", "<", 22), ("label", label, 46),
                                  ("speed+", ">", 22)):
                r = pygame.Rect(x, 6, wdt, TOP_H - 12)
                if key == "pause":
                    col = (180, 90, 80) if n == 0 else PANEL_LIGHT
                elif key == "label":
                    col = PANEL if n == 0 else (90, 120, 180)
                else:
                    col = PANEL_LIGHT
                pygame.draw.rect(screen, col, r, border_radius=4)
                t = self.text(txt, MUTED if key == "label" and n == 0 else TEXT)
                screen.blit(t, t.get_rect(center=r.center))
                if key != "label":
                    self.buttons[key] = r
                if r.collidepoint(mouse):
                    hot = r
                x += wdt + 3
            x += 14
            t = self.text(f"Pojazdy w ruchu: {transit.n_vehicles}", MUTED)
            screen.blit(t, (x, (TOP_H - t.get_height()) // 2))
            if hot is not None:
                tip = self.text(tc.speed_text() + "  ·  Spacja: pauza, +/-: tempo", TEXT, self.font_small)
                box = tip.get_rect(midtop=(hot.centerx, TOP_H + 4)).inflate(12, 8)
                box.clamp_ip(pygame.Rect(0, 0, self.sw, self.sh))
                pygame.draw.rect(screen, PANEL, box, border_radius=4)
                screen.blit(tip, tip.get_rect(center=box.center))
        r = pygame.Rect(self.sw - 80, 6, 70, TOP_H - 12)
        pygame.draw.rect(screen, PANEL_LIGHT, r, border_radius=4)
        t = self.text("Pomoc (H)", TEXT, self.font_small)
        screen.blit(t, t.get_rect(center=r.center))
        self.buttons["help"] = r

    def _info(self, screen, world, hover):
        if hover is None or not world.inside(*hover):
            return
        x, y = hover
        t = world.get(x, y)
        if t == T.OUT:
            return
        lines = []
        name = world.name(x, y)
        if name:
            lines.append((name, (255, 230, 160), self.font))
        kind = T.NAMES_PL[t]
        lv = world.levels(x, y)
        if t in T.BUILDINGS and lv:
            kind += f"  ·  kondygnacje: {lv}"
        lines.append((kind, TEXT, self.font_small))
        gm = world.city_name(x, y)
        row = self.stats.get(world.city_key.get(world.city[y * world.w + x]))   # dane GUS gminy
        if gm:
            s = f"Gmina {gm}"
            if row and row.get("pop"):
                s += f"  ·  {_num(row['pop'][0])} mieszk. ({row['pop'][1]})"
            if row and row.get("area"):
                s += f"  ·  {_num(row['area'][0], 1)} km²"
            lines.append((s, MUTED, self.font_small))
        surfs = [self.text(s, c, f) for s, c, f in lines]
        w = max(s.get_width() for s in surfs) + 16
        h = sum(s.get_height() + 3 for s in surfs) + 10
        box = pygame.Rect(8, self.sh - h - 30, w, h)
        panel = pygame.Surface(box.size, pygame.SRCALPHA)
        panel.fill((24, 28, 36, 225))
        screen.blit(panel, box.topleft)
        yy = box.y + 6
        for s in surfs:
            screen.blit(s, (box.x + 8, yy))
            yy += s.get_height() + 3

    def _messages(self, screen, tc):
        y = TOP_H + 10
        for text, left in tc.messages:
            t = self.text(text, (255, 240, 200))
            box = t.get_rect(midtop=(self.sw // 2, y)).inflate(20, 10)
            panel = pygame.Surface(box.size, pygame.SRCALPHA)
            panel.fill((30, 40, 60, min(230, int(left * 120))))
            screen.blit(panel, box.topleft)
            screen.blit(t, t.get_rect(center=box.center))
            y += box.h + 4

    def _help(self, screen):
        lines = [
            ("Mapa GZM - prawdziwe miasto z OpenStreetMap", (255, 214, 120)),
            ("", TEXT),
            ("Mysz: przeciągnij (dowolny przycisk) - przesuwanie, kółko - zoom", TEXT),
            ("WSAD / strzałki - przesuwanie, PageUp / PageDown - zoom", TEXT),
            (", / . (Ctrl+Q / Ctrl+E) - obrót widoku o 90°", TEXT),
            ("Spacja - pauza rozkładu, + / - - tempo (od czasu rzeczywistego do x120)", TEXT),
            ("F2 - wybór gmin, Esc - wyjście, H - pomoc", TEXT),
            ("", TEXT),
            ("Najedź na przystanek lub stację - najbliższe odjazdy; na pojazd - linia i kierunek.", MUTED),
            ("Kliknij pojazd - kamera jedzie za nim, a jego trasa świeci na mapie. Esc - koniec śledzenia.", MUTED),
            ("Autobusy, tramwaje (ZTM GZM) i pociągi (PKP PLK) jeżdżą według prawdziwych rozkładów.", MUTED),
            ("Dane gmin: GUS Bank Danych Lokalnych. Mapa: © OpenStreetMap contributors (ODbL).", MUTED),
            ("", TEXT),
            ("Kliknij, aby zamknąć", (255, 214, 120)),
        ]
        surfs = [self.text(s, c) for s, c in lines]
        w = max(s.get_width() for s in surfs) + 40
        h = sum(s.get_height() + 6 for s in surfs) + 30
        box = pygame.Rect(0, 0, w, h)
        box.center = (self.sw // 2, self.sh // 2)
        panel = pygame.Surface(box.size, pygame.SRCALPHA)
        panel.fill((20, 24, 32, 240))
        screen.blit(panel, box.topleft)
        pygame.draw.rect(screen, (200, 170, 90), box, 1, border_radius=6)
        y = box.y + 15
        for s in surfs:
            screen.blit(s, (box.x + 20, y))
            y += s.get_height() + 6


async def explore(screen, font, label_font, clock, ids, assets, stats=None):
    """Oglądanie wybranych gmin. Zwraca "menu" albo "quit"."""
    sw, sh = screen.get_size()
    n = len(ids)
    draw_loading(screen, font, f"Wczytywanie mapy ({n} {'gmina' if n == 1 else 'gmin'})...")
    await asyncio.sleep(0)
    world = World(assets, ids)
    transit = None
    tdir = os.path.join(assets, "transit")
    paths = [p for p in (os.path.join(tdir, "bus.bin"), os.path.join(tdir, "rail.bin")) if os.path.exists(p)]
    if paths:
        draw_loading(screen, font, "Wczytywanie rozkładów jazdy (ZTM, PKP PLK)...")
        await asyncio.sleep(0)
        transit = Transit(paths, world)
    renderer = Renderer(world)
    minimap = Minimap(world, 240)
    minimap.rebuild()
    hud = ViewerHud((sw, sh), world.meta.get("title", ""), stats)
    tc = TimeControl()
    pygame.display.set_caption(f"Mapa GZM - {hud.title}")
    sx, sy = world.meta.get("start", [world.w // 2, world.h // 2])
    cam = Camera(sx, sy, sw, sh, zi=3)
    for dy in (-128, 0, 128):        # sektory wokół startu - bez szarpnięcia na początku
        for dx in (-128, 0, 128):
            world.vec.sector(min(world.w - 1, max(0, sx + dx)), min(world.h - 1, max(0, sy + dy)))
    tc.message("Kliknij autobus, tramwaj albo pociąg, aby za nim jechać  ·  H - pomoc", 5.0)

    panning = False
    press = None          # miejsce wciśnięcia lewego przycisku (klik czy przeciąganie)
    drag = 0.0

    def follow(trip):
        if transit is None:
            return
        transit.follow = trip
        if trip is None:
            minimap.route = None
            return
        tc.message("Śledzenie: " + transit.trip_text(trip), 3.0)

    def unfollow(msg="Koniec śledzenia"):
        if transit is not None and transit.follow is not None:
            follow(None)
            tc.message(msg, 1.5)

    last = time.perf_counter()
    while True:
        now = time.perf_counter()
        dt = min(0.1, now - last)
        last = now
        mouse = pygame.mouse.get_pos()
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                return "quit"
            if ev.type == pygame.MOUSEBUTTONDOWN:
                if hud.show_help and ev.button == 1:
                    hud.show_help = False
                    continue
                if ev.button in (1, 2, 3):
                    if ev.button == 1 and hud.minimap_rect.collidepoint(ev.pos):
                        cam.cx, cam.cy = minimap.px_to_tile(ev.pos[0] - hud.minimap_rect.x,
                                                            ev.pos[1] - hud.minimap_rect.y)
                        cam.clamp(world.w, world.h)
                        panning = "minimap"
                        unfollow()
                    elif ev.button == 1 and hud.buttons and any(r.collidepoint(ev.pos)
                                                                 for r in hud.buttons.values()):
                        res = hud.click(ev.pos, tc)
                        if res in ("rot-", "rot+"):
                            rotate_view(cam, minimap, tc, -1 if res == "rot-" else 1)
                    else:
                        panning = True
                        if ev.button == 1:
                            press, drag = ev.pos, 0.0
                elif ev.button == 4:
                    cam.zoom(+1, ev.pos)
                elif ev.button == 5:
                    cam.zoom(-1, ev.pos)
            elif ev.type == pygame.MOUSEBUTTONUP:
                if ev.button == 1 and press is not None and drag < 6 and transit is not None:
                    if transit.hover_trip is not None:
                        follow(transit.hover_trip)
                    else:
                        unfollow()
                press = None
                panning = False
            elif ev.type == pygame.MOUSEMOTION:
                if panning is True and any(ev.buttons):
                    drag += abs(ev.rel[0]) + abs(ev.rel[1])
                    if drag < 6 and press is not None:
                        continue        # drobne drgnięcie myszy przy kliknięciu
                    unfollow()
                    cam.pan_pixels(*ev.rel)
                    cam.clamp(world.w, world.h)
                elif panning == "minimap" and ev.buttons[0]:
                    cam.cx, cam.cy = minimap.px_to_tile(ev.pos[0] - hud.minimap_rect.x,
                                                        ev.pos[1] - hud.minimap_rect.y)
                    cam.clamp(world.w, world.h)
            elif ev.type == pygame.MOUSEWHEEL:
                cam.zoom(1 if ev.y > 0 else -1, mouse)
            elif ev.type == pygame.KEYDOWN:
                k = ev.key
                ctrl = ev.mod & pygame.KMOD_CTRL
                if hud.show_help and k not in (pygame.K_h, pygame.K_F1):
                    hud.show_help = False
                if k in (pygame.K_COMMA, pygame.K_PERIOD) or (ctrl and k in (pygame.K_q, pygame.K_e)):
                    rotate_view(cam, minimap, tc, -1 if k in (pygame.K_COMMA, pygame.K_q) else 1)
                elif k == pygame.K_ESCAPE:
                    if transit is not None and transit.follow is not None:
                        unfollow()
                    else:
                        return "quit"
                elif k == pygame.K_F2:
                    return "menu"
                elif k == pygame.K_SPACE:
                    tc.toggle_pause()
                elif k in (pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS):
                    tc.step(+1)
                elif k in (pygame.K_MINUS, pygame.K_KP_MINUS):
                    tc.step(-1)
                elif k in (pygame.K_h, pygame.K_F1):
                    hud.show_help = not hud.show_help
                elif k == pygame.K_PAGEUP:
                    cam.zoom(+1)
                elif k == pygame.K_PAGEDOWN:
                    cam.zoom(-1)

        keys = pygame.key.get_pressed()
        dx = (keys[pygame.K_d] or keys[pygame.K_RIGHT]) - (keys[pygame.K_a] or keys[pygame.K_LEFT])
        dy = (keys[pygame.K_s] or keys[pygame.K_DOWN]) - (keys[pygame.K_w] or keys[pygame.K_UP])
        if dx or dy:
            unfollow()
            cam.pan_pixels(-dx * PAN_SPEED * dt, -dy * PAN_SPEED * dt)
            cam.clamp(world.w, world.h)
        tc.update(dt)
        if transit is not None:
            transit.update(dt, tc.speed)
            if transit.follow is not None:
                pos = transit.trip_pos(transit.follow)
                if pos is None:
                    unfollow("Kurs dojechał do końca trasy")
                else:
                    cam.cx, cam.cy = pos[0], pos[1]
                    cam.clamp(world.w, world.h)
                    p = transit.follow.pattern
                    minimap.route = (p.pts, transit.trip_color(transit.follow), pos[:2])
        if minimap.dirty:
            minimap.rebuild()

        screen.fill(BG)
        hover_hit = []
        renderer.draw(screen, cam, between=lambda s: hover_hit.append(
            draw_transit(s, cam, transit, mouse, label_font, can_follow=True)))
        poi = draw_pois(screen, cam, world, mouse, font)
        st = draw_stations(screen, cam, transit, mouse, label_font)
        hit = hover_hit[0] if hover_hit else None
        if st is not None and not isinstance(hit, str):
            hit = st
        tile = None if hud.hit(mouse) else cam.to_tile(*mouse)
        if tile is not None and not hud.show_help:
            pygame.draw.polygon(screen, (255, 255, 255), cam.tile_polygon(*tile, *tile), 1)
        hud.draw(screen, world, tile, minimap, cam, clock.get_fps(), transit, tc)
        if transit is not None and transit.follow is not None and not hud.show_help:
            t = font.render("Śledzisz:  " + transit.trip_text(transit.follow) + "   ·   Esc - koniec",
                            True, (255, 236, 190))
            box = t.get_rect(midtop=(sw // 2, TOP_H + 8)).inflate(20, 10)
            pygame.draw.rect(screen, PANEL, box, border_radius=5)
            pygame.draw.rect(screen, transit.trip_color(transit.follow), box, 2,
                             border_radius=5)
            screen.blit(t, t.get_rect(center=box.center))
        if not hud.show_help and tile is not None:
            if isinstance(hit, str):
                draw_label(screen, hit, mouse, font)
            elif hit is not None:
                draw_label(screen, stop_text(transit, hit), mouse, font)
            elif poi:
                draw_label(screen, poi, mouse, font)
        pygame.display.flip()
        clock.tick(60)
        await asyncio.sleep(0)


def load_stats_file(assets):
    try:
        with open(os.path.join(assets, "cities", "stats.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None
