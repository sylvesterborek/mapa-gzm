"""Gminy Górnośląsko-Zagłębiowskiej Metropolii (41) - identyfikator, nazwa, kod TERYT (TERC).

Liczba mieszkańców: przybliżone wartości zapasowe. Gra używa danych GUS z Banku Danych
Lokalnych (tools/fetch_stats.py -> app/assets/cities/stats.json), gdy są dostępne. Punkt startowy kamery: ulica `start_street` (pierwsza pasująca
w granicach gminy), w razie braku - środek gminy.
"""

GZM = [
    # id,              nazwa,                  TERC,      mieszkańcy, ulica startowa
    ("katowice",       "Katowice",             "2469011", 282_000, "Rynek"),
    ("sosnowiec",      "Sosnowiec",            "2475011", 190_000, "Plac Stulecia"),
    ("gliwice",        "Gliwice",              "2466011", 172_000, "Rynek"),
    ("bytom",          "Bytom",                "2462011", 158_000, "Rynek"),
    ("zabrze",         "Zabrze",               "2478011", 153_000, "Wolności"),
    ("ruda_slaska",    "Ruda Śląska",          "2472011", 133_000, "Plac Jana Pawła II"),
    ("tychy",          "Tychy",                "2477011", 125_000, "Plac Baczyńskiego"),
    ("dabrowa",        "Dąbrowa Górnicza",     "2465011", 115_000, "Plac Wolności"),
    ("chorzow",        "Chorzów",              "2463011", 103_000, "Rynek"),
    ("myslowice",      "Mysłowice",            "2470011", 74_000, "Rynek"),
    ("siemianowice",   "Siemianowice Śląskie", "2474011", 64_000, "Jana Pawła II"),
    ("tarnowskie",     "Tarnowskie Góry",      "2413041", 61_000, "Rynek"),
    ("piekary",        "Piekary Śląskie",      "2471011", 54_000, "Bytomska"),
    ("bedzin",         "Będzin",               "2401011", 54_000, "Plac Kazimierza Wielkiego"),
    ("swietochlowice", "Świętochłowice",       "2476011", 49_000, "Katowicka"),
    ("mikolow",        "Mikołów",              "2408021", 41_000, "Rynek"),
    ("knurow",         "Knurów",               "2405011", 37_000, "Plac Niepodległości"),
    ("czeladz",        "Czeladź",              "2401021", 30_500, "Rynek"),
    ("laziska",        "Łaziska Górne",        "2408011", 22_000, "Ogrodowa"),
    ("bierun",         "Bieruń",               "2414011", 19_500, "Rynek"),
    ("pyskowice",      "Pyskowice",            "2405021", 18_300, "Rynek"),
    ("ledziny",        "Lędziny",              "2414031", 16_800, "Lędzińska"),
    ("radzionkow",     "Radzionków",           "2413031", 16_800, "Rynek"),
    ("zbroslawice",    "Zbrosławice",          "2413092", 16_400, "Wolności"),
    ("swierklaniec",   "Świerklaniec",         "2413072", 12_500, "Młyńska"),
    ("siewierz",       "Siewierz",             "2401073", 12_400, "Rynek"),
    ("gieraltowice",   "Gierałtowice",         "2405032", 12_300, "Ks. Roboty"),
    ("psary",          "Psary",                "2401062", 12_200, "Malinowicka"),
    ("pilchowice",     "Pilchowice",           "2405042", 12_200, "Damrota"),
    ("bobrowniki",     "Bobrowniki",           "2401042", 12_100, "Gminna"),
    ("rudziniec",      "Rudziniec",            "2405052", 10_700, "Gliwicka"),
    ("imielin",        "Imielin",              "2414021", 9_400, "Imielińska"),
    ("sosnicowice",    "Sośnicowice",          "2405063", 8_900, "Rynek"),
    ("wojkowice",      "Wojkowice",            "2401031", 8_800, "Jana III Sobieskiego"),
    ("wyry",           "Wyry",                 "2408052", 8_700, "Główna"),
    ("bojszowy",       "Bojszowy",             "2414042", 8_100, "Gaikowa"),
    ("mierzecice",     "Mierzęcice",           "2401052", 7_600, "Wolności"),
    ("slawkow",        "Sławków",              "2401081", 6_900, "Rynek"),
    ("chelm",          "Chełm Śląski",         "2414052", 6_500, "Kościelna"),
    ("ozarowice",      "Ożarowice",            "2413062", 5_800, "Jana Pawła II"),
    ("kobior",         "Kobiór",               "2410022", 5_000, "Centralna"),
]

CITIES = {cid: {"name": name, "terc": terc, "population": pop, "start_street": street}
          for cid, name, terc, pop, street in GZM}
ORDER = [c[0] for c in GZM]
