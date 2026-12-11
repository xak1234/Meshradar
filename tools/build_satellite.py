"""Build the offline Sentinel-2 map from ESA WorldCover 2021 RGBNIR composites."""

import argparse
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image, ImageFilter
from rasterio.enums import Resampling
from rasterio.windows import Window

SOURCE = "https://esa-worldcover-s2.s3.eu-central-1.amazonaws.com/rgbnir/2021"


def true_colour(bands: np.ndarray) -> Image.Image:
    """Stretch the visible reflectance bands, keeping one colour balance across all tiles."""
    rgb: np.ndarray = np.moveaxis(bands, 0, -1).astype(np.float32)
    missing = np.all(rgb == 0, axis=-1)
    rgb -= np.array([120, 155, 160], dtype=np.float32)
    rgb /= np.array([2730, 2660, 2390], dtype=np.float32)
    np.clip(rgb, 0, 1, out=rgb)
    rgb **= 0.57
    grey = rgb.mean(axis=-1, keepdims=True)
    rgb += (rgb - grey) * 0.43
    rgb *= 250
    rgb += np.array([7, 9, 14], dtype=np.float32)
    rgb[missing] = (32, 66, 80)
    return Image.fromarray(rgb.clip(0, 255).astype(np.uint8))


def build(cache: Path, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    overview = Image.new("RGB", (3 * 768, 3 * 1280))
    for lat in (54, 53, 52):
        for lon in (-3, -2, -1):
            key = f"N{lat}W{abs(lon):03d}"
            local = cache / f"{key}.tif"
            url = f"{SOURCE}/N{lat}/ESA_WorldCover_10m_2021_v200_{key}_S2RGBNIR.tif"
            with rasterio.open(str(local) if local.is_file() else url) as raster:
                if raster.shape != (12000, 12000) or raster.crs.to_epsg() != 4326:
                    raise ValueError(f"Unexpected grid for {key}")
                # Use the overview levels of the cloud-optimised TIFF for the wider map.
                bands = raster.read((1, 2, 3), out_shape=(3, 1280, 768), resampling=Resampling.average)
                overview.paste(true_colour(bands), ((lon + 3) * 768, (54 - lat) * 1280))
                for row in range(4):
                    for col in range(6):
                        # Quarter-degree cells from 2.25° W, 54.25° N, ordered west to east.
                        x = -9 + col - lon * 4
                        y = (lat + 1) * 4 - 217 + row
                        if not (0 <= x < 4 and 0 <= y < 4):
                            continue
                        window = Window(x * 3000, y * 3000, 3000, 3000)
                        tile = true_colour(raster.read((1, 2, 3), window=window))
                        tile = tile.resize((1536, 2560), Image.Resampling.LANCZOS)
                        sharpened = tile.filter(ImageFilter.UnsharpMask(radius=1.25, percent=72, threshold=3))
                        sharpened.save(output / f"{col}-{row}.webp", quality=86, method=4)
            print(f"Processed {key}", flush=True)
    overview = overview.filter(ImageFilter.UnsharpMask(radius=1.5, percent=95, threshold=2))
    overview.save(output / "north.webp", quality=87, method=4)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path, help="Optional local GeoTIFFs named N53W002.tif etc.")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="3"):
        build(args.cache, args.output)
