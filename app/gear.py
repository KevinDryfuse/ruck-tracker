"""Questions the pages ask about gear."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import KIND_OTHER, KIND_PACK, KIND_SHOES, Gear, Ruck
from app.rucks import NEWEST_FIRST, last_pack_weight
from app.units import meters_to_miles

KIND_NAMES = {KIND_SHOES: "Shoes", KIND_PACK: "Pack", KIND_OTHER: "Other"}
KIND_ORDER = {KIND_SHOES: 0, KIND_PACK: 1, KIND_OTHER: 2}

POUNDS_IN_A_TON = 2000.0


@dataclass(frozen=True)
class Wear:
    """What the log says about one pair of shoes."""

    rucks: int = 0
    miles: float = 0.0
    last_day: date | None = None


@dataclass(frozen=True)
class Pair:
    """One pair of shoes with its miles."""

    gear: Gear
    wear: Wear

    @property
    def miles(self) -> float:
        """The miles before the log, plus the miles in the log."""
        return self.gear.start_miles + self.wear.miles

    @property
    def miles_left(self) -> float | None:
        """The miles the pair has left. Below zero when the pair is past its life. None with no life set."""
        if self.gear.life_miles is None:
            return None
        return self.gear.life_miles - self.miles

    @property
    def life_share(self) -> float | None:
        """How much of its life the pair has used, from 0 to 100. None with no life set."""
        if not self.gear.life_miles:
            return None
        return min(self.miles / self.gear.life_miles, 1.0) * 100


@dataclass(frozen=True)
class PackStats:
    # The pack weight of the newest ruck that has one.
    now_lb: float | None
    # The newest ruck with the heaviest pack.
    heaviest: Ruck | None
    # The pack weight times the miles, added up for each ruck.
    ton_miles: float


@dataclass(frozen=True)
class Shelf:
    """What the gear page shows."""

    pairs: list[Pair]
    items: list[Gear]
    retired_pairs: list[Pair]
    retired_items: list[Gear]
    pack: PackStats

    @property
    def empty(self) -> bool:
        has_gear = self.pairs or self.items or self.retired_pairs or self.retired_items
        return not has_gear and self.pack.now_lb is None


def shelf_order(gear: Gear) -> tuple:
    """Gear in use first. Then shoes, packs and the rest. The pair worn now leads, then the newest first day."""
    started = gear.started_on.toordinal() if gear.started_on else 0
    return (gear.retired, KIND_ORDER.get(gear.kind, 9), not gear.worn_now, -started, gear.id)


def all_gear(session: Session) -> list[Gear]:
    return sorted(session.scalars(select(Gear)), key=shelf_order)


def get_gear(session: Session, gear_id: int) -> Gear | None:
    return session.get(Gear, gear_id)


def wear_by_pair(session: Session) -> dict[int, Wear]:
    """Count the rucks and the miles of each pair. The key is the id of the pair."""
    rows = session.execute(
        select(Ruck.shoes_id, func.count(), func.sum(Ruck.distance_m), func.max(Ruck.local_date))
        .where(Ruck.shoes_id.is_not(None))
        .group_by(Ruck.shoes_id)
    )
    return {
        shoes_id: Wear(rucks=count, miles=meters_to_miles(total_m or 0.0), last_day=last_day)
        for shoes_id, count, total_m, last_day in rows
    }


def with_wear(session: Session, gear: list[Gear]) -> list[Pair]:
    wear = wear_by_pair(session)
    return [Pair(gear=item, wear=wear.get(item.id, Wear())) for item in gear]


def pack_stats(session: Session) -> PackStats:
    has_weight = Ruck.pack_weight_lb.is_not(None)
    heaviest = session.scalars(
        select(Ruck).where(has_weight).order_by(Ruck.pack_weight_lb.desc(), *NEWEST_FIRST).limit(1)
    ).first()
    pound_meters = session.scalar(select(func.sum(Ruck.pack_weight_lb * Ruck.distance_m)).where(has_weight))
    return PackStats(
        now_lb=last_pack_weight(session),
        heaviest=heaviest,
        ton_miles=meters_to_miles(pound_meters or 0.0) / POUNDS_IN_A_TON,
    )


def build_shelf(session: Session) -> Shelf:
    gear = all_gear(session)
    pairs = with_wear(session, [item for item in gear if item.kind == KIND_SHOES])
    items = [item for item in gear if item.kind != KIND_SHOES]
    return Shelf(
        pairs=[pair for pair in pairs if not pair.gear.retired],
        items=[item for item in items if not item.retired],
        retired_pairs=[pair for pair in pairs if pair.gear.retired],
        retired_items=[item for item in items if item.retired],
        pack=pack_stats(session),
    )


def pairs_to_pick(session: Session, keep_id: int | None = None) -> list[Gear]:
    """The pairs a ruck can have: each pair in use, and the pair the ruck has now."""
    in_use = Gear.retired_on.is_(None)
    if keep_id is not None:
        in_use = in_use | (Gear.id == keep_id)
    found = session.scalars(select(Gear).where(Gear.kind == KIND_SHOES, in_use))
    return sorted(found, key=shelf_order)


def pair_for_day(session: Session, day: date) -> Gear | None:
    """The pair a new ruck gets: the pair worn now, when the day is not before its first day."""
    worn = session.scalars(
        select(Gear).where(Gear.kind == KIND_SHOES, Gear.worn_now.is_(True), Gear.retired_on.is_(None)).limit(1)
    ).first()
    if worn is None or (worn.started_on is not None and day < worn.started_on):
        return None
    return worn


def wear_only(session: Session, gear: Gear) -> None:
    """Make this pair the one worn now. No other pair keeps the mark."""
    session.execute(update(Gear).where(Gear.id != gear.id).values(worn_now=False))


def put_on_bare_rucks(session: Session, gear: Gear) -> int:
    """Give the pair to each ruck that has none, from its first day to its last. Return how many."""
    if gear.started_on is None:
        return 0
    days = [Ruck.local_date >= gear.started_on]
    if gear.retired_on is not None:
        days.append(Ruck.local_date <= gear.retired_on)
    result = session.execute(update(Ruck).where(Ruck.shoes_id.is_(None), *days).values(shoes_id=gear.id))
    return result.rowcount


def take_off_rucks(session: Session, gear_id: int) -> None:
    """Clear the pair from each ruck. The app runs this before it deletes the pair."""
    session.execute(update(Ruck).where(Ruck.shoes_id == gear_id).values(shoes_id=None))
