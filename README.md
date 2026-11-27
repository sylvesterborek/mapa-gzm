# SimGZM

Gra miejska w stylu SimCity na prawdziwych danych OpenStreetMap dla 41 gmin
**Górnośląsko-Zagłębiowskiej Metropolii**. Na starcie wybierasz na mapie
metropolii jedną gminę, kilka (np. Katowice + Czeladź + Sosnowiec) albo
wszystkie naraz. Karta obok mapy pokazuje dane GUS o gminie pod kursorem albo o
zaznaczonym zestawie (sumy i średnie ważone), z herbem gminy. Napisana w Pythonie i Pygame (pygame-ce). Działa na komputerze,
a w przeglądarce dzięki [pygbag](https://pygame-web.github.io/) (WebAssembly),
gdzie dostępny jest mniejszy zestaw gmin.

Grafika jest wektorowa i rzutowana izometrycznie. Budynki z OSM rysowane są
według prawdziwych obrysów i liczby kondygnacji, z paskami okien i dachami
kopertowymi. Drogi, tory i rzeki biegną gładko, a parki, lasy i pola mają
prawdziwe granice i drzewa. Przy ważnych obiektach są znaczniki „i” z nazwą.

Po mapie jeżdżą autobusy, tramwaje i trolejbusy według prawdziwego rozkładu
ZTM GZM (GTFS) oraz pociągi według rozkładu PKP PLK (Koleje Śląskie, PolRegio,
PKP Intercity, Leo Express). Pociąg składa się z wagonów, a ich liczba zależy od
kategorii. Po najechaniu na przystanek lub stację widać najbliższe odjazdy, a po najechaniu
na pociąg jego relację, np. „IC 3120/1 Karłowicz: Kraków Główny – Warszawa Wschodnia”.
Obok daty jest zegar dobowy (np. „śr. 07:30”), który wybiera rozkład: dzień
roboczy, sobota lub niedziela.

Pod spodem gra działa na siatce kafelków 10 m × 10 m wspólnej dla całej
metropolii (ok. 2500 km²). Siatka służy symulacji, strefom i budowie. To, co
zmieni gracz (strefy, nowe drogi, wyrosłe budynki, wyburzenia), rysowane jest
kafelkami. Zaczynasz od obecnych miast i rozwijasz je dalej.

**Zagraj w przeglądarce:** https://sylvesterborek.github.io/mapa-gzm/ (Czeladź i Katowice;
Mapa GZM bez gry oraz gra SimGZM). Wszystkie 41 gmin działają w wersji na komputer.

## Uruchomienie

```bash
pip install -r requirements.txt

# na komputerze (okno Pygame): dowolny zestaw gmin, także cała GZM
python app/main.py

# wersja przeglądarkowa z wybranymi gminami -> app/build/web/
python tools/build_web.py                       # domyślny zestaw (WEB_CITIES w skrypcie)
python tools/build_web.py katowice czeladz      # albo własny
cd app/build/web && python -m http.server 8000  # http://localhost:8000
```

Cała metropolia to ok. 44 mln pól. Na komputerze wczytuje się ją kilkadziesiąt
sekund i potrzebuje kilku GB RAM, a menu pokazuje szacunek przed startem.
Geometria budynków doczytywana jest sektorami (128 × 128 pól) dopiero wtedy,
gdy kamera do nich dojedzie.

## Strona w internecie (GitHub Pages)

Folder `docs/` to strona publikowana przez GitHub Pages: `docs/index.html` (strona startowa),
`docs/mapa/` (Mapa GZM) i `docs/gra/` (SimGZM). Po zmianach w grze:

```bash
python tools/build_web.py czeladz katowice          # -> app/build/web/, skopiuj do docs/gra/
python tools/build_web.py --mapa czeladz katowice   # -> app/build/web_mapa/, skopiuj do docs/mapa/
```

Kopiowane są pliki `index.html`, `app.tar.gz` i `favicon.png`. Loader pygbag poza itch.io pobiera
`app.tar.gz` (nie `app.apk`) – bez niego strona zatrzymuje się po wczytaniu Pythona.

## Wersja bez gry: Mapa GZM

