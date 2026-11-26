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


def trim_transit(src, dst, box):
    """Zostawia tylko trasy przecinające prostokąt (globalne kafelki) - z nowymi indeksami."""
    data = json.loads(zlib.decompress(src.read_bytes()).decode("utf-8"))
    x0, y0, x1, y1 = (v * 10 for v in box)
    pad = 400
    keep, stop_map, pats = {}, {}, []
    stops = []
    for k, (r, flat, st) in enumerate(data["patterns"]):
        xs, ys = flat[0::2], flat[1::2]
        if max(xs) < x0 - pad or min(xs) > x1 + pad or max(ys) < y0 - pad or min(ys) > y1 + pad:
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
    infos = [index["cities"][c] for c in cities]
    box = (min(i["x"] for i in infos), min(i["y"] for i in infos),
           max(i["x"] + i["width"] for i in infos), max(i["y"] + i["height"] for i in infos))
    (STAGE / "assets" / "transit").mkdir()
    for name in ("bus.bin", "rail.bin"):
        src = APP / "assets" / "transit" / name
        if src.exists():
            n = trim_transit(src, STAGE / "assets" / "transit" / name, box)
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
