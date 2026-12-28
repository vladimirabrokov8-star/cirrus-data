#!/usr/bin/env python3
"""More mountains for Seat 14A: summits, volcanoes and hills of 500 m and more
from Wikidata (CC0) that have at least one Wikipedia article (so they are known
by name). The main list of the server has only 4 128 summits, all above 1 500 m:
southern Vietnam had one (Langbiang).

Writes peaks_extra.json as rows [lat, lon, ele, en, ru, "", qid, 3, {"kind": "peak"}];
places/labels.py then adds the names in the app's languages. Usage: peaks.py <out_dir>
"""
import json, os, sys, time, urllib.parse, urllib.request

OUT = sys.argv[1]
UA = {"User-Agent": "Seat14A-build/1.0 (https://github.com/vladimirabrokov8-star/cirrus-data; seat14a.dev@gmail.com)",
      "Accept": "application/sparql-results+json"}
# mountain, hill, volcano and their subclasses: the class list is fetched once,
# the box queries then use plain P31 (P279* in every box was too slow)
CLS = """SELECT DISTINCT ?c WHERE { VALUES ?r { wd:Q8502 wd:Q54050 wd:Q8072 } ?c wdt:P279* ?r. }"""
Q = """
SELECT ?item ?lat ?lon ?ele ?en ?enl ?ru ?links WHERE {{
  VALUES ?cls {{ {cls} }}
  ?item wdt:P31 ?cls; p:P2044/psn:P2044/wikibase:quantityAmount ?ele; p:P625/psv:P625 ?co;
        wikibase:sitelinks ?links.
  FILTER(?ele >= 500 && ?ele < 9000 && ?links >= 1)
  ?co wikibase:geoLatitude ?lat; wikibase:geoLongitude ?lon; wikibase:geoGlobe wd:Q2.
  FILTER(?lat >= {la0} && ?lat < {la1} && ?lon >= {lo0} && ?lon < {lo1})
  OPTIONAL {{ ?a schema:about ?item; schema:isPartOf <https://en.wikipedia.org/>; schema:name ?en. }}
  OPTIONAL {{ ?item rdfs:label ?enl FILTER(lang(?enl) = "en") }}
  OPTIONAL {{ ?item rdfs:label ?ru FILTER(lang(?ru) = "ru") }}
}}"""


def sparql(q, tries=2):
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": q, "format": "json"})
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return json.load(r)["results"]["bindings"]
        except Exception as e:  # noqa: BLE001
            print("retry", i, str(e)[:120], flush=True)
            time.sleep(5 * (i + 1))
    return None


best = {}  # qid -> row (highest elevation when a summit has several)
failed = []


def take(b):
    for x in b:
        try:
            q = x["item"]["value"].rsplit("/", 1)[1]
            ele = int(round(float(x["ele"]["value"])))
            en = (x.get("en") or x.get("enl") or {}).get("value") or ""
            ru = (x.get("ru") or {}).get("value") or ""
            if not en and not ru:
                continue
            row = [round(float(x["lat"]["value"]), 4), round(float(x["lon"]["value"]), 4), ele, en or ru, ru, "", q, 3,
                   {"kind": "peak", "links": int(x["links"]["value"])}]
        except (KeyError, ValueError):
            continue
        if q not in best or ele > best[q][2]:
            best[q] = row


cls = sparql(CLS, tries=4) or []
CLSV = " ".join("wd:" + x["c"]["value"].rsplit("/", 1)[1] for x in cls) or "wd:Q8502 wd:Q54050 wd:Q8072"
print("classes", len(cls), flush=True)


def box(la0, la1, lo0, lo1, depth=0):
    b = sparql(Q.format(cls=CLSV, la0=la0, la1=la1, lo0=lo0, lo1=lo1))
    if b is None and depth < 2:  # too big: four smaller boxes
        lam, lom = (la0 + la1) / 2, (lo0 + lo1) / 2
        for a, c in ((la0, lam), (lam, la1)):
            for d, e in ((lo0, lom), (lom, lo1)):
                box(a, c, d, e, depth + 1)
        return
    if b is None:
        failed.append((la0, la1, lo0, lo1))
        return
    take(b)
    print(f"box {la0},{lo0} +{la1 - la0}x{lo1 - lo0}: {len(b)}  total {len(best)}", flush=True)
    time.sleep(0.5)


os.makedirs(OUT, exist_ok=True)
for la0 in range(-60, 84, 6):
    for lo0 in range(-180, 180, 15):
        box(la0, min(la0 + 6, 84), lo0, lo0 + 15)
    print("band", la0, "done, peaks", len(best), flush=True)

rows = sorted(best.values(), key=lambda r: -r[2])
json.dump({"source": "Wikidata (CC0): mountains, hills and volcanoes of 500 m and more with a Wikipedia article",
           "failed_boxes": failed, "places": rows},
          open(os.path.join(OUT, "peaks_extra.json"), "w"), ensure_ascii=False, separators=(",", ":"))
print("peaks", len(rows), ">=2500", sum(r[2] >= 2500 for r in rows), "1500-2500", sum(1500 <= r[2] < 2500 for r in rows),
      "500-1500", sum(r[2] < 1500 for r in rows), "failed boxes", len(failed))
