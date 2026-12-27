#!/usr/bin/env python3
"""Relief and satellite pictures of the whole world for the 3D flight of Seat 14A.

The app reads them with HTTP range requests and copies only the band along a
route (lib/maps/corridor.dart in seat14a-android). GitHub keeps files up to
2 GB, so the world is cut into parts ("shards"); relief.json says which part
holds which tiles.

  world.py plan <out_dir>                 → plan.json (every shard and its tiles)
  world.py build <plan.json> <shard> <out_dir>  → <shard>.pmtiles
  world.py manifest <plan.json> <out_dir> → relief.json

What is in it (full detail, Vladimir's choice of 27.12.2026):
  sat: zoom 5-11 over all land, 12 round the airports (28 km)
  dem: zoom 5-9 over all land, 10 round the airports (60 km)
Land: Natural Earth land and minor islands (public domain), a little wider; nothing south of 60° S.
Airports: relief/airports.json (OurAirports, public domain; the Seat 14A list).
Sources: Sentinel-2 cloudless 2016 by EOX IT Services GmbH (CC BY 4.0; the 2016
version is the one free for commercial use), Terrain Tiles on AWS (open data).
Encoding as in seat14a-android tools/scene3d/build.py: WebP; dem 258 px with a
1 px border, RGB = metres + 32768, lossless.
"""
import io
import json
import math
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
UA = {"User-Agent": "Seat14A-build/1.0 (+https://github.com/vladimirabrokov8-star/cirrus-data)"}
DEM = "https://elevation-tiles-prod.s3.amazonaws.com/terrarium/{z}/{x}/{y}.png"
SAT = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg"
LAND_GH = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_{}.geojson"

# file → zoom → "land" or km round the airports
LEVELS = {
    "sat": {5: "land", 6: "land", 7: "land", 8: "land", 9: "land", 10: "land", 11: "land", 12: 28},
    "dem": {5: "land", 6: "land", 7: "land", 8: "land", 9: "land", 10: 60},
}
# the parts: file, zooms, how many pieces by tile order (each well under 2 GB)
SHARDS = [
    ("sat", (5, 9), 1), ("sat", (10, 10), 2), ("sat", (11, 11), 5), ("sat", (12, 12), 1),
    ("dem", (5, 8), 1), ("dem", (9, 9), 2), ("dem", (10, 10), 1),
]
STEP = {5: 16, 6: 16, 7: 8, 8: 4, 9: 2, 10: 2}  # dem height steps, metres
T0 = time.time()


def log(*a):
    print(f"[{int(time.time() - T0):>6}s]", *a, flush=True)


def get(url, tries=7):
    err = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except Exception as e:  # noqa: BLE001
            err = e
        time.sleep(min(60, 2 ** i))
    raise SystemExit(f"{url}: {err}")


# ------------------------------------------------------------------ the plan

def tile_bounds(z, x, y):
    n = 1 << z
    lon0, lon1 = x / n * 360 - 180, (x + 1) / n * 360 - 180
    lat = lambda t: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * t / n))))
    return lon0, lat(y + 1), lon1, lat(y)


def land_tiles(zooms):
    """Tiles over land, zoom by zoom: a tile is looked at only if its parent was land."""
    from shapely.geometry import shape, box
    from shapely.strtree import STRtree
    from shapely.prepared import prep

    geoms = []
    for name in ("land", "minor_islands"):
        d = json.loads(get(LAND_GH.format(name)))
        geoms += [shape(f["geometry"]) for f in d["features"]]
    # split the big polygons so that the tree helps
    parts = []
    for g in geoms:
        for p in getattr(g, "geoms", [g]):
            if not p.is_valid:
                p = p.buffer(0)
            x0, y0, x1, y1 = p.bounds
            if (x1 - x0) * (y1 - y0) > 100:
                for gx in range(int(math.floor(x0)), int(math.ceil(x1)), 10):
                    for gy in range(int(math.floor(y0)), int(math.ceil(y1)), 10):
                        q = p.intersection(box(gx, gy, gx + 10, gy + 10))
                        if not q.is_empty:
                            parts.append(q)
            else:
                parts.append(p)
    tree = STRtree(parts)
    log("land polygons", len(parts))

    def hits(z, x, y):
        if tile_bounds(z, x, y)[3] < -60:
            return False  # Antarctica: no flights over it
        b = box(*tile_bounds(z, x, y)).buffer(0.02)  # ~2 km wider: coasts and small islands
        for i in tree.query(b):
            if parts[i].intersects(b):
                return True
        return False

    out = {}
    level = [(0, 0, 0)]
    for z in range(0, max(zooms) + 1):
        if z > 0:
            level = [(z, 2 * x + i, 2 * y + j) for (_, x, y) in level for i in (0, 1) for j in (0, 1)]
        level = [c for c in level if hits(*c)]
        if z in zooms:
            out[z] = level
        log("land z", z, len(level))
    return out


