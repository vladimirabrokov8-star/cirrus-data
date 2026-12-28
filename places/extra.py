#!/usr/bin/env python3
"""More places for island and sea routes of Seat 14A (3D map and stories).

Natural Earth, the main list, has few towns on islands: Palawan has one. This
adds, from Wikidata (CC0), places that have a photo and an English Wikipedia
article:
  - towns of 10 000+ people in island and archipelago countries;
  - islands of 20 km² and more anywhere.
Writes places_extra.json: [lat, lon, size, en, ru, iso, qid, 3, {"kind", "island"}],
size = population for towns, area in km² x 1000 for islands (the server ranks
both the same way). Usage: extra.py <out_dir>
"""
import json, os, sys, time, urllib.parse, urllib.request

OUT = sys.argv[1]
UA = {"User-Agent": "Seat14A-build/1.0 (https://github.com/vladimirabrokov8-star/cirrus-data; seat14a.dev@gmail.com)",
      "Accept": "application/sparql-results+json"}
# island and archipelago countries, and countries with big islands
ISLAND_ISO = ("PH ID JP MY TW KR LK MV MU SC KM MG CV ST GQ NZ FJ PG SB VU NC PF WS TO KI FM MH PW NR TV CK "
              "CU DO HT JM BS PR TT BB LC VC GD AG KN DM KY TC VG VI AW CW BQ BM "
              "GR IT ES PT HR MT CY GB IE IS NO DK FO GL EE FI SE AX TL BN SG").split()


def sparql(q, tries=5):
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": q, "format": "json"})
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
                return json.load(r)["results"]["bindings"]
        except Exception as e:  # noqa: BLE001
            print("retry", i, e, flush=True)
            time.sleep(10 * (i + 1))
    print("FAILED", q[:200], flush=True)
    return []


def country_q(iso):
    b = sparql(f'SELECT ?c WHERE {{ ?c wdt:P297 "{iso}" }}')
    return b[0]["c"]["value"].rsplit("/", 1)[1] if b else None


def rows(bindings, kind, iso_of=None):
    out = []
    for b in bindings:
        try:
            q = b["item"]["value"].rsplit("/", 1)[1]
            lat, lon = float(b["lat"]["value"]), float(b["lon"]["value"])
            en = b["en"]["value"]
            ru = b.get("ru", {}).get("value", "")
            iso = iso_of or b.get("iso", {}).get("value", "")
            size = float(b["size"]["value"])
            size = int(size) if kind == "city" else int(size / 1e6 * 1000)  # m² → km² x 1000
            out.append([round(lat, 4), round(lon, 4), size, en, ru, iso, q, 3,
                        {"kind": "city" if kind == "city" else "sight", "island": kind == "island"}])
        except (KeyError, ValueError):
            continue
    return out


TOWNS = """
SELECT ?item ?lat ?lon ?size ?en ?ru WHERE {{
  ?item wdt:P17 wd:{c}; wdt:P1082 ?size; wdt:P18 ?img; p:P625/psv:P625 ?co.
  FILTER(?size >= 10000)
  ?item wdt:P31/wdt:P279* wd:Q486972.
  ?co wikibase:geoLatitude ?lat; wikibase:geoLongitude ?lon.
  ?a schema:about ?item; schema:isPartOf <https://en.wikipedia.org/>; schema:name ?en.
  OPTIONAL {{ ?item rdfs:label ?ru FILTER(lang(?ru) = "ru") }}
}}"""
ISLANDS = """
SELECT ?item ?lat ?lon ?size ?en ?ru ?iso WHERE {{
  ?item wdt:P31/wdt:P279* wd:Q23442; p:P2046/psn:P2046/wikibase:quantityAmount ?size; wdt:P18 ?img; p:P625/psv:P625 ?co.
  FILTER(?size >= 2.0e7 && ?size < 2.0e12)
  ?co wikibase:geoLatitude ?lat; wikibase:geoLongitude ?lon.
  FILTER(?lat >= {la0} && ?lat < {la1})
  ?a schema:about ?item; schema:isPartOf <https://en.wikipedia.org/>; schema:name ?en.
  OPTIONAL {{ ?item rdfs:label ?ru FILTER(lang(?ru) = "ru") }}
  OPTIONAL {{ ?item wdt:P17/wdt:P297 ?iso }}
}}"""

out, seen = [], set()


def add(rs):
    for r in rs:
        if r[6] in seen:
            continue
        seen.add(r[6])
        out.append(r)


for iso in ISLAND_ISO:
    c = country_q(iso)
    if not c:
        print("no country", iso)
        continue
    b = sparql(TOWNS.format(c=c))
    add(rows(b, "city", iso))
    print(iso, "towns", len(b), "total", len(out), flush=True)
    time.sleep(1)
for la0 in range(-60, 80, 10):  # islands by bands of latitude, so each query is small
    b = sparql(ISLANDS.format(la0=la0, la1=la0 + 10))
    add(rows(b, "island"))
    print("islands", la0, len(b), "total", len(out), flush=True)
    time.sleep(1)

os.makedirs(OUT, exist_ok=True)
json.dump({"source": "Wikidata (CC0), places with a photo and an English Wikipedia article", "places": out},
          open(os.path.join(OUT, "places_extra.json"), "w"), ensure_ascii=False, separators=(",", ":"))
print("places", len(out), "towns", sum(1 for r in out if not r[8]["island"]), "islands", sum(1 for r in out if r[8]["island"]))
