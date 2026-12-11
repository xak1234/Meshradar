"""Build the explorer's offline roads, rivers and town labels from public map data."""

import argparse
import gzip
import io
import json
import math
import urllib.request
import zipfile
from pathlib import Path


NATURAL_EARTH = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson"
GEONAMES = "https://download.geonames.org/export/dump/cities15000.zip"


def source(url: str, path: Path) -> bytes:
    if not path.exists():
        with urllib.request.urlopen(url, timeout=90) as response:
            path.write_bytes(response.read())
    return path.read_bytes()


def tile(lon: float, lat: float) -> int:
    return min(89, math.floor((lat + 90) / 2)) * 180 + math.floor(((lon + 180) % 360) / 2)


def britain(lon: float, lat: float) -> bool:
    return -13 <= lon <= 4 and 49 <= lat <= 61.5


def add_line(cells: dict, raw: list, layer: str, world: bool) -> None:
    if len(raw) < 2:
        return
    lon, lat = raw[0][:2]
    for i, point in enumerate(raw[1:], start=1):
        x, y = point[:2]
        dx = (x - lon + 180) % 360 - 180
        km = 111.195 * math.hypot(dx * math.cos(math.radians((y + lat) / 2)), y - lat)
        if km < 1.15 and i != len(raw) - 1:
            continue
        if km > 0.07 and (world or britain(lon, lat) or britain(x, y)):
            steps = max(1, math.ceil(km / 7))
            a, b = lon, lat
            for j in range(1, steps + 1):
                c, d = (lon + dx * j / steps + 180) % 360 - 180, lat + (y - lat) * j / steps
                middle = (a + ((c - a + 180) % 360 - 180) / 2 + 180) % 360 - 180
                cell = cells.setdefault(tile(middle, (b + d) / 2), {})
                cell.setdefault(layer, []).extend(round(v * 1000) for v in (a, b, c, d))
                a, b = c, d
        lon, lat = x, y


def build(cache: Path, output: Path) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    cells: dict = {}
    for dataset in ("roads", "rivers_lake_centerlines", "rivers_europe"):
        raw = source(f"{NATURAL_EARTH}/ne_10m_{dataset}.geojson", cache / (dataset + ".geojson"))
        for feature in json.loads(raw)["features"]:
            attrs, geom = feature["properties"], feature["geometry"]
            rank = float(attrs.get("scalerank") or 0)
            if dataset == "roads":
                if attrs.get("featurecla") == "Ferry" or "Ferry" in str(attrs.get("type")):
                    continue
                world = bool(attrs.get("expressway")) and rank <= 5
                layer = "r"
            else:
                world = dataset == "rivers_lake_centerlines" and rank <= 5
                layer = "w"
            for line in ([geom["coordinates"]] if geom["type"] == "LineString" else geom["coordinates"]):
                if line and (world or any(britain(p[0], p[1]) for p in line)):
                    add_line(cells, line, layer, world)
    with zipfile.ZipFile(io.BytesIO(source(GEONAMES, cache / "cities15000.zip"))) as archive:
        with archive.open("cities15000.txt") as cities:
            for raw_row in cities:
                fields = raw_row.decode("utf-8").rstrip("\n").split("\t")
                lat, lon, pop = float(fields[4]), float(fields[5]), int(fields[14] or 0)
                if pop >= (15000 if britain(lon, lat) else 50000):
                    cells.setdefault(tile(lon, lat), {}).setdefault("p", []).append(
                        [round(lon * 1000), round(lat * 1000), fields[1], pop])
    payload = json.dumps(cells, separators=(",", ":"), ensure_ascii=False).encode()
    output.write_bytes(gzip.compress(payload, compresslevel=9, mtime=0))
    print(f"{len(cells):,} map cells in {output.stat().st_size:,} bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("download_cache", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.download_cache, args.output)
