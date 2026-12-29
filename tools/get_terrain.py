"""Get terrain files for the climb.

The import works out the climb of a ruck from the height of the ground. The
height comes from terrain files. One file covers one degree of latitude by one
degree of longitude. Its name is the south-west corner of that square.

Run it from the project folder with the names of the files:

    python tools/get_terrain.py N39W085 N38W085

It writes terrain/N39W085.hgt and terrain/N38W085.hgt. One file is 25 MB.

The files are the "skadi" tiles of the Terrain Tiles set on the AWS Open Data
registry. United States 3DEP (formerly NED) and global GMTED2010 and SRTM
terrain data courtesy of the U.S. Geological Survey.
"""

from __future__ import annotations

import gzip
import re
import sys
import urllib.request
from pathlib import Path

SOURCE = "https://elevation-tiles-prod.s3.amazonaws.com/skadi"
# 3601 rows of 3601 heights. Each height is 2 bytes.
SIZE = 3601 * 3601 * 2
NAME = re.compile(r"[NS]\d{2}[EW]\d{3}")

OUT = Path(__file__).parent.parent / "terrain"


def get(name: str) -> str:
    """Download one file. Return a line that says what happened."""
    if not NAME.fullmatch(name):
        return f"{name}: not a file name. A name looks like N39W085."

    target = OUT / f"{name}.hgt"
    if target.exists():
        return f"{name}: already here."

    url = f"{SOURCE}/{name[:3]}/{name}.hgt.gz"
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            # Read one byte past the right size. A larger file is then a wrong file.
            heights = gzip.GzipFile(fileobj=response).read(SIZE + 1)
    except OSError as problem:
        return f"{name}: the download failed. {problem}"

    if len(heights) != SIZE:
        return f"{name}: the file is not the right size. Nothing is saved."

    OUT.mkdir(exist_ok=True)
    part = target.with_suffix(".part")
    part.write_bytes(heights)
    part.replace(target)
    return f"{name}: saved to {target}."


def main(names: list[str]) -> int:
    if not names:
        print(__doc__)
        return 1
    for name in names:
        print(get(name.upper()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