Ten sam program ma drugi tryb: samą mapę, bez rozgrywki. Nie ma w nim buldożera, stref,
budowania, budżetu, podatków ani zapisu gry. Zostaje oglądanie prawdziwych miast:
budynki, drogi, obrót widoku, zoom, autobusy, tramwaje i pociągi według rozkładu, odjazdy
z przystanków i stacji, relacje pociągów, znaczniki „i” oraz dane GUS o gminach (w menu i po
najechaniu na mapę).

```bash
python app/mapa.py                         # albo: python app/main.py --mapa
python tools/build_web.py --mapa           # wersja przeglądarkowa -> app/build/web_mapa/
```

Sterowanie: przeciąganie myszą (dowolny przycisk) przesuwa mapę, kółko zmienia zoom, `,` i `.`
obracają widok, Spacja to pauza rozkładu, `+` i `−` zmieniają tempo, H otwiera pomoc, F2 wraca
do wyboru gmin, a Esc zamyka program.

**Śledzenie pojazdu:** kliknij autobus, tramwaj albo pociąg – kamera jedzie za nim, a jego trasa
świeci na mapie i na minimapie (przejechany odcinek i minięte przystanki są przygaszone). Przesunięcie
mapy, klik w puste miejsce albo Esc kończy śledzenie.

## Przygotowanie danych

Lista gmin (TERYT, liczba mieszkańców, ulica startowa) jest w `tools/regions.py`.
Każda gmina jest przygotowana osobno we wspólnej siatce GZM, a gra skleja
wybrane gminy przy starcie. Nie trzeba więc przygotowywać żadnych kombinacji.

```bash
python tools/extract_osm.py             # plik Geofabrik (śląskie, ok. 190 MB) -> data/raw/<gmina>/ (ok. 8 min)
python tools/rasterize.py --jobs=2      # -> app/assets/cities/<gmina>/{map,vec}.bin, meta.json, index.json
python tools/rasterize.py katowice      # albo pojedyncze gminy
python tools/fetch_gtfs.py              # rozkład ZTM GZM -> app/assets/transit/bus.bin
python tools/fetch_rail.py              # pociągi PKP PLK -> app/assets/transit/rail.bin
python tools/fetch_stats.py             # dane GUS BDL + Wikidata do menu -> app/assets/cities/stats.json, herby
```

`--download` w `extract_osm.py` wymusza pobranie świeżego pliku z Geofabrik.
Rozkłady trzeba odświeżać po zmianie rozkładu jazdy: plik pociągów obejmuje ok. miesiąc,
a ZTM publikuje pliki na kolejne dni. Stary skrypt `tools/fetch_osm.py` (Overpass API)
nadal działa dla pojedynczej gminy.

## Sterowanie

| | |
|---|---|
| menu | klik na gminie (mapa lub lista), A - wszystkie, C - wyczyść, Enter - graj |
| LPM | użyj narzędzia (przeciągnij: obszar / droga w kształcie L) |
| PPM / środkowy przycisk | przesuwanie mapy |
| kółko, PageUp/PageDown | zoom (5 poziomów) |
| , / . (Ctrl+Q / Ctrl+E) | obrót widoku o 90° (4 kierunki; także przyciski nad minimapą) |
| WSAD / strzałki | przesuwanie |
| Q, 1–0, B | narzędzia: info, buldożer, droga, strefy R/C/I, park, szkoła, przychodnia, policja, straż, przystanek |
| Spacja, + / − | pauza, tempo: 6 stopni, zegar od ×1 (czas rzeczywisty) do ×120, tydzień ekonomii co 20 s … 0,2 s |
| [ ] | podatek |
| O | nakładka: zadowolenie, zanieczyszczenie, zasięg usług |
| F5 / F9 | zapis / wczytanie, osobno dla każdego zestawu gmin (`~/.simgzm/`, w przeglądarce localStorage) |
| F2 | powrót do wyboru gmin |
| H | pomoc |

## Jak działa symulacja

- 1 krok to 1 tydzień. Strefy R/C/I zabudowują się, gdy jest popyt (wskaźnik RCI
  w prawym górnym rogu), droga w promieniu 3 pól i odpowiednie zadowolenie.
- Popyt: mieszkańcy potrzebują miejsc pracy (C, I, usługi publiczne), a handel
  i przemysł potrzebują mieszkańców. Wysokie podatki obniżają popyt.
- Zadowolenie liczone jest na komórkach 80 × 80 m. Rośnie przy zasięgu szkół,
  ochrony zdrowia, policji, straży, komunikacji i przy zieleni, a spada przy
  zanieczyszczeniu z przemysłu i wysokich podatkach.
