# /// script
# dependencies = [
#   "numpy",
# ]
# ///
"""SimGZM - gra miejska na danych OpenStreetMap: gminy Metropolii GZM (jedna, kilka lub wszystkie).

Uruchomienie na komputerze:   python app/main.py
W przeglądarce (pygbag):      python -m pygbag app
"""
import asyncio
import os
import sys
import time

import pygame

try:  # numpy przyspiesza wczytywanie dużych map (w pygbag pobierane automatycznie)
    import numpy  # noqa: F401
except ImportError:
    numpy = None

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from game import save as savegame  # noqa: E402
from game import tools_ui  # noqa: E402
from game.hud import Hud, overlay_surface, OVERLAYS  # noqa: E402
from game.transit import Transit  # noqa: E402
from game.iso import Camera  # noqa: E402
from game.renderer import Renderer, Minimap, BG  # noqa: E402
from game.simulation import Simulation, SPEEDS  # noqa: E402
from game.world import World, CELL, load_index  # noqa: E402
from game.menu import choose_cities, load_stats  # noqa: E402
from game.overlays import (draw_loading, draw_pois, draw_transit, draw_stations, rotate_view,  # noqa: E402
                           stop_text, draw_label)

SCREEN = (1280, 720)
PAN_SPEED = 900  # px/s


ASSETS = os.path.join(HERE, "assets")


def available_cities(index):
    """Gminy, których dane są w tej instalacji (wersja przeglądarkowa ma tylko część)."""
    return {c for c in index["cities"] if os.path.exists(os.path.join(ASSETS, "cities", c, "map.bin"))}


_LAYER = {}


def _layer(screen):
    """Wielokrotnie używana przezroczysta warstwa na cały ekran."""
    surf = _LAYER.get("s")
    if surf is None or surf.get_size() != screen.get_size():
        surf = _LAYER["s"] = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
    surf.fill((0, 0, 0, 0))
    return surf


