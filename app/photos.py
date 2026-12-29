"""Photos of a ruck.

A photo from a phone holds the place and the time it was taken. The app does not
keep the file as it comes in. It reads the picture, turns it upright, makes it
smaller and writes a new JPEG. The new file holds the picture and nothing else.

Each photo is two files in the photo folder: a large one and a small one.
The name is random, so nobody can guess the address of a photo.
"""

from __future__ import annotations

import re
import secrets
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

# Read the HEIC files that an iPhone makes.
register_heif_opener()

# The longest side of the large file and of the small file, in pixels.
LARGE_EDGE = 2000
SMALL_EDGE = 720
# The kinds of picture the app reads. MPO is a JPEG from some phone cameras.
FORMATS = {"JPEG", "MPO", "PNG", "WEBP", "HEIF"}
# Refuse a larger picture. A phone photo is 12 to 50 million pixels.
MAX_PIXELS = 80_000_000
# Refuse a larger file. A phone photo is 2 to 10 MB.
MAX_FILE_BYTES = 40 * 1024 * 1024
# How many photos one upload can hold.
MAX_FILES = 20
# The whole upload. Cloudflare stops a larger one before it reaches the app.
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_CAPTION = 200

# The files of a photo: 32 hex characters, then ".jpg" or "-s.jpg".
FILE_NAME = re.compile(r"[0-9a-f]{32}(-s)?\.jpg")


class BadPhoto(ValueError):
    """The file is not a picture the app can use."""


@dataclass(frozen=True)
class SavedPhoto:
    # The random name of the two files, with no extension.
    name: str
    # The size of the large file, in pixels.
    width: int
    height: int


def large_file(name: str) -> str:
    return f"{name}.jpg"


def small_file(name: str) -> str:
    return f"{name}-s.jpg"


def read_picture(source: BinaryIO) -> tuple[Image.Image, bytes | None]:
    """Read a picture and turn it upright. Return it with its colour profile."""
    try:
        # This reads the size only. The pixels come after the size check.
        picture = Image.open(source)
        if picture.format not in FORMATS:
            raise BadPhoto("The app reads JPEG, HEIC, PNG and WebP pictures.")
        if picture.width * picture.height > MAX_PIXELS:
            raise BadPhoto("The picture is too large.")
        profile = picture.info.get("icc_profile")
        # A phone saves the picture sideways and notes which way is up. Turn it here.
        picture = ImageOps.exif_transpose(picture)
        picture.load()
    except BadPhoto:
        raise
    except (OSError, ValueError, SyntaxError, EOFError, struct.error, Image.DecompressionBombError) as problem:
        raise BadPhoto("The file is not a picture the app can read.") from problem
    return picture, profile


def picture_alone(picture: Image.Image) -> Image.Image:
    """Copy the picture onto a new white sheet.

    The new sheet has no place, no time and no camera details. A clear
    background becomes white, because a JPEG has no clear colour.
    """
    sheet = Image.new("RGB", picture.size, "white")
    if picture.mode in ("RGBA", "LA", "PA") or "transparency" in picture.info:
        layer = picture.convert("RGBA")
        sheet.paste(layer, mask=layer.getchannel("A"))
    else:
        sheet.paste(picture.convert("RGB"))
    return sheet


def write_jpeg(picture: Image.Image, path: Path, edge: int, quality: int, profile: bytes | None) -> tuple[int, int]:
    """Write the picture as a JPEG no longer than edge on its long side. Return its size."""
    smaller = picture.copy()
    smaller.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    options = {"quality": quality, "optimize": True, "progressive": True}
    if profile:
        # The colour profile says how to show the colours. It holds nothing about the place.
        options["icc_profile"] = profile
    smaller.save(path, "JPEG", **options)
    return smaller.size


def save_photo(source: BinaryIO, folder: Path) -> SavedPhoto:
    """Make the two files of a photo from an upload. Raise BadPhoto for a file the app cannot use."""
    picture, profile = read_picture(source)
    picture = picture_alone(picture)

    folder.mkdir(parents=True, exist_ok=True)
    name = secrets.token_hex(16)
    large = folder / large_file(name)
    small = folder / small_file(name)
    try:
        width, height = write_jpeg(picture, large, LARGE_EDGE, 86, profile)
        write_jpeg(picture, small, SMALL_EDGE, 80, profile)
    except OSError:
        large.unlink(missing_ok=True)
        small.unlink(missing_ok=True)
        raise
    return SavedPhoto(name, width, height)


def save_photos(sources: list[BinaryIO], folder: Path) -> tuple[list[SavedPhoto], int]:
    """Save each picture. Return the saved photos, and how many files the app refused."""
    saved: list[SavedPhoto] = []
    refused = 0
    try:
        for source in sources:
            try:
                saved.append(save_photo(source, folder))
            except BadPhoto:
                refused += 1
    except BaseException:
        # A full disk stops the upload. Leave no part of it behind.
        delete_photos(folder, [photo.name for photo in saved])
        raise
    return saved, refused


def delete_photos(folder: Path, names: list[str]) -> None:
    """Delete the two files of each photo."""
    for name in names:
        (folder / large_file(name)).unlink(missing_ok=True)
        (folder / small_file(name)).unlink(missing_ok=True)


def photo_path(folder: Path, file_name: str) -> Path | None:
    """The path of a photo file. None when the name is not the name of a photo file."""
    if not FILE_NAME.fullmatch(file_name):
        return None
    path = folder / file_name
    return path if path.is_file() else None


def tidy_caption(text: str) -> str | None:
    """One line of text, no longer than MAX_CAPTION. None for an empty caption."""
    caption = " ".join(text.split())[:MAX_CAPTION]
    return caption or None
