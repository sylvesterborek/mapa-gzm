"""Interfejs: górny pasek, paleta narzędzi, panel informacji, minimapa."""
import pygame

from . import tiles as T
from .simulation import SPEEDS
from .tools_ui import TOOLS

TOP_H = 34
TOOL_W = 52
TOOL_H = 42
PANEL = (24, 28, 36)
PANEL_LIGHT = (44, 50, 62)
TEXT = (230, 232, 238)
MUTED = (150, 156, 170)
GOOD = (120, 210, 120)
BAD = (230, 110, 100)

OVERLAYS = [
    (None, "Brak nakładki"),
    ("happy", "Zadowolenie"),
    ("pollution", "Zanieczyszczenie"),
    (T.SCHOOL, "Zasięg szkół"),
    (T.HEALTH, "Zasięg ochrony zdrowia"),
    (T.POLICE, "Zasięg policji"),
    (T.FIRE, "Zasięg straży"),
    (T.STOP, "Zasięg komunikacji"),
]


def fmt_money(v):
    s = f"{abs(int(v)):,}".replace(",", " ")
    return ("-" if v < 0 else "") + s + " zł"


def draw_minimap(self, screen, minimap, cam, footer, footer_key=None):
    """Minimapa z prostokątem widoku, strzałką N, przyciskami obrotu i stopką (self: obiekt HUD)."""
    if minimap.surface is None:
        return
    ms = minimap.surface
    pad = 8
    box = pygame.Rect(self.sw - ms.get_width() - pad * 3, self.sh - ms.get_height() - pad * 3 - 18,
                      ms.get_width() + pad * 2, ms.get_height() + pad * 2 + 18)
    pygame.draw.rect(screen, PANEL, box, border_radius=6)
    mx, my = box.x + pad, box.y + pad
    screen.blit(ms, (mx, my))
    self.minimap_rect = pygame.Rect(mx, my, ms.get_width(), ms.get_height())
    # prostokąt widoku
    corners = [cam.to_tile_f(0, TOP_H), cam.to_tile_f(cam.sw, TOP_H),
               cam.to_tile_f(cam.sw, cam.sh), cam.to_tile_f(0, cam.sh)]
    pts = [(mx + p[0], my + p[1]) for p in (minimap.tile_to_px(*c) for c in corners)]
    pygame.draw.polygon(screen, (255, 255, 255), pts, 1)
    # trasa śledzonego kursu (Mapa GZM)
    route = getattr(minimap, "route", None)
    if route and len(route[0]) >= 2:
        rpts, rcol, here = route
        step = max(1, len(rpts) // 400)
        line = [(mx + p[0], my + p[1]) for p in (minimap.tile_to_px(x, y) for x, y in rpts[::step] + [rpts[-1]])]
        pygame.draw.lines(screen, (20, 20, 28), False, line, 4)
        pygame.draw.lines(screen, rcol, False, line, 2)
        if here is not None:
            hx, hy = minimap.tile_to_px(*here)
            pygame.draw.circle(screen, (20, 20, 28), (mx + hx, my + hy), 5)
            pygame.draw.circle(screen, (255, 255, 255), (mx + hx, my + hy), 3)
    # strzałka północy (widok można obracać)
    W, H = minimap.world.w, minimap.world.h
    c = minimap.tile_to_px(W / 2, H / 2)
    n = minimap.tile_to_px(W / 2, H / 2 - (W + H) / 12)
    dx, dy = n[0] - c[0], n[1] - c[1]
    ln = max(1e-6, (dx * dx + dy * dy) ** 0.5)
    ax, ay = box.x + 34, box.y + 36
    tip = (ax + dx / ln * 16, ay + dy / ln * 16)
    pygame.draw.circle(screen, PANEL, (ax, ay), 22)
    pygame.draw.line(screen, (230, 80, 70), (ax, ay), tip, 3)
    pygame.draw.circle(screen, (230, 80, 70), (int(tip[0]), int(tip[1])), 3)
    t = self.text("N", TEXT, self.font_small)
    screen.blit(t, t.get_rect(center=(ax + dx / ln * 27, ay + dy / ln * 27)))
    # przyciski obrotu widoku nad minimapą
    bw = (box.w - 6) // 2
    for i, (key, label) in enumerate((("rot-", "<  Obróć  (,)"), ("rot+", "Obróć  (.)  >"))):
        br = pygame.Rect(box.x + i * (bw + 6), box.y - 26, bw, 22)
        pygame.draw.rect(screen, PANEL, br, border_radius=5)
        pygame.draw.rect(screen, PANEL_LIGHT, br, 1, border_radius=5)
        t = self.text(label, TEXT, self.font_small)
        screen.blit(t, t.get_rect(center=br.center))
        self.buttons[key] = br
    r = pygame.Rect(box.x + pad, box.bottom - 22, box.w - pad * 2, 18)
    pygame.draw.rect(screen, PANEL_LIGHT, r, border_radius=4)
    t = self.text(footer, TEXT, self.font_small)
    screen.blit(t, t.get_rect(center=r.center))
    if footer_key:
        self.buttons[footer_key] = r


class Hud:
    def __init__(self, screen_size):
        self.sw, self.sh = screen_size
        self.font = pygame.font.Font(None, 20)
        self.font_small = pygame.font.Font(None, 16)
        self.font_big = pygame.font.Font(None, 30)
        self.tool_idx = 0
        self.buttons = {}      # nazwa -> Rect
        self.overlay_idx = 0
        self.show_help = True
        self.minimap_rect = pygame.Rect(0, 0, 0, 0)
        self._text_cache = {}
        self.transit = None
        self.title = "Czeladź"

    @property
    def tool(self):
        return TOOLS[self.tool_idx]

    @property
    def overlay(self):
        return OVERLAYS[self.overlay_idx][0]

    def resize(self, size):
        self.sw, self.sh = size

    def text(self, s, color=TEXT, font=None):
        font = font or self.font
        key = (s, color, id(font))
        surf = self._text_cache.get(key)
        if surf is None:
            if len(self._text_cache) > 400:
                self._text_cache.clear()
            surf = self._text_cache[key] = font.render(s, True, color)
        return surf

    # ------------------------------------------------------------ input
    def hit(self, pos):
        """Czy punkt leży na elemencie interfejsu."""
        x, y = pos
        if y < TOP_H or (x < TOOL_W and y < TOP_H + 8 + len(TOOLS) * TOOL_H):
            return True
        if self.minimap_rect.collidepoint(pos):
            return True
        return False

    def click(self, pos, sim):
        for name, r in self.buttons.items():
            if r.collidepoint(pos):
                if name.startswith("tool:"):
                    self.tool_idx = int(name[5:])
                elif name == "pause":
                    sim.message(sim.toggle_pause(), 2.0)
                elif name in ("speed-", "speed+"):
                    n = sim.speed + (1 if name == "speed+" else -1)
                    sim.message(sim.set_speed(max(1, min(len(SPEEDS) - 1, n))), 2.0)
                elif name == "tax-":
                    sim.tax = max(1, sim.tax - 1)
                    sim.fields_dirty = True
                elif name == "tax+":
                    sim.tax = min(25, sim.tax + 1)
                    sim.fields_dirty = True
                elif name == "overlay":
                    self.overlay_idx = (self.overlay_idx + 1) % len(OVERLAYS)
                    return "overlay"
                elif name in ("rot-", "rot+"):
                    return name
                return True
        return False

    # ------------------------------------------------------------ draw
    def draw(self, screen, sim, world, hover, minimap, cam, fps, transit=None):
        self.transit = transit
        self.buttons = {}
        self._top_bar(screen, sim)
        self._toolbar(screen)
        self._info(screen, sim, world, hover)
        self._minimap(screen, minimap, cam)
        self._messages(screen, sim)
        src = "Dane mapy © OpenStreetMap contributors (ODbL)"
        if transit is not None:
            src += "  ·  Rozkład: ZTM GZM (CC BY)"
            if any(r["type"] == "rail" for r in transit.routes):
                src += "  ·  Pociągi: PKP PLK S.A., mkuran.pl"
        attr = self.text(src, MUTED, self.font_small)
        ar = attr.get_rect(bottomleft=(TOOL_W + 8, self.sh - 4)).inflate(8, 4)
        pygame.draw.rect(screen, PANEL, ar, border_radius=3)
        screen.blit(attr, attr.get_rect(center=ar.center))
        f = self.text(f"{fps:.0f} FPS", MUTED, self.font_small)
        screen.blit(f, (self.sw - f.get_width() - 6, TOP_H + 4))
        if transit is not None:
            b = self.text(f"Pojazdy w ruchu: {transit.n_vehicles}", MUTED, self.font_small)
            screen.blit(b, (self.sw - b.get_width() - 6, TOP_H + 18))
        tip = getattr(self, "_speed_tip", None)
        if tip and not self.show_help:
            t = self.text(tip[0], TEXT, self.font_small)
            box = t.get_rect(midtop=(tip[1].centerx, TOP_H + 4)).inflate(12, 8)
            box.clamp_ip(pygame.Rect(0, 0, self.sw, self.sh))
            pygame.draw.rect(screen, PANEL, box, border_radius=4)
            pygame.draw.rect(screen, PANEL_LIGHT, box, 1, border_radius=4)
            screen.blit(t, t.get_rect(center=box.center))
        if self.show_help:
            self._help(screen)

    def _top_bar(self, screen, sim):
        pygame.draw.rect(screen, PANEL, (0, 0, self.sw, TOP_H))
        pygame.draw.line(screen, PANEL_LIGHT, (0, TOP_H - 1), (self.sw, TOP_H - 1))
        x = 10
        title = self.text(self.title, (255, 214, 120), self.font_big)
        screen.blit(title, (x, (TOP_H - title.get_height()) // 2))
        x += title.get_width() + 18
        bal = sim.last_income - sim.last_expense
        items = [
            (fmt_money(sim.money), GOOD if sim.money >= 0 else BAD),
            (f"({'+' if bal >= 0 else ''}{fmt_money(bal)}/tydz.)", GOOD if bal >= 0 else BAD),
            (f"Mieszkańcy: {sim.population:,}".replace(",", " "), TEXT),
            (f"Zadowol.: {sim.avg_happy:.0f}%", TEXT),
            (sim.date_text(), TEXT),
        ]
        tr = getattr(self, "transit", None)
        if tr is not None:
            items.append((tr.clock_text(), (255, 230, 160)))
        for s, c in items:
            surf = self.text(s, c)
            screen.blit(surf, (x, (TOP_H - surf.get_height()) // 2))
            x += surf.get_width() + 16
        # tempo: pauza, wolniej, stopień, szybciej
        from .transit import CLOCK_SPEED
        mouse = pygame.mouse.get_pos()
        hot_rect = None
        n = sim.speed
        label = f"x{CLOCK_SPEED[n if n else sim.last_speed]}"
        for key, text, wdt in (("pause", "II", 28), ("speed-", "<", 22), ("label", label, 46),
                               ("speed+", ">", 22)):
            r = pygame.Rect(x, 6, wdt, TOP_H - 12)
            if key == "pause":
                col = (180, 90, 80) if n == 0 else PANEL_LIGHT
            elif key == "label":
                col = PANEL if n == 0 else (90, 120, 180)
            else:
                col = PANEL_LIGHT
            pygame.draw.rect(screen, col, r, border_radius=4)
            t = self.text(text, MUTED if key == "label" and n == 0 else TEXT)
            screen.blit(t, t.get_rect(center=r.center))
            if key != "label":
                self.buttons[key] = r
            if r.collidepoint(mouse):
                hot_rect = r
            x += wdt + 3
        if hot_rect is not None:
            self._speed_tip = (sim.speed_text() + "  ·  Spacja: pauza, +/-: tempo", hot_rect)
        else:
            self._speed_tip = None
        x += 10
        # podatek
        t = self.text(f"Podatek {sim.tax}%")
        screen.blit(t, (x, (TOP_H - t.get_height()) // 2))
        x += t.get_width() + 6
        for name, label in (("tax-", "-"), ("tax+", "+")):
            r = pygame.Rect(x, 6, 22, TOP_H - 12)
            pygame.draw.rect(screen, PANEL_LIGHT, r, border_radius=4)
            tt = self.text(label)
            screen.blit(tt, tt.get_rect(center=r.center))
            self.buttons[name] = r
            x += 26
        # popyt RCI
        bx = self.sw - 90
        for k, (key, col) in enumerate((("R", T.COLORS[T.ZONE_R]), ("C", T.COLORS[T.ZONE_C]),
                                        ("I", T.COLORS[T.ZONE_I]))):
            d = sim.demand[key]
            cx = bx + k * 26
            mid = TOP_H // 2
            hgt = int(abs(d) * (mid - 4))
            r = pygame.Rect(cx, mid - hgt if d > 0 else mid, 14, max(1, hgt))
            pygame.draw.rect(screen, col if d > 0 else shade_bad(col), r)
            lbl = self.text(key, MUTED, self.font_small)
            screen.blit(lbl, (cx + 15, mid - lbl.get_height() // 2))
        pygame.draw.line(screen, MUTED, (bx - 2, TOP_H // 2), (bx + 76, TOP_H // 2))

    def _toolbar(self, screen):
        h = 8 + len(TOOLS) * TOOL_H
        pygame.draw.rect(screen, PANEL, (0, TOP_H, TOOL_W, h))
        mouse = pygame.mouse.get_pos()
        tip = None
        for i, tool in enumerate(TOOLS):
            r = pygame.Rect(4, TOP_H + 4 + i * TOOL_H, TOOL_W - 8, TOOL_H - 4)
            sel = i == self.tool_idx
            pygame.draw.rect(screen, (70, 90, 130) if sel else PANEL_LIGHT, r, border_radius=5)
            icon = pygame.Rect(0, 0, 18, 18)
            icon.center = (r.centerx, r.centery - 4)
            pygame.draw.rect(screen, tool.color, icon, border_radius=3)
            if tool.key == "bulldoze":
                pygame.draw.line(screen, (40, 30, 20), icon.topleft, icon.bottomright, 3)
            hk = self.text(tool.hotkey, TEXT if sel else MUTED, self.font_small)
            screen.blit(hk, hk.get_rect(center=(r.centerx, r.bottom - 7)))
            self.buttons[f"tool:{i}"] = r
            if r.collidepoint(mouse):
                tip = (tool, r)
        if tip:
            tool, r = tip
            s = tool.name + (f"  ({tool.cost:,} zł".replace(",", " ")
                             + ("/kafelek)" if tool.kind != "place" else ")") if tool.cost else "")
            t = self.text(s)
            box = t.get_rect(midleft=(r.right + 10, r.centery)).inflate(12, 8)
            pygame.draw.rect(screen, PANEL, box, border_radius=4)
            pygame.draw.rect(screen, PANEL_LIGHT, box, 1, border_radius=4)
            screen.blit(t, t.get_rect(center=box.center))

    def _info(self, screen, sim, world, hover):
        if hover is None or not world.inside(*hover):
            return
        x, y = hover
        t = world.get(x, y)
        if t == T.OUT:
            return
        lines = []
        name = world.name(x, y)
        if name:
            lines.append((name, (255, 230, 160)))
        lines.append((T.NAMES_PL[t], TEXT))
        lv = world.levels(x, y)
        if t in T.BUILDINGS and lv:
            lines.append((f"Kondygnacje: {lv}" + ("  (OSM)" if world.is_historic(x, y) else ""), MUTED))
        res, jobs = sim.residents_at(x, y)
        if res:
            lines.append((f"Mieszkańcy (na 100 m²): {res}", MUTED))
        if jobs:
            lines.append((f"Miejsca pracy (na 100 m²): {jobs}", MUTED))
        c = world.cell_of(x, y)
        lines.append((f"Zadowolenie: {sim.happy[c]:.0f}%   Zanieczyszczenie: {sim.pollution[c] * 100:.0f}%", MUTED))
        cov = sim.cov
        lines.append((f"Szkoła {cov[T.SCHOOL][c] * 100:.0f}%  Zdrowie {cov[T.HEALTH][c] * 100:.0f}%  "
                      f"Policja {cov[T.POLICE][c] * 100:.0f}%  Straż {cov[T.FIRE][c] * 100:.0f}%  "
                      f"Komunikacja {cov[T.STOP][c] * 100:.0f}%", MUTED))
        gm = world.city_name(x, y)
        lines.append((f"Gmina {gm}   ·   kafelek {x}, {y}" if gm else f"Kafelek {x}, {y}", MUTED))
        surfs = [self.text(s, col, self.font if i == 0 else self.font_small) for i, (s, col) in enumerate(lines)]
        w = max(s.get_width() for s in surfs) + 16
        h = sum(s.get_height() + 3 for s in surfs) + 10
        box = pygame.Rect(TOOL_W + 8, self.sh - h - 26, w, h)
        panel = pygame.Surface(box.size, pygame.SRCALPHA)
        panel.fill((*PANEL, 220))
        screen.blit(panel, box.topleft)
        yy = box.y + 6
        for s in surfs:
            screen.blit(s, (box.x + 8, yy))
            yy += s.get_height() + 3

    def _minimap(self, screen, minimap, cam):
        draw_minimap(self, screen, minimap, cam, "Nakładka (O): " + OVERLAYS[self.overlay_idx][1], "overlay")

    def _messages(self, screen, sim):
        y = TOP_H + 10
        for text, left in sim.messages:
            t = self.text(text, (255, 240, 200))
            box = t.get_rect(midtop=(self.sw // 2, y)).inflate(20, 10)
            panel = pygame.Surface(box.size, pygame.SRCALPHA)
            panel.fill((60, 30, 30, min(230, int(left * 120))))
            screen.blit(panel, box.topleft)
            screen.blit(t, t.get_rect(center=box.center))
            y += box.h + 4

    def _help(self, screen):
        lines = [
            (f"{self.title} - rozwijaj prawdziwe miasto!", (255, 214, 120)),
            ("Mapa: dane OpenStreetMap, siatka 10 m x 10 m", MUTED),
            ("", TEXT),
            ("Mysz: LPM - użyj narzędzia (przeciągnij, aby zaznaczyć obszar)", TEXT),
            ("PPM / środkowy przycisk - przesuwanie mapy, kółko - zoom", TEXT),
            ("WSAD / strzałki - przesuwanie, Q / 1-0 / B - narzędzia", TEXT),
            ("Spacja - pauza, +/- - tempo (od czasu rzeczywistego do x120), [ ] - podatek", TEXT),
            ("O - nakładka (zadowolenie, zasięg usług...)", TEXT),
            (", / . (lub Ctrl+Q / Ctrl+E) - obrót widoku o 90°", TEXT),
            ("F5 - zapisz grę, F9 - wczytaj, F2 - zmiana miasta, H - pomoc", TEXT),
            ("", TEXT),
            ("Wyznacz strefy przy drogach - budynki wyrosną, gdy jest popyt (RCI).", MUTED),
            ("Szkoły, przychodnie, policja, straż, przystanki i zieleń zwiększają zadowolenie.", MUTED),
            ("Autobusy, tramwaje (ZTM GZM) i pociągi (PKP PLK) jeżdżą według prawdziwych rozkładów.", MUTED),
            ("Najedź na pociąg, aby zobaczyć jego relację (skąd - dokąd).", MUTED),
            ("", TEXT),
            ("Kliknij, aby zacząć", (255, 214, 120)),
        ]
        surfs = [self.text(s, c, self.font_big if i == 0 else self.font) for i, (s, c) in enumerate(lines)]
        w = max(s.get_width() for s in surfs) + 40
        h = sum(s.get_height() + 6 for s in surfs) + 30
        box = pygame.Rect(0, 0, w, h)
        box.center = (self.sw // 2, self.sh // 2)
        panel = pygame.Surface(box.size, pygame.SRCALPHA)
        panel.fill((*PANEL, 235))
        screen.blit(panel, box.topleft)
        pygame.draw.rect(screen, (255, 214, 120), box, 2, border_radius=8)
        yy = box.y + 15
        for s in surfs:
            screen.blit(s, (box.centerx - s.get_width() // 2, yy))
            yy += s.get_height() + 6


def shade_bad(c):
    return (min(255, c[0] // 2 + 100), c[1] // 3, c[2] // 3)


def overlay_surface(sim, world, kind):
    """Mała powierzchnia (komórka = piksel) z kolorami nakładki."""
    cw, ch = world.cw, world.ch
    surf = pygame.Surface((cw, ch), pygame.SRCALPHA)
    if kind is None:
        return None
    if kind == "happy":
        vals = [v / 100 for v in sim.happy]
    elif kind == "pollution":
        vals = sim.pollution
    else:
        vals = sim.cov[kind]
    for c, v in enumerate(vals):
        if world.cell_land[c] == 0:
            continue
        if kind == "pollution":
            col = (200, 80, 40, int(40 + 180 * v)) if v > 0.02 else (0, 0, 0, 0)
        else:
            col = (int(230 * (1 - v)), int(60 + 170 * v), 60, 170)
        surf.set_at((c % cw, c // cw), col)
    return surf
