"""Typy kafelków mapy. Wspólne dla narzędzi (rasteryzacja OSM) i gry.

Każdy kafelek to 10 m x 10 m terenu. Warstwy mapy:
  terrain  - uint8, typ kafelka (stałe poniżej)
  height   - uint8, bity 0-5 = liczba kondygnacji, bit 7 = budynek z OSM
             (historyczny: nie rośnie i nie podupada w symulacji)
  names    - uint16, indeks nazwy w meta["names"] (0 = brak)
"""

OUT = 0          # poza granicą gminy
EMPTY = 1        # teren miejski / wolna działka
GRASS = 2        # łąka, trawnik
FOREST = 3
PARK = 4
WATER = 5
ROAD = 6
ROAD_MAJOR = 7
RAIL = 8
PLAZA = 9        # deptak, rynek
ZONE_R = 10      # strefa mieszkaniowa (pusta)
ZONE_C = 11      # strefa usługowa (pusta)
ZONE_I = 12      # strefa przemysłowa (pusta)
BLD_R = 13
BLD_C = 14
BLD_I = 15
SCHOOL = 16
HEALTH = 17
POLICE = 18
FIRE = 19
CHURCH = 20
OUTBUILDING = 21  # garaże, komórki
FARMLAND = 22     # pola, ogródki działkowe
BROWNFIELD = 23   # tereny poprzemysłowe, budowy
CEMETERY = 24
PARKING = 25
SPORT = 26
CIVIC = 27        # urząd, biblioteka, dom kultury
POWER = 28
STOP = 29         # przystanek postawiony przez gracza

COUNT = 30

LEVEL_MASK = 0x3F
HISTORIC = 0x80

NAMES_PL = {
    OUT: "Poza miastem",
    EMPTY: "Teren miejski",
    GRASS: "Łąka",
    FOREST: "Las",
    PARK: "Park",
    WATER: "Woda",
    ROAD: "Droga",
    ROAD_MAJOR: "Droga główna",
    RAIL: "Tory",
    PLAZA: "Deptak / plac",
    ZONE_R: "Strefa mieszkaniowa",
    ZONE_C: "Strefa usługowa",
    ZONE_I: "Strefa przemysłowa",
    BLD_R: "Budynek mieszkalny",
    BLD_C: "Handel i usługi",
    BLD_I: "Przemysł",
    SCHOOL: "Szkoła",
    HEALTH: "Ochrona zdrowia",
    POLICE: "Policja",
    FIRE: "Straż pożarna",
    CHURCH: "Kościół",
    OUTBUILDING: "Garaże / komórki",
    FARMLAND: "Pola / działki",
    BROWNFIELD: "Teren poprzemysłowy",
    CEMETERY: "Cmentarz",
    PARKING: "Parking",
    SPORT: "Obiekt sportowy",
    CIVIC: "Budynek publiczny",
    POWER: "Energetyka",
    STOP: "Przystanek",
}

# Kolory bazowe (widok z góry / minimapa / podłoże kafelka iso)
COLORS = {
    OUT: (28, 32, 38),
    EMPTY: (168, 176, 140),
    GRASS: (124, 170, 92),
    FOREST: (54, 112, 58),
    PARK: (98, 180, 90),
    WATER: (64, 128, 196),
    ROAD: (96, 98, 104),
    ROAD_MAJOR: (74, 76, 82),
    RAIL: (118, 96, 80),
    PLAZA: (196, 184, 160),
    ZONE_R: (150, 206, 130),
    ZONE_C: (130, 170, 220),
    ZONE_I: (222, 200, 110),
    BLD_R: (214, 150, 120),
    BLD_C: (110, 150, 210),
    BLD_I: (196, 170, 90),
    SCHOOL: (230, 190, 70),
    HEALTH: (235, 235, 240),
    POLICE: (70, 90, 170),
    FIRE: (200, 60, 50),
    CHURCH: (200, 190, 175),
    OUTBUILDING: (150, 140, 130),
    FARMLAND: (190, 186, 110),
    BROWNFIELD: (150, 138, 116),
    CEMETERY: (120, 140, 110),
    PARKING: (140, 140, 146),
    SPORT: (90, 160, 90),
    CIVIC: (220, 200, 160),
    POWER: (160, 160, 60),
    STOP: (70, 110, 200),
}

BUILDINGS = {BLD_R, BLD_C, BLD_I, SCHOOL, HEALTH, POLICE, FIRE, CHURCH,
             OUTBUILDING, CIVIC, POWER}
ROADS = {ROAD, ROAD_MAJOR, PLAZA, PARKING}
ZONES = {ZONE_R: "R", ZONE_C: "C", ZONE_I: "I"}
ZONE_BUILDING = {ZONE_R: BLD_R, ZONE_C: BLD_C, ZONE_I: BLD_I}
BUILDING_ZONE = {v: k for k, v in ZONE_BUILDING.items()}
# Na tych kafelkach można wyznaczać strefy bez wyburzania
ZONEABLE = {EMPTY, GRASS, FARMLAND, BROWNFIELD, ZONE_R, ZONE_C, ZONE_I}
GREEN = {GRASS, FOREST, PARK, CEMETERY, SPORT, FARMLAND}
SERVICES = {SCHOOL: "school", HEALTH: "health", POLICE: "police", FIRE: "fire",
            STOP: "transit"}