- Budynki z OSM są „historyczne”: nie zmieniają się same. Rośnie i podupada
  tylko zabudowa na strefach wyznaczonych przez gracza. Buldożer usuwa budynek
  OSM w całości.
- Przystanki i stacje (prawdziwe i postawione przez gracza) dają zasięg komunikacji
  ok. 400 m. Przystanek gracza można postawić tylko przy trasie istniejącej linii
  autobusowej lub tramwajowej.
- Liczba mieszkańców wybranych gmin (dane GUS, zaokrąglone) kalibruje symulację
  na podstawie sumy kondygnacji budynków mieszkalnych. Kasa startowa jest
  proporcjonalna do liczby mieszkańców.

## Struktura

```
tools/regions.py       41 gmin GZM (TERYT, liczba mieszkańców, ulica startowa)
tools/extract_osm.py   wycięcie danych gmin z pliku Geofabrik (pyosmium)
tools/fetch_osm.py     pobranie danych jednej gminy z Overpass API (alternatywa)
tools/rasterize.py     OSM -> siatka kafelków GZM + wektory w sektorach (shapely, pyproj, PIL)
tools/fetch_gtfs.py    rozkład GTFS ZTM GZM w siatce GZM
tools/fetch_rail.py    rozkład pociągów (GTFS PKP PLK) w siatce GZM
tools/build_web.py     wersja przeglądarkowa z podzbiorem gmin
app/main.py            pętla gry (asyncio, wymagane przez pygbag)
app/game/menu.py       wybór gmin (mapa metropolii + lista + karta danych GUS)
app/game/viewer.py     wersja bez gry (Mapa GZM): pętla, pasek z zegarem, panel informacji
app/game/overlays.py   rysowanie wspólne: pojazdy, przystanki, stacje, znaczniki, dymki
app/mapa.py            uruchamianie wersji bez gry
app/game/world.py      sklejanie gmin, warstwy mapy, sektory wektorów, liczniki
app/game/tiles.py      typy kafelków, kolory
app/game/iso.py        kamera izometryczna
app/game/renderer.py   rysowanie w chunkach z cache (podłoże + bryły), minimapa
app/game/vector_draw.py budynki, drogi, tereny, pojazdy i drzewa z geometrii OSM
app/game/sprites.py    proceduralna grafika izometryczna
app/game/simulation.py popyt, wzrost, budżet, zasięg usług
app/game/transit.py    rozkłady jazdy, zegar dobowy, pozycje pojazdów
app/game/tools_ui.py   narzędzia gracza
app/game/hud.py        interfejs
app/game/save.py       zapis gry (tylko zmienione pola)
```

## Licencja

Kod programu: licencja MIT – zobacz [LICENSE](LICENSE). Dane mają własne licencje, opisane poniżej.

## Licencja danych

Dane mapy © OpenStreetMap contributors, licencja
[ODbL](https://www.openstreetmap.org/copyright), wyciąg z
[Geofabrik](https://download.geofabrik.de/europe/poland/slaskie.html). Atrybucja jest widoczna w grze.

Rozkład jazdy: Zarząd Transportu Metropolitalnego GZM,
[otwartedane.metropoliagzm.pl](https://otwartedane.metropoliagzm.pl/), licencja CC BY.

Rozkład pociągów: PKP Polskie Linie Kolejowe S.A.
([warunki ponownego wykorzystywania](https://bip.plk-sa.pl/ponowne-wykorzystywanie)),
plik GTFS opracowany przez Mikołaja Kuranowskiego ([mkuran.pl/gtfs](https://mkuran.pl/gtfs/)).

Dane o gminach w menu (ludność, powierzchnia, struktura wieku, urodzenia i zgony, migracje,
dochody gminy, firmy, mieszkania, lesistość, drogi rowerowe, przedszkola, zużycie prądu):
Główny Urząd Statystyczny, [Bank Danych Lokalnych](https://bdl.stat.gov.pl/) (API BDL).
Wysokość n.p.m. i herby gmin: [Wikidata](https://www.wikidata.org/) /
[Wikimedia Commons](https://commons.wikimedia.org/) (herby jako urzędowe symbole nie podlegają
prawu autorskiemu). Liczba mieszkańców z GUS kalibruje też symulację.
