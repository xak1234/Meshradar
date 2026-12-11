"""Rebuild the explorer's offline elevation grids. Build dependency: Pillow."""

import argparse
import gzip
import io
import math
import struct
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

from PIL import Image

REGIONS = {
    "world": (3, 0, 0, 8, 8),
    "britain-ireland": (7, 59, 35, 7, 10),
    "yorkshire": (11, 1010, 654, 11, 12),
}
BASE = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium"


def read_tile(z: int, x: int, y: int) -> bytes:
    request = Request(f"{BASE}/{z}/{x}/{y}.png", headers={"User-Agent": "Meshradar-Relief-Builder/1"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=25) as response:
                data = response.read()
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    with Image.open(io.BytesIO(data)) as image:
        if image.size != (256, 256):
            raise ValueError("Unexpected terrain tile dimensions")
        rgb = image.convert("RGB").tobytes()
    # Terrarium heights are (R * 256 + G + B / 256) - 32768 metres.
    # Quantise positive relief with a square-root scale to retain detail in lowlands.
    green = rgb[1::3]
    return bytes(HEIGHT_CODES[(red << 8) + green[i]] for i, red in enumerate(rgb[::3]))


HEIGHT_CODES = bytes(0 if v <= 32768 else min(255, 1 + round(254 * math.sqrt((v - 32768) / 9000)))
                     for v in range(65536))


def build(name: str, output: Path) -> None:
    z, left, top, cols, rows = REGIONS[name]
    width = cols * 256
    grid = bytearray(width * rows * 256)
    with ThreadPoolExecutor(max_workers=6) as pool:
        tiles = {(x, y): pool.submit(read_tile, z, left + x, top + y)
                 for y in range(rows) for x in range(cols)}
        for (x, y), future in tiles.items():
            tile = future.result()
            for line in range(256):
                offset = (y * 256 + line) * width + x * 256
                grid[offset:offset + 256] = tile[line * 256:(line + 1) * 256]
    header = struct.pack(">4sBHHBB", b"MRF1", z, left, top, cols, rows)
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"{name}.relief.gz"
    path.write_bytes(gzip.compress(header + grid, compresslevel=9, mtime=0))
    print(f"{path.name}: {width} × {rows * 256}, {path.stat().st_size:,} bytes", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    for region in REGIONS:
        build(region, args.output)
