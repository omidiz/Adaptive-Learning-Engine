"""Decks and importing items into them."""

import hashlib
import random
import unicodedata
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ale.content.importers import ParsedItem
from ale.db.models import Deck, Domain, ExperimentAssignment, Item, MemoryState

EXPERIMENT_ARMS = ("fsrs", "sm2")
DEFAULT_SCHEDULER = "fsrs"


@dataclass(frozen=True)
class ImportResult:
    deck: Deck
    imported: int
    duplicates: int


@dataclass(frozen=True)
class DeckSummary:
    id: int
    name: str
    domain: str
    items: int
    started: int
    due: int


def import_items(
    session: Session,
    user_id: int,
    deck_name: str,
    domain: Domain,
    parsed: list[ParsedItem],
    *,
    experiment_enabled: bool,
    rng: random.Random | None = None,
) -> ImportResult:
    """Add items to a deck, creating it if needed. Existing items are left untouched."""
    deck = lock_deck(session, user_id, deck_name, domain)
    seen = set(session.scalars(select(Item.content_hash).where(Item.deck_id == deck.id)))
    new: list[Item] = []
    for item in parsed:
        digest = _content_hash(item)
        if digest not in seen:
            seen.add(digest)
            new.append(
                Item(
                    deck_id=deck.id,
                    question_type=item.question_type,
                    prompt=item.prompt,
                    answer=item.answer,
                    content_hash=digest,
                )
            )

    if experiment_enabled:
        schedulers = _balanced_arms(len(new), rng or random.SystemRandom())
        propensity = 1 / len(EXPERIMENT_ARMS)
    else:
        schedulers = [DEFAULT_SCHEDULER] * len(new)
        propensity = 1.0
    for item, scheduler in zip(new, schedulers, strict=True):
        item.assignment = ExperimentAssignment(scheduler=scheduler, propensity=propensity)

    session.add_all(new)
    session.flush()
    return ImportResult(deck=deck, imported=len(new), duplicates=len(parsed) - len(new))


def lock_deck(session: Session, user_id: int, name: str, domain: Domain) -> Deck:
    """The deck with this name, created if needed.

    The lock serialises concurrent imports into one deck, so duplicate checks hold.
    """
    session.execute(
        insert(Deck)
        .values(user_id=user_id, name=name, domain=domain)
        .on_conflict_do_nothing(index_elements=["user_id", "name"])
    )
    return session.scalars(
        select(Deck).where(Deck.user_id == user_id, Deck.name == name).with_for_update()
    ).one()


def list_decks(session: Session, user_id: int, now: datetime) -> list[DeckSummary]:
    rows = session.execute(
        select(
            Deck.id,
            Deck.name,
            Deck.domain,
            func.count(Item.id),
            func.count(MemoryState.item_id),
            func.count(MemoryState.item_id).filter(MemoryState.due_at <= now),
        )
        .outerjoin(Item, Item.deck_id == Deck.id)
        .outerjoin(MemoryState, MemoryState.item_id == Item.id)
        .where(Deck.user_id == user_id)
        .group_by(Deck.id)
        .order_by(Deck.name)
    )
    return [DeckSummary(*row) for row in rows]


def _balanced_arms(count: int, rng: random.Random) -> list[str]:
    """Shuffle within small blocks, so arms stay balanced along the file.

    Neighbouring items tend to share a topic and are learned on the same day; a
    plain coin flip could give one scheduler most of a hard chapter.
    """
    arms: list[str] = []
    while len(arms) < count:
        block = list(EXPERIMENT_ARMS)
        rng.shuffle(block)
        arms += block
    return arms[:count]


def _content_hash(item: ParsedItem) -> str:
    text = "\x1f".join((item.prompt, item.answer))
    return hashlib.sha256(unicodedata.normalize("NFC", text).encode()).hexdigest()