def draw_overlay_cells(screen, cam, sim, world, kind):
    """Nakładka na głównej mapie (tylko przy większym przybliżeniu)."""
    if kind is None or cam.w < 16:
        return
    surf = _layer(screen)
    corners = [cam.to_tile_f(0, 0), cam.to_tile_f(cam.sw, 0),
               cam.to_tile_f(0, cam.sh), cam.to_tile_f(cam.sw, cam.sh)]
    x0 = max(0, int(min(c[0] for c in corners)) // CELL)
    x1 = min(world.cw - 1, int(max(c[0] for c in corners)) // CELL)
    y0 = max(0, int(min(c[1] for c in corners)) // CELL)
    y1 = min(world.ch - 1, int(max(c[1] for c in corners)) // CELL)
    for cy in range(y0, y1 + 1):
        for cx in range(x0, x1 + 1):
            c = cy * world.cw + cx
            if world.cell_land[c] == 0:
                continue
            if kind == "happy":
                v = sim.happy[c] / 100
            elif kind == "pollution":
                v = sim.pollution[c]
            else:
                v = sim.cov[kind][c]
            if kind == "pollution":
                if v < 0.02:
                    continue
                col = (200, 80, 40, int(30 + 140 * v))
            else:
                col = (int(230 * (1 - v)), int(60 + 170 * v), 60, 90)
            pts = cam.tile_polygon(cx * CELL, cy * CELL, cx * CELL + CELL - 1, cy * CELL + CELL - 1)
            pygame.draw.polygon(surf, col, pts)
    screen.blit(surf, (0, 0))


def draw_preview(screen, cam, world, sim, tool, drag_start, hover, font):
    if hover is None:
        return
    if tool.kind == "inspect":
        if world.inside(*hover):
            pygame.draw.polygon(screen, (255, 255, 255), cam.tile_polygon(*hover, *hover), 1)
        return
    start = drag_start or hover
    changes, cost, err = tools_ui.plan(world, tool, start, hover)
    if tool.kind == "rect":
        polys = [cam.tile_polygon(*start, *hover)]
    elif tool.kind == "line":
        x0, y0 = start
        x1, y1 = hover
        polys = [cam.tile_polygon(x0, y0, x1, y0), cam.tile_polygon(x1, y0, x1, y1)]
    else:
        o = tool.size // 2
        x, y = hover
        polys = [cam.tile_polygon(x - o, y - o, x - o + tool.size - 1, y - o + tool.size - 1)]
    ok = err is None and cost <= sim.money
    col = (120, 230, 120) if ok else (240, 100, 90)
    surf = _layer(screen)
    for p in polys:
        pygame.draw.polygon(surf, (*col, 70), p)
        pygame.draw.polygon(surf, (*col, 230), p, 2)
    screen.blit(surf, (0, 0))
    label = err or (f"{cost:,} zł".replace(",", " ") if changes else "")
    if label:
        mx, my = pygame.mouse.get_pos()
        t = font.render(label, True, col)
        bg = t.get_rect(topleft=(mx + 16, my + 12)).inflate(10, 6)
        pygame.draw.rect(screen, (24, 28, 36), bg, border_radius=4)
        screen.blit(t, t.get_rect(center=bg.center))


def detect_mode():
    """Gra albo przeglądarka mapy: argument --mapa, plik mode.txt (wersja przeglądarkowa)."""
    if "--mapa" in sys.argv:
        return "viewer"
    try:
        with open(os.path.join(HERE, "mode.txt"), "r", encoding="utf-8") as f:
            if f.read().strip() == "viewer":
                return "viewer"
    except OSError:
        pass
    return "game"


async def main(mode=None):
    mode = mode or detect_mode()
    viewer = mode == "viewer"
    pygame.init()
    screen = pygame.display.set_mode(SCREEN)
    if sys.platform == "emscripten":   # pygbag liczy proporcje kanwy przed set_mode - przelicz je teraz
        try:
            import platform as _pf
            _pf.window.config.gui_divider = 1
            _pf.window.window_resize()
        except Exception as e:  # noqa: BLE001
            print("window_resize:", e)
    pygame.display.set_caption("Mapa GZM" if viewer else "SimGZM")
    font = pygame.font.Font(None, 22)
    label_font = pygame.font.Font(None, 15)
    clock = pygame.time.Clock()
    index = load_index(ASSETS)
    avail = available_cities(index)
    stats = load_stats(ASSETS)
    while True:
        if viewer:
            ids = await choose_cities(screen, clock, index, avail, stats, ASSETS,
                                      title="Mapa Metropolii GZM - wybierz gminy", play_label="Pokaż mapę  (Enter)")
            if not ids:
                break
            from game.viewer import explore
            if await explore(screen, font, label_font, clock, ids, ASSETS, stats) == "quit":
                break
            pygame.display.set_caption("Mapa GZM")
            continue
        ids = await choose_cities(screen, clock, index, avail, stats, ASSETS)
        if not ids:
            break
        if await play(screen, font, label_font, clock, ids) == "quit":
            break
    pygame.quit()


async def play(screen, font, label_font, clock, ids):
    """Rozgrywka w wybranych gminach. Zwraca "menu" albo "quit"."""
    n = len(ids)
    draw_loading(screen, font, f"Wczytywanie mapy ({n} {'gmina' if n == 1 else 'gmin'})...")
    await asyncio.sleep(0)
    world = World(ASSETS, ids)
    draw_loading(screen, font, f"{world.meta.get('title', '')}: uruchamianie symulacji...")
    await asyncio.sleep(0)
    transit = None
    tdir = os.path.join(ASSETS, "transit")
    paths = [p for p in (os.path.join(tdir, "bus.bin"), os.path.join(tdir, "rail.bin")) if os.path.exists(p)]
    if paths:
        draw_loading(screen, font, "Wczytywanie rozkładów jazdy (ZTM, PKP PLK)...")
        await asyncio.sleep(0)
        transit = Transit(paths, world)
    sim = Simulation(world)
    sim.transit = transit
    renderer = Renderer(world)
    minimap = Minimap(world, 240)
    minimap.rebuild()
    hud = Hud(SCREEN)
    hud.title = world.meta.get("title", "Czeladź")
    pygame.display.set_caption(f"SimGZM - {hud.title}")
    sx, sy = world.meta.get("start", [world.w // 2, world.h // 2])
    cam = Camera(sx, sy, *SCREEN, zi=3)
    # sektory wektorów wokół startu - zanim gracz zobaczy mapę (bez szarpnięcia na starcie)
    for dy in (-128, 0, 128):
        for dx in (-128, 0, 128):
            if world.inside(min(world.w - 1, max(0, sx + dx)), min(world.h - 1, max(0, sy + dy))):
                world.vec.sector(min(world.w - 1, max(0, sx + dx)), min(world.h - 1, max(0, sy + dy)))

    drag_start = None
    panning = False
    minimap_timer = 0.0
    overlay_cache = None
    last = time.perf_counter()
    running = True

    while running:
        now = time.perf_counter()
        dt = min(0.1, now - last)
        last = now
        mouse = pygame.mouse.get_pos()

        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                return "quit"
            elif ev.type == pygame.MOUSEBUTTONDOWN:
                if hud.show_help and ev.button == 1:
                    hud.show_help = False
                    continue
                if ev.button == 1:
                    if hud.minimap_rect.collidepoint(ev.pos):
                        tx, ty = minimap.px_to_tile(ev.pos[0] - hud.minimap_rect.x,
                                                    ev.pos[1] - hud.minimap_rect.y)
                        cam.cx, cam.cy = tx, ty
                        cam.clamp(world.w, world.h)
                        panning = "minimap"
                    else:
                        res = hud.click(ev.pos, sim)
                        if res in ("rot-", "rot+"):
                            rotate_view(cam, minimap, sim, -1 if res == "rot-" else 1)
                        if res == "overlay":
                            overlay_cache = None
                            minimap.dirty = True
                        if not res and not hud.hit(ev.pos):
                            drag_start = cam.to_tile(*ev.pos)
                elif ev.button in (2, 3):
                    panning = True
                    drag_start = None
                elif ev.button == 4:
                    cam.zoom(+1, ev.pos)
                elif ev.button == 5:
                    cam.zoom(-1, ev.pos)
            elif ev.type == pygame.MOUSEBUTTONUP:
                if ev.button == 1 and panning == "minimap":
                    panning = False
                elif ev.button == 1 and drag_start is not None:
                    end = cam.to_tile(*ev.pos)
                    if hud.tool.kind != "inspect":
                        tools_ui.apply(world, sim, hud.tool, drag_start, end)
                    drag_start = None
                elif ev.button in (2, 3):
                    panning = False
            elif ev.type == pygame.MOUSEMOTION:
                if panning is True:
                    cam.pan_pixels(*ev.rel)
                    cam.clamp(world.w, world.h)
                elif panning == "minimap" and ev.buttons[0]:
                    tx, ty = minimap.px_to_tile(ev.pos[0] - hud.minimap_rect.x,
                                                ev.pos[1] - hud.minimap_rect.y)
                    cam.cx, cam.cy = tx, ty
                    cam.clamp(world.w, world.h)
            elif ev.type == pygame.MOUSEWHEEL:
                cam.zoom(1 if ev.y > 0 else -1, mouse)
            elif ev.type == pygame.KEYDOWN:
                k = ev.key
                name = pygame.key.name(k).lower()
                if hud.show_help and k not in (pygame.K_h,):
                    hud.show_help = False
                ctrl = ev.mod & pygame.KMOD_CTRL
                if k in (pygame.K_COMMA, pygame.K_PERIOD) or (ctrl and k in (pygame.K_q, pygame.K_e)):
                    rotate_view(cam, minimap, sim, -1 if k in (pygame.K_COMMA, pygame.K_q) else 1)
                    continue
                if name in tools_ui.BY_HOTKEY:
                    hud.tool_idx = tools_ui.TOOLS.index(tools_ui.BY_HOTKEY[name])
                    drag_start = None
                elif k == pygame.K_ESCAPE:
                    drag_start = None
                    hud.tool_idx = 0
                elif k == pygame.K_SPACE:
                    sim.message(sim.toggle_pause(), 2.0)
                elif k in (pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS):
                    sim.message(sim.set_speed(min(len(SPEEDS) - 1, max(1, sim.speed + 1))), 2.0)
                elif k in (pygame.K_MINUS, pygame.K_KP_MINUS):
                    sim.message(sim.set_speed(max(1, sim.speed - 1)), 2.0)
                elif k == pygame.K_LEFTBRACKET:
                    sim.tax = max(1, sim.tax - 1)
                    sim.fields_dirty = True
                elif k == pygame.K_RIGHTBRACKET:
                    sim.tax = min(25, sim.tax + 1)
                    sim.fields_dirty = True
                elif k == pygame.K_o:
                    hud.overlay_idx = (hud.overlay_idx + 1) % len(OVERLAYS)
                    overlay_cache = None
                    minimap.dirty = True
                elif k == pygame.K_h or k == pygame.K_F1:
                    hud.show_help = not hud.show_help
                elif k == pygame.K_F5:
                    try:
                        savegame.save(world, sim)
                        sim.message("Gra zapisana")
                    except Exception as e:  # noqa: BLE001
                        sim.message(f"Błąd zapisu: {e}")
                elif k == pygame.K_F9:
                    try:
                        if savegame.load(world, sim):
                            renderer.clear()
                            minimap.dirty = True
                            sim.message("Gra wczytana")
                        else:
                            sim.message("Brak zapisanej gry")
                    except Exception as e:  # noqa: BLE001
                        sim.message(f"Błąd wczytywania: {e}")
                elif k == pygame.K_F2:
                    return "menu"
                elif k == pygame.K_PAGEUP:
                    cam.zoom(+1)
                elif k == pygame.K_PAGEDOWN:
                    cam.zoom(-1)

        # przesuwanie klawiaturą
        keys = pygame.key.get_pressed()
        dx = (keys[pygame.K_d] or keys[pygame.K_RIGHT]) - (keys[pygame.K_a] or keys[pygame.K_LEFT])
        dy = (keys[pygame.K_s] or keys[pygame.K_DOWN]) - (keys[pygame.K_w] or keys[pygame.K_UP])
        if dx or dy:
            cam.pan_pixels(-dx * PAN_SPEED * dt, -dy * PAN_SPEED * dt)
            cam.clamp(world.w, world.h)

        if not hud.show_help:
            sim.update(dt)
            if transit is not None:
                transit.update(dt, sim.speed)

        # minimapa: odświeżanie co jakiś czas
        minimap_timer += dt
        if minimap.dirty and minimap_timer > 2.0:
            minimap_timer = 0.0
            if hud.overlay is not None:
                overlay_cache = overlay_surface(sim, world, hud.overlay)
            minimap.rebuild(overlay_cache)

        # rysowanie
        screen.fill(BG)
        stop_hover = []
        renderer.draw(screen, cam, between=lambda s: stop_hover.append(
            draw_transit(s, cam, transit, mouse, label_font)))
        draw_overlay_cells(screen, cam, sim, world, hud.overlay)
        poi_hover = draw_pois(screen, cam, world, mouse, font)
        st_hit = draw_stations(screen, cam, transit, mouse, label_font)
        if st_hit is not None and not (stop_hover and isinstance(stop_hover[0], str)):
            stop_hover = [st_hit]
        hover = None
        if not hud.hit(mouse):
            hover = cam.to_tile(*mouse)
            if not hud.show_help:
                draw_preview(screen, cam, world, sim, hud.tool, drag_start, hover, font)
        hud.draw(screen, sim, world, hover, minimap, cam, clock.get_fps(), transit)
        if not hud.show_help:
            if stop_hover and isinstance(stop_hover[0], str):
                draw_label(screen, stop_hover[0], mouse, font)       # relacja pociągu
            elif stop_hover and stop_hover[0] is not None:
                draw_label(screen, stop_text(transit, stop_hover[0]), mouse, font)
            elif poi_hover:
                draw_label(screen, poi_hover, mouse, font)
        pygame.display.flip()
        clock.tick(60)
        await asyncio.sleep(0)
    return "quit"


if __name__ == "__main__":
    asyncio.run(main())
