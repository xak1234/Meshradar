"""Build data/places.tsv.gz from the GeoNames cities500.zip download."""

import argparse
import gzip
from pathlib import Path
from zipfile import ZipFile


def build(archive: Path, output: Path) -> None:
    places = []
    with ZipFile(archive) as source, source.open("cities500.txt") as records:
        for line in records:
            fields = line.decode("utf-8").rstrip("\r\n").split("\t")
            name, lat, lon, country = fields[1], fields[4], fields[5], fields[8]
            places.append((float(lat), float(lon), f"{name}, {country}"))
    places.sort()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as dest:
        for latitude, longitude, label in places:
            dest.write(f"{latitude}\t{longitude}\t{label}\n".encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.archive, args.output)