def around(s, la, lo, z, km):
    n = 1 << z
    r = math.radians(max(-84, min(84, la)))
    x = (lo + 180) / 360 * n
    y = (1 - math.asinh(math.tan(r)) / math.pi) / 2 * n
    k = km / (40075 / n * math.cos(r))
    for i in range(int(math.floor(x - k)), int(x + k) + 1):
        for j in range(max(0, int(y - k)), min(n - 1, int(y + k)) + 1):
            dx = max(0, i - x, x - i - 1)
            dy = max(0, j - y, y - j - 1)
            if dx * dx + dy * dy <= k * k:
                s.add((z, i % n, j))


def plan(out_dir):
    from pmtiles.tile import zxy_to_tileid

    os.makedirs(out_dir, exist_ok=True)
    land_z = sorted({z for lv in LEVELS.values() for z, v in lv.items() if v == "land"})
    land = land_tiles(land_z)
    airports = json.load(open(os.path.join(HERE, "airports.json")))
    shards = []
    for file, (z0, z1), pieces in SHARDS:
        ids = set()
        for z in range(z0, z1 + 1):
            how = LEVELS[file][z]
            if how == "land":
                ids |= {zxy_to_tileid(*c) for c in land[z]}
            else:
                s = set()
                for _, la, lo in airports:
                    around(s, la, lo, z, how)
                ids |= {zxy_to_tileid(*c) for c in s}
        ids = sorted(ids)
        for k in range(pieces):
            part = ids[len(ids) * k // pieces: len(ids) * (k + 1) // pieces]
            name = f"{file}-{z0}" + (f"-{z1}" if z1 != z0 else "") + (f"-{k + 1}" if pieces > 1 else "")
            shards.append({"name": name, "file": file, "z": [z0, z1], "id": [part[0], part[-1]], "tiles": part})
            log(name, len(part), "tiles")
    json.dump({"shards": shards}, open(os.path.join(out_dir, "plan.json"), "w"), separators=(",", ":"))
    print(json.dumps([s["name"] for s in shards]))


# ----------------------------------------------------------------- building

def webp(a, **k):
    from PIL import Image
    b = io.BytesIO()
    Image.fromarray(a).save(b, "WEBP", **k)
    return b.getvalue()


def write(path, tiles, name, attribution):
    from pmtiles.tile import TileType, Compression
    from pmtiles.writer import Writer

    zs = [z for z, _ in tiles.values()]
    with open(path, "wb") as f:
        w = Writer(f)
        for tid in sorted(tiles):
            w.write_tile(tid, tiles[tid][1])
        w.finalize({"tile_type": TileType.WEBP, "tile_compression": Compression.NONE,
                    "min_zoom": min(zs), "max_zoom": max(zs),
                    "min_lon_e7": -1800000000, "min_lat_e7": -850000000, "max_lon_e7": 1800000000, "max_lat_e7": 850000000,
                    "center_zoom": 5, "center_lon_e7": 0, "center_lat_e7": 0},
                   {"name": name, "format": "webp", "routes": ["*"], "attribution": attribution})
    log(path, len(tiles), "tiles", round(os.path.getsize(path) / 1e6, 1), "MB")


def build(plan_path, shard_name, out_dir):
    import numpy as np
    from PIL import Image
    from pmtiles.tile import tileid_to_zxy

    sh = next(s for s in json.load(open(plan_path))["shards"] if s["name"] == shard_name)
    want = [tileid_to_zxy(t) for t in sh["tiles"]]
    out = {}
    os.makedirs(out_dir, exist_ok=True)
    log(shard_name, len(want), "tiles to read")

    if sh["file"] == "sat":
        def one(c):
            raw = get(SAT.format(z=c[0], x=c[1], y=c[2]))
            if raw is None:
                return c, None
            a = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"))
            # open water from zoom 9 on: the app shows the coarser tile there
            if c[0] >= 9 and a.reshape(-1, 3).std(0).max() < 4 and a.mean() < 70:
                return c, None
            a = (np.clip(a.astype(np.float32) * np.float32([1.12, 1.0, .86]), 0, 255) / 255) ** (1 / 1.6) * 255
            return c, webp(a.astype(np.uint8), quality=68 if c[0] < 10 else 60, method=4)

        done = 0
        with ThreadPoolExecutor(int(os.environ.get("THREADS", "12"))) as ex:
            for c, d in ex.map(one, want):
                if d:
                    out[_id(c)] = (c[0], d)
                done += 1
                if done % 5000 == 0:
                    log("sat", done, "/", len(want), "kept", len(out))
        write(os.path.join(out_dir, f"{shard_name}.pmtiles"), out, "sat",
              "Sentinel-2 cloudless - https://s2maps.eu by EOX IT Services GmbH "
              "(Contains modified Copernicus Sentinel data 2016 & 2017), CC BY 4.0")
        return

    from scipy.ndimage import median_filter
    H = {}

    def fetch(c):
        raw = get(DEM.format(z=c[0], x=c[1], y=c[2]))
        if raw is None:
            return c, np.zeros((256, 256), np.float32) - 1
        a = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB")).astype(np.float32)
        return c, a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768

    def enc(c):
        z, x, y = c
        n = 1 << z
        g = lambda i, j: H.get((z, (x + i) % n, y + j), H[c])
        m = np.zeros((258, 258), np.float32)
        m[1:-1, 1:-1] = H[c]
        m[0, 1:-1] = g(0, -1)[-1]; m[-1, 1:-1] = g(0, 1)[0]; m[1:-1, 0] = g(-1, 0)[:, -1]; m[1:-1, -1] = g(1, 0)[:, 0]
        m[0, 0] = g(-1, -1)[-1, -1]; m[0, -1] = g(1, -1)[-1, 0]; m[-1, 0] = g(-1, 1)[0, -1]; m[-1, -1] = g(1, 1)[0, 0]
        if m.max() <= 0:
            return c, None  # open sea: drawn flat
        if z >= 8:  # false towers of the source
            md = median_filter(m, 9 if z >= 10 else 5)
            m = np.where((m - md > (90 if z >= 10 else 140)) & (md < 60), md, m)
        q = STEP[z]
        h = (np.round(np.maximum(m, 0) / q) * q + 32768).astype(np.int32)
        return c, webp(np.dstack([h >> 8, h & 255, h * 0]).astype(np.uint8), lossless=True, method=4)

    # in parts along the tile order: neighbours are mostly in the same part
    want.sort(key=_id)
    for k in range(0, len(want), 2000):
        part = want[k:k + 2000]
        need = set()
        for z, x, y in part:
            n = 1 << z
            need |= {(z, (x + i) % n, y + j) for i in (-1, 0, 1) for j in (-1, 0, 1) if 0 <= y + j < n}
        for c in [c for c in H if c not in need]:
            del H[c]
        with ThreadPoolExecutor(int(os.environ.get("THREADS", "24"))) as ex:
            H.update(ex.map(fetch, sorted(need - H.keys())))
        with ThreadPoolExecutor(4) as ex:
            for c, d in ex.map(enc, part):
                if d:
                    out[_id(c)] = (c[0], d)
        log("dem", k + len(part), "/", len(want), "kept", len(out))
    write(os.path.join(out_dir, f"{shard_name}.pmtiles"), out, "dem", "Terrain Tiles (AWS Open Data)")


def _id(c):
    from pmtiles.tile import zxy_to_tileid
    return zxy_to_tileid(*c)


def manifest(plan_path, out_dir):
    """relief.json: for each file, its parts with their zooms and tile id range."""
    shards = json.load(open(plan_path))["shards"]
    files = {}
    for s in shards:
        files.setdefault(s["file"], []).append({"name": s["name"], "z": s["z"], "id": s["id"]})
    m = {"version": 1, "routes": ["*"], "files": files,
         "attribution": {"sat": "Sentinel-2 cloudless 2016 by EOX, CC BY 4.0 (contains modified Copernicus Sentinel data 2016 & 2017)",
                         "dem": "Terrain Tiles (AWS Open Data)"}}
    os.makedirs(out_dir, exist_ok=True)
    json.dump(m, open(os.path.join(out_dir, "relief.json"), "w"), separators=(",", ":"))
    log("relief.json", {k: len(v) for k, v in files.items()})


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "plan":
        plan(sys.argv[2])
    elif cmd == "build":
        build(sys.argv[2], sys.argv[3], sys.argv[4])
    elif cmd == "manifest":
        manifest(sys.argv[2], sys.argv[3])
    else:
        raise SystemExit(__doc__)
