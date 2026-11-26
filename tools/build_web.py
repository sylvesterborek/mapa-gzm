"""Buduje wersję przeglądarkową (pygbag) z wybranym podzbiorem gmin.

Cała GZM jest za duża dla przeglądarki, więc do paczki trafiają tylko wybrane gminy
(menu pokazuje pozostałe jako niedostępne) i przycięte do nich rozkłady jazdy.

Użycie:   python tools/build_web.py [--mapa] [gmina ...]
          bez listy gmin: WEB_CITIES poniżej; --mapa - wersja bez gry (Mapa GZM)
Wynik:    app/build/web/ albo app/build/web_mapa/  (index.html, app.apk) - serwuj np. python -m http.server
"""
import json
import pathlib
import shutil
import subprocess
import sys
import zlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = ROOT / "app"
STAGE = ROOT / "data" / "web_stage" / "app"
WEB_CITIES = ["czeladz", "katowice", "sosnowiec", "bedzin", "siemianowice", "chorzow"]


CELL = 8   # komórka 80 m (jak w grze)


def city_cells(cities):
    """Komórki 8x8 kafelków (globalne) leżące w wybranych gminach, z zapasem jednej komórki."""
    cells = set()
    for c in cities:
        d = APP / "assets" / "cities" / c
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        w, h = meta["width"], meta["height"]
        ter = zlib.decompress((d / "map.bin").read_bytes())[:w * h]
        for y in range(0, h, 2):           # co drugi wiersz i kolumna wystarcza na komórki 8x8
            row = ter[y * w:(y + 1) * w]
            for x in range(0, w, 2):
                if row[x]:
                    cells.add(((meta["x"] + x) // CELL, (meta["y"] + y) // CELL))
    return {(cx + dx, cy + dy) for cx, cy in cells for dx in (-1, 0, 1) for dy in (-1, 0, 1)}


def trim_transit(src, dst, cells):
    """Zostawia tylko trasy przejeżdżające przez wybrane gminy - z nowymi indeksami."""
    data = json.loads(zlib.decompress(src.read_bytes()).decode("utf-8"))
    keep, stop_map, pats = {}, {}, []
    stops = []
    c10 = CELL * 10
    for k, (r, flat, st) in enumerate(data["patterns"]):
        if not any((flat[i] // c10, flat[i + 1] // c10) in cells for i in range(0, len(flat), 2)):
            continue
        new_st = []
        for s, d in st:
            if s >= 0:
                if s not in stop_map:
                    stop_map[s] = len(stops)
                    stops.append(data["stops"][s])
                s = stop_map[s]
            new_st.append([s, d])
        keep[k] = len(pats)
        pats.append([r, flat, new_st])
    trips = [[keep[t[0]], *t[1:]] for t in data["trips"] if t[0] in keep]   # z opisem kursu (pociągi)
    out = dict(data, stops=stops, patterns=pats, trips=trips)
    dst.write_bytes(zlib.compress(json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode(), 9))
    return len(trips)


def main():
    cities = [a for a in sys.argv[1:] if not a.startswith("--")] or WEB_CITIES
    index = json.loads((APP / "assets" / "cities" / "index.json").read_text(encoding="utf-8"))
    for c in cities:
        if c not in index["cities"]:
            sys.exit(f"Brak gminy {c} w app/assets/cities/index.json")
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    viewer = "--mapa" in sys.argv
    shutil.copy2(APP / "main.py", STAGE / "main.py")
    shutil.copy2(APP / "mapa.py", STAGE / "mapa.py")
    if viewer:      # pygbag uruchamia main.py - tryb mapy wybiera plik mode.txt
        (STAGE / "mode.txt").write_text("viewer", encoding="utf-8")
    shutil.copytree(APP / "game", STAGE / "game", ignore=shutil.ignore_patterns("__pycache__"))
    (STAGE / "assets" / "cities").mkdir(parents=True)
    shutil.copy2(APP / "assets" / "cities" / "index.json", STAGE / "assets" / "cities" / "index.json")
    if (APP / "assets" / "cities" / "stats.json").exists():      # dane GUS do menu (herby są w katalogach gmin)
        shutil.copy2(APP / "assets" / "cities" / "stats.json", STAGE / "assets" / "cities" / "stats.json")
    size = 0
    for c in cities:
        shutil.copytree(APP / "assets" / "cities" / c, STAGE / "assets" / "cities" / c)
        size += sum(f.stat().st_size for f in (STAGE / "assets" / "cities" / c).iterdir())
    cells = city_cells(cities)
    (STAGE / "assets" / "transit").mkdir()
    for name in ("bus.bin", "rail.bin"):
        src = APP / "assets" / "transit" / name
        if src.exists():
            n = trim_transit(src, STAGE / "assets" / "transit" / name, cells)
            size += (STAGE / "assets" / "transit" / name).stat().st_size
            print(f"{name}: {n} kursów")
    print(f"Gminy: {', '.join(cities)}; dane {size / 1e6:.1f} MB")
    subprocess.run([sys.executable, "-m", "pygbag", "--build", "--title", "Mapa GZM" if viewer else "SimGZM",
                    str(STAGE)], check=True)
    out = APP / "build" / ("web_mapa" if viewer else "web")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(STAGE / "build" / "web", out)
    print(f"Gotowe: {out}  (np. cd app/build/{out.name} && python -m http.server 8000)")


if __name__ == "__main__":
    main()
