"""Rysowanie wspólne dla gry (SimGZM) i przeglądarki mapy (Mapa GZM).

Pojazdy i przystanki, stacje kolejowe, znaczniki „i”, dymki, ekran wczytywania, obrót widoku.
"""
import bisect

import pygame

from . import vector_draw as V
from .iso import VIEW_NAMES
from .renderer import BG


def draw_loading(screen, font, text):
    screen.fill(BG)
    t = font.render(text, True, (230, 232, 238))
    screen.blit(t, t.get_rect(center=(screen.get_width() // 2, screen.get_height() // 2)))
    s = font.render("Dane mapy © OpenStreetMap contributors (ODbL)", True, (150, 156, 170))
    screen.blit(s, s.get_rect(center=(screen.get_width() // 2, screen.get_height() // 2 + 40)))
    pygame.display.flip()


POI_COLORS = {"school": (240, 200, 60), "health": (235, 90, 90), "church": (200, 180, 150),
              "civic": (240, 200, 60), "police": (110, 140, 230), "fire": (235, 110, 60)}


def draw_pois(screen, cam, world, mouse, font):
    """Znaczniki „i” przy ważnych obiektach; zwraca nazwę obiektu pod kursorem."""
    if world.vec is None or cam.w < 32:
        return None
    hit = None
    s = 7 if cam.w == 32 else 9
    for x, y, typ, name in world.vec.pois:
        if typ == "school" and cam.w < 64:
            continue     # szkół i przedszkoli jest dużo - dopiero przy największym zbliżeniu
        sx, sy = cam.to_screen(x, y)
        sy -= 3 * s
        if not (-20 < sx < cam.sw + 20 and -20 < sy < cam.sh + 20):
            continue
        r = pygame.Rect(sx - s, sy - s, 2 * s, 2 * s)
        pygame.draw.line(screen, (40, 40, 40), (sx, sy + s), (sx, sy + 3 * s), 1)
        pygame.draw.rect(screen, (30, 30, 30), r.inflate(2, 2), border_radius=3)
        pygame.draw.rect(screen, POI_COLORS.get(typ, (240, 200, 60)), r, border_radius=3)
        pygame.draw.line(screen, (30, 30, 30), (sx, sy - s + 3), (sx, sy - s + 4), 2)
        pygame.draw.line(screen, (30, 30, 30), (sx, sy - s + 7), (sx, sy + s - 3), 2)
        if r.inflate(6, 6).collidepoint(mouse):
            hit = name
    return hit


_LABELS = {}


def draw_transit(screen, cam, transit, mouse, font, can_follow=False):
    """Przystanki i pojazdy (między podłożem a budynkami). Zwraca przystanek pod kursorem."""
    if transit is None:
        return None
    iso = cam.iso()
    sw, sh = cam.sw, cam.sh
    hit = None
    if cam.w >= 16:
        rail = transit.is_rail_stop
        for i, (x, y, name, inside) in enumerate(transit.stops):
            if not inside or rail[i]:
                continue      # stacje kolejowe: draw_stations (nad budynkami)
            sx, sy = iso.pt(x, y)
            if -20 < sx < sw + 20 and -40 < sy < sh + 20:
                r = V.draw_stop(screen, iso, x, y)
                if r.inflate(8, 8).collidepoint(mouse):
                    hit = i
    if transit.follow is not None:
        draw_route(screen, cam, transit, transit.follow)
    vis = []
    # pojazd pod kursorem (dowolny wagon pociągu) - opis w dymku, klik = śledzenie
    best = None
    reach = max(7.0, cam.w * 0.7) ** 2
    lift = max(2, cam.w // 6)
    cur = None
    for x, y, dx, dy, route, head, trip in transit.active:
        if head:
            cur = trip              # kolejne wagony należą do tego pociągu
        sx, sy = iso.pt(x, y)
        if -60 < sx < sw + 60 and -60 < sy < sh + 60:
            u, v = iso.view(x, y)
            vis.append((u + v, x, y, dx, dy, route, head))
            if cur is not None:
                d = (sx - mouse[0]) ** 2 + (sy - lift - mouse[1]) ** 2
                if d < reach and (best is None or d < best[0]):
                    best = (d, cur)
    vis.sort()
    for _, x, y, dx, dy, route, head in vis:
        r = transit.routes[route]
        label = None
        if cam.w >= 32 and head:
            key = (r["num"], cam.w)
            label = _LABELS.get(key)
            if label is None:
                t = font.render(r["num"], True, (255, 255, 255))
                label = pygame.Surface((t.get_width() + 4, t.get_height()), pygame.SRCALPHA)
                label.fill((20, 20, 30, 190))
                label.blit(t, (2, 0))
                _LABELS[key] = label
        V.draw_vehicle(screen, iso, x, y, dx, dy, r["type"], r["color"], label)
    transit.hover_trip = best[1] if best is not None else None
    if best is not None:            # pojazd ma pierwszeństwo przed przystankiem
        if not can_follow or best[1] is transit.follow:
            return transit.trip_text(best[1])
        return transit.trip_text(best[1]) + "  (kliknij, aby śledzić)"
    return hit


def draw_route(screen, cam, transit, trip):
    """Trasa śledzonego kursu: przejechany odcinek przygaszony, przystanki jako kropki."""
    p = trip.pattern
    pos = transit.trip_pos(trip)
    iso = cam.iso()
    pts, cum = p.pts, p.cum
    if len(pts) < 2:
        return
    scr = [iso.pt(x, y) for x, y in pts]
    color = transit.trip_color(trip)
    wd = max(3, cam.w // 5)
    k = bisect.bisect_right(cum, pos[2]) if pos is not None else 0
    done, todo = scr[:k + 1], scr[max(0, k):]
    if pos is not None and 0 < k < len(scr):
        mid = iso.pt(pos[0], pos[1])
        done = scr[:k] + [mid]
        todo = [mid] + scr[k:]
    if len(done) >= 2:
        pygame.draw.lines(screen, (90, 90, 96), False, done, wd)
    if len(todo) >= 2:
        pygame.draw.lines(screen, (20, 20, 28), False, todo, wd + 4)
        pygame.draw.lines(screen, color, False, todo, wd)
    rad = max(3, wd)
    for s, d in zip(p.stops, p.dists):
        if s < 0:
            continue
        x, y, _, _ = p.at(d)
        c = iso.pt(x, y)
        passed = pos is not None and d < pos[2]
        pygame.draw.circle(screen, (20, 20, 28), c, rad + 2)
        pygame.draw.circle(screen, (150, 150, 156) if passed else (255, 255, 255), c, rad)


def draw_stations(screen, cam, transit, mouse, font):
    """Znaki stacji kolejowych - na wierzchu (perony bywają pod zadaszeniem dworca)."""
    if transit is None or cam.w < 8:
        return None
    iso = cam.iso()
    hit = None
    for i, (x, y, name, inside) in enumerate(transit.stops):
        if not inside or not transit.is_rail_stop[i]:
            continue
        sx, sy = iso.pt(x, y)
        if -40 < sx < cam.sw + 40 and -60 < sy < cam.sh + 20:
            r = V.draw_station(screen, iso, x, y)
            if cam.w >= 16:
                key = ("st", name)
                t = _LABELS.get(key)
                if t is None:
                    t = _LABELS[key] = font.render(name, True, (255, 255, 255))
                b = t.get_rect(midbottom=(r.centerx, r.y - 2)).inflate(6, 2)
                pygame.draw.rect(screen, (20, 50, 120), b, border_radius=2)
                screen.blit(t, t.get_rect(center=b.center))
            if r.inflate(8, 8).collidepoint(mouse):
                hit = i
    return hit


def rotate_view(cam, minimap, notify, delta):
    """Obrót widoku o 90° (środek ekranu zostaje w miejscu); notify - obiekt z metodą message()."""
    cam.rotate(delta)
    minimap.set_rotation(cam.rot)
    minimap.rebuild()
    notify.message(f"Widok {VIEW_NAMES[cam.rot]}", 1.5)


def stop_text(transit, i):
    name = transit.stops[i][2]
    deps = transit.departures(i, 4)
    if not deps:
        return f"{name}: brak odjazdów"
    return f"{name}:  " + "   ".join(f"{num} – {t}" for num, t in deps)


def draw_label(screen, text, pos, font):
    t = font.render(text, True, (240, 236, 220))
    box = t.get_rect(midbottom=(pos[0], pos[1] - 18)).inflate(16, 10)
    pygame.draw.rect(screen, (34, 34, 40), box, border_radius=3)
    pygame.draw.rect(screen, (200, 170, 90), box, 1, border_radius=3)
    screen.blit(t, t.get_rect(center=box.center))
