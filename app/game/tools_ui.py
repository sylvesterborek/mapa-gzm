"""Narzędzia gracza: buldożer, drogi, strefy, park, usługi publiczne."""
from . import tiles as T

MAX_AREA = 80  # maks. bok zaznaczenia w kafelkach


class Tool:
    def __init__(self, key, name, hotkey, color, kind, cost, tile=None, size=1, levels=0):
        self.key = key
        self.name = name
        self.hotkey = hotkey
        self.color = color
        self.kind = kind      # inspect | rect | line | place
        self.cost = cost
        self.tile = tile
        self.size = size
        self.levels = levels


TOOLS = [
    Tool("inspect", "Informacja", "Q", (200, 200, 210), "inspect", 0),
    Tool("bulldoze", "Buldożer", "1", (200, 120, 60), "rect", 30),
    Tool("road", "Droga", "2", T.COLORS[T.ROAD], "line", 120, T.ROAD),
    Tool("zone_r", "Strefa mieszkaniowa (R)", "3", T.COLORS[T.ZONE_R], "rect", 20, T.ZONE_R),
    Tool("zone_c", "Strefa usługowa (C)", "4", T.COLORS[T.ZONE_C], "rect", 20, T.ZONE_C),
    Tool("zone_i", "Strefa przemysłowa (I)", "5", T.COLORS[T.ZONE_I], "rect", 20, T.ZONE_I),
    Tool("park", "Park", "6", T.COLORS[T.PARK], "rect", 200, T.PARK),
    Tool("school", "Szkoła (3x3)", "7", T.COLORS[T.SCHOOL], "place", 30_000, T.SCHOOL, 3, 3),
    Tool("health", "Przychodnia (3x3)", "8", T.COLORS[T.HEALTH], "place", 40_000, T.HEALTH, 3, 4),
    Tool("police", "Komisariat (2x2)", "9", T.COLORS[T.POLICE], "place", 25_000, T.POLICE, 2, 2),
    Tool("fire", "Straż pożarna (2x2)", "0", T.COLORS[T.FIRE], "place", 25_000, T.FIRE, 2, 2),
    Tool("stop", "Przystanek (przy trasie linii)", "B", T.COLORS[T.STOP], "place", 2_000, T.STOP, 1, 0),
]
BY_HOTKEY = {t.hotkey.lower(): t for t in TOOLS}

BULLDOZE_BUILDING = 70   # dopłata za wyburzenie budynku
BRIDGE_FACTOR = 6        # droga na wodzie
FOREST_EXTRA = 40


def rect_tiles(x0, y0, x1, y1):
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    x1 = min(x1, x0 + MAX_AREA - 1)
    y1 = min(y1, y0 + MAX_AREA - 1)
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            yield x, y


def line_tiles(x0, y0, x1, y1):
    """Ścieżka w kształcie litery L: najpierw wzdłuż x, potem y."""
    step = 1 if x1 >= x0 else -1
    for x in range(x0, x1 + step, step):
        yield x, y0
    step = 1 if y1 >= y0 else -1
    for y in range(y0 + step, y1 + step, step) if y1 != y0 else ():
        yield x1, y


def place_tiles(x, y, size):
    o = size // 2
    for yy in range(y - o, y - o + size):
        for xx in range(x - o, x - o + size):
            yield xx, yy


def plan(world, tool, start, end):
    """Zwraca listę zmian [(x, y, tile, levels)] oraz koszt. Bez skutków ubocznych."""
    changes = []
    cost = 0
    if tool.kind == "rect":
        tiles = rect_tiles(*start, *end)
    elif tool.kind == "line":
        tiles = line_tiles(*start, *end)
    elif tool.kind == "place":
        tiles = list(place_tiles(*end, tool.size))
        ok = all(world.inside(x, y) and world.get(x, y) in T.ZONEABLE for x, y in tiles)
        if not ok:
            return [], 0, "Tu nie można budować: potrzebny wolny teren"
        if not any(world.has_road_access(x, y, 2) for x, y in tiles):
            return [], 0, "Budynek musi stać przy drodze"
        if tool.tile == T.STOP:
            if not any(world.near_route(x, y) for x, y in tiles):
                return [], 0, "Żadna linia tu nie przejeżdża"
        return [(x, y, tool.tile, tool.levels) for x, y in tiles], tool.cost, None
    else:
        return [], 0, None

    for x, y in tiles:
        if not world.inside(x, y):
            continue
        t = world.get(x, y)
        if t == T.OUT:
            continue
        if tool.key == "bulldoze":
            if t in (T.EMPTY, T.GRASS, T.WATER):
                continue
            c = tool.cost + (BULLDOZE_BUILDING if t in T.BUILDINGS else 0)
            new = T.GRASS if t in (T.FOREST, T.PARK) else T.EMPTY
            changes.append((x, y, new, 0))
            cost += c
        elif tool.key == "road":
            if t in (T.ROAD, T.ROAD_MAJOR):
                continue
            if t in T.BUILDINGS or t in (T.RAIL, T.CEMETERY):
                continue
            c = tool.cost
            if t == T.WATER:
                c *= BRIDGE_FACTOR
            elif t == T.FOREST:
                c += FOREST_EXTRA
            changes.append((x, y, T.ROAD, 0))
            cost += c
        elif tool.tile in T.ZONES:
            if t == tool.tile or t not in T.ZONEABLE:
                continue
            changes.append((x, y, tool.tile, 0))
            cost += tool.cost
        elif tool.key == "park":
            if t not in T.ZONEABLE:
                continue
            changes.append((x, y, T.PARK, 0))
            cost += tool.cost
    return changes, cost, None


def apply(world, sim, tool, start, end):
    changes, cost, err = plan(world, tool, start, end)
    if err:
        sim.message(err)
        return False
    if not changes:
        return False
    if cost > sim.money:
        sim.message(f"Brak środków: potrzeba {cost:,} zł".replace(",", " "))
        return False
    for x, y, tile, lv in changes:
        bid = world.building_id(x, y) if tool.key == "bulldoze" else 0
        world.set(x, y, tile, lv)
        if bid:  # budynek z OSM znika w całości
            world.remove_building(bid, x, y)
    sim.money -= cost
    return True
