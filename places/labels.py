#!/usr/bin/env python3
"""Names of the extra places (places_extra.json) in the app's languages, from
Wikidata labels (CC0). A place keeps only the languages it has a label in; the
server leaves it out of the routes of the other languages, so no English name
shows among Japanese or Arabic ones. Usage: labels.py <in.json> <out.json>
"""
import json, sys, time, urllib.parse, urllib.request

LANGS = ["en", "ru", "de", "es", "fr", "it", "tr", "ar", "zh", "ja"]
UA = {"User-Agent": "Seat14A-build/1.0 (https://github.com/vladimirabrokov8-star/cirrus-data; seat14a.dev@gmail.com)"}
src, dst = sys.argv[1:3]
d = json.load(open(src))
rows = d["places"]
ids = [r[6] for r in rows]
labels = {}
for i in range(0, len(ids), 50):
    q = urllib.parse.urlencode({"action": "wbgetentities", "format": "json", "props": "labels",
                                "languages": "|".join(LANGS + ["zh-hans", "zh-cn"]), "ids": "|".join(ids[i:i + 50])})
    for t in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request("https://www.wikidata.org/w/api.php?" + q, headers=UA), timeout=60) as r:
                ent = json.load(r).get("entities", {})
            break
        except Exception as e:  # noqa: BLE001
            print("retry", t, e, flush=True)
            time.sleep(5 * (t + 1))
    else:
        ent = {}
    for qid, e in ent.items():
        lb = {k: v["value"] for k, v in (e.get("labels") or {}).items()}
        if "zh" not in lb:
            lb["zh"] = lb.get("zh-hans") or lb.get("zh-cn")
        labels[qid] = {l: lb[l] for l in LANGS if lb.get(l)}
    if i % 1000 == 0:
        print(i, "/", len(ids), flush=True)
    time.sleep(0.2)
for r in rows:
    n = labels.get(r[6], {})
    n.setdefault("en", r[3])
    if r[4]:
        n.setdefault("ru", r[4])
    r[8]["names"] = n
d["languages"] = LANGS
json.dump(d, open(dst, "w"), ensure_ascii=False, separators=(",", ":"))
for l in LANGS:
    print(l, sum(1 for r in rows if l in r[8]["names"]), "of", len(rows))
