"""The small pictures on a line of a list: the map of the route, then the first photos.

They show a visitor what is on the page of a ruck before the visitor opens it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Photo, Ruck
from app.sketch import SmallMap, small_maps

# A line has room for this many square pictures.
ROOM = 4
# A map that is this much wider than it is high takes the room of two pictures.
WIDE = 1.3


@dataclass(frozen=True)
class Peek:
    """The small pictures of one ruck."""

    # The small map of the route. None unless the desk shared the route.
    map: SmallMap | None
    # The first photos.
    photos: tuple[Photo, ...]
    # How many photos the line leaves out.
    more: int


def room_for_photos(small: SmallMap | None) -> int:
    if small is None:
        return ROOM
    return ROOM - (2 if small.width > WIDE * small.height else 1)


def peeks(session: Session, rucks: Sequence[Ruck], settings: Settings) -> dict[int, Peek]:
    """The small pictures of each ruck that has some, by the id of the ruck."""
    ids = [ruck.id for ruck in rucks]
    if not ids:
        return {}
    maps = small_maps(session, ids, settings)
    photos: dict[int, list[Photo]] = {}
    # One question for the photos of each ruck in the list.
    for photo in session.scalars(
        select(Photo).where(Photo.ruck_id.in_(ids)).order_by(Photo.ruck_id, Photo.position, Photo.id)
    ):
        photos.setdefault(photo.ruck_id, []).append(photo)

    found: dict[int, Peek] = {}
    for ruck_id in ids:
        small = maps.get(ruck_id)
        taken = photos.get(ruck_id, [])
        if small is None and not taken:
            continue
        room = room_for_photos(small)
        found[ruck_id] = Peek(map=small, photos=tuple(taken[:room]), more=max(0, len(taken) - room))
    return found
