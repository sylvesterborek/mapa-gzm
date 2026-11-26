"""Ekran startowy: wybór gmin Metropolii GZM (jedna, kilka albo wszystkie) + karta danych.

Mapa metropolii z klikalnymi gminami, lista z polami wyboru i karta z danymi GUS
(Bank Danych Lokalnych), Wikidata i gry: dla gminy pod kursorem, a w przeciwnym razie
dla zaznaczonego zestawu (sumy i średnie ważone). Ostatni wybór jest zapamiętywany.
"""
import asyncio
import json
import os
import sys

import pygame

IS_WEB = sys.platform == "emscripten"
BG = (24, 26, 32)
GOLD = (255, 214, 120)
TEXT = (230, 232, 238)
MUTED = (150, 156, 170)
LABEL = (165, 172, 188)
SEL = (232, 176, 72)
SEL_HOT = (255, 206, 110)
OFF = (70, 82, 102)
OFF_HOT = (100, 116, 140)
NA = (44, 48, 58)
CARD = (32, 36, 46)
LAST_KEY = "simgzm_last_selection"


def _load_last():
    try:
        if IS_WEB:
            import platform
            v = platform.window.localStorage.getItem(LAST_KEY)
            return json.loads(str(v)) if v else None
        p = os.path.join(os.path.expanduser("~"), ".simgzm", "last_selection.json")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return None


def _save_last(ids):
    try:
        if IS_WEB:
            import platform
            platform.window.localStorage.setItem(LAST_KEY, json.dumps(ids))
            return
        d = os.path.join(os.path.expanduser("~"), ".simgzm")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "last_selection.json"), "w", encoding="utf-8") as f:
            json.dump(ids, f)
    except Exception:
        pass


