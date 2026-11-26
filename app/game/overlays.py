"""Rysowanie wspólne dla gry (SimGZM) i przeglądarki mapy (Mapa GZM).

Pojazdy i przystanki, stacje kolejowe, znaczniki „i”, dymki, ekran wczytywania, obrót widoku.
"""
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


def draw_transit(screen, cam, transit, mouse, font):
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
    vis = []
    # pociąg pod kursorem (dowolny wagon) - relacja w dymku
    best = None
    reach = max(7.0, cam.w * 0.7) ** 2
    lift = max(2, cam.w // 6)
    train = None
    for x, y, dx, dy, route, head, trip in transit.active:
        if head:
            train = trip            # kolejne wagony należą do tego pociągu
        sx, sy = iso.pt(x, y)
        if -60 < sx < sw + 60 and -60 < sy < sh + 60:
            u, v = iso.view(x, y)
            vis.append((u + v, x, y, dx, dy, route, head))
            if train is not None and cam.w >= 8:
                d = (sx - mouse[0]) ** 2 + (sy - lift - mouse[1]) ** 2
                if d < reach and (best is None or d < best[0]):
                    best = (d, train)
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
    if best is not None:
        return transit.train_text(best[1])   # pociąg ma pierwszeństwo przed przystankiem
    return hit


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
