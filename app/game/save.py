"""Zapis i odczyt stanu gry.

Zapisywane są tylko kafelki zmienione przez gracza (zapis jest mały także dla całej
GZM). Każdy zestaw gmin ma własny zapis. W przeglądarce (pygbag / emscripten) -
localStorage, na komputerze - pliki JSON w katalogu ~/.simgzm.
"""
import base64
import json
import os
import sys

KEY = "simgzm_save_v3"
IS_WEB = sys.platform == "emscripten"


def _key(world):
    return f"{KEY}_{world.meta.get('region', 'map')}"


def _desktop_path(world):
    d = os.path.join(os.path.expanduser("~"), ".simgzm")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{world.meta.get('region', 'map')}.json")


def save(world, sim):
    data = json.dumps({
        "version": 3,
        "cities": world.meta.get("cities", []),
        "size": [world.w, world.h],
        "changes": base64.b64encode(world.dump_changes()).decode("ascii"),
        "removed": sorted(world.removed),
        "sim": sim.state(),
    })
    if IS_WEB:
        import platform  # moduł pygbag (window = obiekt JS)
        platform.window.localStorage.setItem(_key(world), data)
    else:
        with open(_desktop_path(world), "w", encoding="utf-8") as f:
            f.write(data)


def load(world, sim):
    if IS_WEB:
        import platform
        data = platform.window.localStorage.getItem(_key(world))
        if not data:
            return False
    else:
        p = _desktop_path(world)
        if not os.path.exists(p):
            return False
        with open(p, "r", encoding="utf-8") as f:
            data = f.read()
    obj = json.loads(str(data))
    if obj.get("version") != 3:
        raise ValueError("zapis ze starszej wersji gry")
    if obj.get("size") != [world.w, world.h]:
        raise ValueError("zapis nie pasuje do tej mapy (zmieniły się dane)")
    world.load_changes(base64.b64decode(obj["changes"]), obj.get("removed", []))
    sim.load_state(obj["sim"])
    return True