def load_stats(assets):
    """Dane z tools/fetch_stats.py (GUS BDL, Wikidata) albo None."""
    try:
        with open(os.path.join(assets, "cities", "stats.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def num(v, dec=0):
    """Liczba po polsku: spacja tysięcy, przecinek dziesiętny."""
    if round(v, dec) == 0:
        v = 0.0          # bez "−0,0"
    s = f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")
    return s.replace("-", "−")


def _fmt(n):
    return num(n)


def combine(rows, vars_info):
    """Wartości zestawu gmin: sumy albo średnie ważone ludnością / powierzchnią."""
    out = {}
    for key, vi in vars_info.items():
        how = vi["agg"]
        tot = den = 0.0
        years = []
        for r in rows:
            v = r.get(key)
            if not v:
                continue
            years.append(v[1])
            if how == "sum":
                tot += v[0]
            else:
                w = r.get("pop" if how == "pop" else "area")
                if w:
                    tot += v[0] * w[0]
                    den += w[0]
        if years and (how == "sum" or den):
            out[key] = [tot if how == "sum" else tot / den, max(years)]
    for k in ("buildings", "stops", "stations"):
        out[k] = sum(r.get(k, 0) for r in rows)
    return out


def card_lines(row, single):
    """(etykieta, wartość) do karty - tylko wskaźniki, które są w danych."""
    L = []

    def g(k):
        v = row.get(k)
        return v if v else None

    pop, area, men = g("pop"), g("area"), g("men")
    if pop:
        s = f"{num(pop[0])} ({pop[1]})"
        if g("pop_change"):
            s += f"  ·  zmiana {num(row['pop_change'][0], 1)}‰ rocznie"
        L.append(("Ludność", s))
    if area:
        s = f"{num(area[0], 1)} km²"
        if pop:
            s += f"  ·  gęstość {num(pop[0] / area[0])} os./km²"
        L.append(("Powierzchnia", s))
    if pop and men and men[0]:
        L.append(("Kobiety na 100 mężczyzn", num((pop[0] - men[0]) / men[0] * 100)))
    if g("age_pre") and g("age_work") and g("age_post"):
        L.append(("Wiek (% ludności)", f"przedprod. {num(row['age_pre'][0])}  ·  prod. {num(row['age_work'][0])}"
                                       f"  ·  poprod. {num(row['age_post'][0])}"))
    if g("births") and g("deaths"):
        s = f"{num(row['births'][0], 1)} / {num(row['deaths'][0], 1)}"
        if g("natural"):
            s += f"  ·  przyrost {num(row['natural'][0], 1)}"
        L.append(("Urodzenia / zgony na 1000", s))
    if g("migration"):
        L.append(("Saldo migracji na 1000", num(row["migration"][0], 1)))
    if g("income") and pop:
        L.append(("Dochody gminy na mieszkańca", f"{num(row['income'][0] / pop[0])} zł ({row['income'][1]})"))
    if g("regon"):
        L.append(("Firmy (REGON) na 10 tys. ludności", num(row["regon"][0])))
    if g("flats"):
        s = num(row["flats"][0])
        if g("flat_area"):
            s += f"  ·  {num(row['flat_area'][0], 1)} m² na osobę"
        if g("flats_new"):
            s += f"  ·  nowe w roku {num(row['flats_new'][0], 1)}"
        L.append(("Mieszkania na 1000 mieszkańców", s))
    if g("forest") or g("bike"):
        parts = []
        if g("forest"):
            parts.append(f"lesistość {num(row['forest'][0], 1)}%")
        if g("bike"):
            parts.append(f"drogi rowerowe {num(row['bike'][0], 1)} km")
        L.append(("Zieleń i rower", "  ·  ".join(parts)))
    if g("preschool"):
        L.append(("Dzieci 3-5 lat w przedszkolach", f"{num(min(100.0, row['preschool'][0] / 10))}%"))
    if g("energy"):
        L.append(("Prąd w domach na mieszkańca", f"{num(row['energy'][0])} kWh"))
    if single and row.get("elev") is not None:
        L.append(("Wysokość n.p.m. (Wikidata)", f"{num(row['elev'])} m"))
    tr = []
    if row.get("buildings"):
        tr.append(f"budynki {num(row['buildings'])}")
    if row.get("stops"):
        tr.append(f"przystanki ZTM {num(row['stops'])}" + (f" ({row['lines']} linii)" if single and
                                                           row.get("lines") else ""))
    if row.get("stations"):
        tr.append(f"stacje kol. {row['stations']}")
    if tr:
        L.append(("W grze", "  ·  ".join(tr)))
    return L


class Button:
    def __init__(self, rect, text, key):
        self.rect = pygame.Rect(rect)
        self.text = text
        self.key = key

    def draw(self, screen, font, mouse, primary=False, enabled=True):
        hot = enabled and self.rect.collidepoint(mouse)
        if primary:
            bg = (210, 150, 50) if hot else (180, 124, 40)
        else:
            bg = (58, 66, 82) if hot else (44, 50, 64)
        if not enabled:
            bg = (40, 42, 50)
        pygame.draw.rect(screen, bg, self.rect, border_radius=6)
        t = font.render(self.text, True, TEXT if enabled else (100, 104, 114))
        screen.blit(t, t.get_rect(center=self.rect.center))


async def choose_cities(screen, clock, index, available, stats=None, assets=None,
                        title="Metropolia GZM - wybierz gminy", play_label="Graj  (Enter)"):
    """Zwraca listę identyfikatorów gmin albo None (wyjście z gry)."""
    sw, sh = screen.get_size()
    cities = index["cities"]
    order = list(cities)
    srows = (stats or {}).get("cities", {})
    vars_info = (stats or {}).get("vars", {})
    f_big = pygame.font.Font(None, 46)
    f_mid = pygame.font.Font(None, 24)
    f_small = pygame.font.Font(None, 19)
    f_list = pygame.font.Font(None, 17)
    f_card = pygame.font.Font(None, 17)
    f_tiny = pygame.font.Font(None, 15)

    def pop_of(c):
        r = srows.get(c, {}).get("pop")
        return r[0] if r else cities[c]["population"]

    def area_of(c):
        r = srows.get(c, {}).get("area")
        return r[0] if r else cities[c]["area_km2"]

    herbs = {}
    if assets:
        for c in order:
            p = os.path.join(assets, "cities", c, "herb.png")
            if srows.get(c, {}).get("herb") and os.path.exists(p):
                try:
                    img = pygame.image.load(p).convert_alpha()
                    k = 44 / max(img.get_width(), img.get_height())
                    herbs[c] = pygame.transform.smoothscale(
                        img, (max(1, int(img.get_width() * k)), max(1, int(img.get_height() * k))))
                except pygame.error:
                    pass

    last = _load_last() or ["czeladz"]
    selected = {c for c in last if c in available}
    if not selected and available:
        selected = {next(c for c in order if c in available)}

    # --- mapa: skala dopasowana do panelu (północ u góry)
    panel = pygame.Rect(20, 80, 740, sh - 100)
    xs = [p[0] for c in cities.values() for r in c["outline"] for p in r]
    ys = [p[1] for c in cities.values() for r in c["outline"] for p in r]
    gx0, gx1, gy0, gy1 = min(xs), max(xs), min(ys), max(ys)
    k = min((panel.w - 20) / (gx1 - gx0), (panel.h - 20) / (gy1 - gy0))
    ox = panel.x + (panel.w - (gx1 - gx0) * k) / 2
    oy = panel.y + (panel.h - (gy1 - gy0) * k) / 2

    def to_px(p):
        return (ox + (p[0] - gx0) * k, oy + (p[1] - gy0) * k)

    polys = {c: [[to_px(p) for p in r] for r in info["outline"]] for c, info in cities.items()}
    idmap = pygame.Surface(screen.get_size())     # trafienia myszą: kolor = numer gminy
    idmap.fill((0, 0, 0))
    for i, c in enumerate(order):
        for r in polys[c]:
            if len(r) >= 3:
                pygame.draw.polygon(idmap, (i + 1, 0, 0), r)
    centers = {}
    for c, rings in polys.items():
        big = max(rings, key=len)
        centers[c] = (sum(p[0] for p in big) / len(big), sum(p[1] for p in big) / len(big))

    # --- lista: trzy kolumny
    list_x, list_y = panel.right + 16, 80
    right_w = sw - list_x - 16
    col_w, row_h = right_w // 3, 19
    per_col = (len(order) + 2) // 3
    rows = {}
    for i, c in enumerate(order):
        col, row = divmod(i, per_col)
        rows[c] = pygame.Rect(list_x + col * col_w, list_y + row * row_h, col_w - 4, row_h - 1)
    by = list_y + per_col * row_h + 6
    bw = (right_w - 8) // 2
    b_all = Button((list_x, by, bw, 24), "Wszystkie (A)", "all")
    b_none = Button((list_x + bw + 8, by, bw, 24), "Wyczyść (C)", "none")
    b_play = Button((list_x, sh - 58, right_w, 40), play_label, "play")
    card = pygame.Rect(list_x, b_all.rect.bottom + 8, right_w, b_play.rect.y - 8 - (b_all.rect.bottom + 8))

    def city_at(pos):
        if not panel.collidepoint(pos):
            return None
        v = idmap.get_at(pos)[0]
        return order[v - 1] if v else None

    def toggle(c):
        if c not in available:
            return
        if c in selected:
            selected.discard(c)
        else:
            selected.add(c)

    def draw_card(hover):
        pygame.draw.rect(screen, CARD, card, border_radius=8)
        x, y = card.x + 10, card.y + 8
        warn = None
        if hover:
            row = dict(srows.get(hover, {}))
            row.setdefault("pop", [cities[hover]["population"], "szac."])
            row.setdefault("area", [cities[hover]["area_km2"], "OSM"])
            title = cities[hover]["title"]
            sub = row.get("kind", "gmina")
            if hover not in available:
                sub += "  ·  niedostępna w tej wersji"
            lines = card_lines(row, single=True)
            herb = herbs.get(hover)
        else:
            sel = [c for c in order if c in selected]
            if not sel:
                sel = list(order)
                title, sub = "Metropolia GZM", "41 gmin  ·  zaznacz gminy, aby zagrać"
            elif len(sel) == len(order):
                title, sub = "Metropolia GZM", f"wszystkie {len(sel)} gmin"
            elif len(sel) == 1:
                title, sub = cities[sel[0]]["title"], srows.get(sel[0], {}).get("kind", "gmina")
            else:
                title, sub = f"Wybrano {len(sel)} gmin", ", ".join(cities[c]["title"] for c in sel[:4]) + \
                    (" ..." if len(sel) > 4 else "")
            if len(sel) == 1:
                row = dict(srows.get(sel[0], {}))
            else:
                row = combine([srows[c] for c in sel if c in srows], vars_info) if srows else {}
            row.setdefault("pop", [sum(cities[c]["population"] for c in sel), "szac."])
            row.setdefault("area", [sum(cities[c]["area_km2"] for c in sel), "OSM"])
            lines = card_lines(row, single=len(sel) == 1)
            herb = herbs.get(sel[0]) if len(sel) == 1 else None
            if selected:
                infos = [cities[c] for c in order if c in selected]
                w = max(i["x"] + i["width"] for i in infos) - min(i["x"] for i in infos)
                h = max(i["y"] + i["height"] for i in infos) - min(i["y"] for i in infos)
                tiles = w * h
                warn = (f"mapa {w} x {h} pól (10 m) = {num(tiles / 1e6, 1)} mln", MUTED)
                if tiles > 12_000_000:
                    warn = (warn[0] + f"  ·  wczytywanie ok. {max(10, int(tiles / 4e6))} s, ok. "
                            f"{num(tiles * 22 / 1e9, 1)} GB RAM", (235, 160, 100))
                elif tiles > 3_000_000:
                    warn = (warn[0] + "  ·  duża mapa", (230, 180, 110))
            if len(sel) > 1 and srows:
                sub2 = "wskaźniki względne: średnia ważona"
            else:
                sub2 = None
        tx = x
        if herb is not None:
            screen.blit(herb, (x, y))
            tx = x + herb.get_width() + 10
        t = f_mid.render(title, True, GOLD)
        screen.blit(t, (tx, y + 2))
        t = f_tiny.render(sub, True, MUTED)
        screen.blit(t, (tx, y + 24))
        y += max(48 if herb is not None else 40, 40)
        if not hover and sub2:
            t = f_tiny.render(sub2, True, (120, 126, 140))
            screen.blit(t, (card.right - t.get_width() - 10, card.y + 10))
        lab_w = 196
        bottom = card.bottom - (22 if warn else 8)
        for lab, val in lines:
            if y + 15 > bottom:
                break
            screen.blit(f_card.render(lab, True, LABEL), (x, y))
            screen.blit(f_card.render(val, True, TEXT), (x + lab_w, y))
            y += 15
        if warn:
            t = f_tiny.render(warn[0], True, warn[1])
            screen.blit(t, (x, card.bottom - 18))

    while True:
        mouse = pygame.mouse.get_pos()
        hover = city_at(mouse)
        if hover is None:
            for c, r in rows.items():
                if r.collidepoint(mouse):
                    hover = c
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                return None
            if ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_ESCAPE:
                    return None
                if ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and selected:
                    ids = [c for c in order if c in selected]
                    _save_last(ids)
                    return ids
                if ev.key == pygame.K_a:
                    selected = set(available)
                if ev.key == pygame.K_c:
                    selected = set()
            if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                if b_play.rect.collidepoint(ev.pos) and selected:
                    ids = [c for c in order if c in selected]
                    _save_last(ids)
                    return ids
                if b_all.rect.collidepoint(ev.pos):
                    selected = set(available)
                elif b_none.rect.collidepoint(ev.pos):
                    selected = set()
                elif hover:
                    toggle(hover)

        screen.fill(BG)
        t = f_big.render(title, True, GOLD)
        screen.blit(t, (20, 22))
        t = f_small.render("Kliknij gminę na mapie lub na liście. Możesz wybrać jedną, kilka albo wszystkie.",
                           True, MUTED)
        screen.blit(t, (24, 58))

        # mapa
        pygame.draw.rect(screen, (30, 34, 42), panel, border_radius=8)
        for c in order:
            if c not in available:
                col = NA
            elif c in selected:
                col = SEL_HOT if c == hover else SEL
            else:
                col = OFF_HOT if c == hover else OFF
            for r in polys[c]:
                if len(r) >= 3:
                    pygame.draw.polygon(screen, col, r)
        for c in order:
            for r in polys[c]:
                if len(r) >= 3:
                    pygame.draw.lines(screen, (24, 26, 32), True, r, 1)
        for c in order:
            if pop_of(c) >= 40_000 or c == hover:
                col = (40, 30, 10) if c in selected else (225, 228, 235)
                t = f_tiny.render(cities[c]["title"], True, col)
                screen.blit(t, t.get_rect(center=centers[c]))
        if hover:
            tip = f"{cities[hover]['title']}  ·  {num(pop_of(hover))} mieszk.  ·  {num(area_of(hover), 1)} km²"
            if hover not in available:
                tip += "  ·  niedostępna w tej wersji"
            t = f_small.render(tip, True, TEXT)
            box = t.get_rect(topleft=(panel.x + 10, panel.bottom - 30)).inflate(12, 8)
            pygame.draw.rect(screen, (20, 22, 28), box, border_radius=4)
            screen.blit(t, t.get_rect(center=box.center))

        # lista
        for c in order:
            r = rows[c]
            ok = c in available
            on = c in selected
            if c == hover and ok:
                pygame.draw.rect(screen, (40, 46, 58), r, border_radius=3)
            cb = pygame.Rect(r.x + 3, r.y + 3, 12, 12)
            pygame.draw.rect(screen, SEL if on else (90, 96, 110), cb, 0 if on else 1, border_radius=2)
            if on:
                pygame.draw.lines(screen, (30, 24, 10), False,
                                  [(cb.x + 2, cb.y + 6), (cb.x + 5, cb.y + 9), (cb.x + 10, cb.y + 2)], 2)
            t = f_list.render(cities[c]["title"], True, TEXT if ok else (90, 94, 104))
            screen.blit(t, (r.x + 19, r.y + 3))
        b_all.draw(screen, f_small, mouse)
        b_none.draw(screen, f_small, mouse)
        draw_card(hover)
        b_play.draw(screen, f_mid, mouse, primary=True, enabled=bool(selected))
        years = (stats or {}).get("years")
        src = "Źródła: GUS BDL" + (f" {years[-1]}" if years else "") + \
            " · Wikidata · © OpenStreetMap (ODbL) · ZTM GZM · PKP PLK"
        t = f_tiny.render(src, True, (110, 116, 130))
        screen.blit(t, (list_x, sh - 14))
        pygame.display.flip()
        clock.tick(30)
        await asyncio.sleep(0)
