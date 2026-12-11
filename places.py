"""Find a nearby named settlement using the bundled GeoNames gazetteer."""

import gzip
import math
from bisect import bisect_left, bisect_right
from functools import cache, lru_cache
from operator import itemgetter
from pathlib import Path

EARTH_RADIUS_KM = 6371.0
MAX_DISTANCE_KM = 25.0
LAT_RANGE = math.degrees(MAX_DISTANCE_KM / EARTH_RADIUS_KM)
MAX_HAVERSINE = math.sin(MAX_DISTANCE_KM / (2 * EARTH_RADIUS_KM)) ** 2


@cache
def _places() -> list[tuple[float, float, str]]:
    """Rows in the distributed file are sorted by latitude."""
    path = Path(__file__).with_name("data") / "places.tsv.gz"
    with gzip.open(path, "rt", encoding="utf-8") as source:
        rows = (line.rstrip("\n").split("\t") for line in source)
        return [(float(lat), float(lon), label) for lat, lon, label in rows]


def valid_position(lat: float, lon: float) -> bool:
    return -90 <= lat <= 90 and -180 <= lon <= 180 and (lat, lon) != (0, 0)


@lru_cache(maxsize=4096)
def nearby_place(lat: float | None, lon: float | None) -> str | None:
    if lat is None or lon is None or not valid_position(lat, lon):
        return None

    places = _places()
    first = bisect_left(places, lat - LAT_RANGE, key=itemgetter(0))
    end = bisect_right(places, lat + LAT_RANGE, key=itemgetter(0))
    cos_lat = math.cos(math.radians(lat))
    best, label = MAX_HAVERSINE, None
    for index in range(first, end):
        town_lat, town_lon, town = places[index]
        h = (math.sin(math.radians(town_lat - lat) / 2) ** 2
             + cos_lat * math.cos(math.radians(town_lat))
             * math.sin(math.radians(town_lon - lon) / 2) ** 2)
        if h <= best:
            best, label = h, town
    return label
