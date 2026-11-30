"""Server-owned idempotent growth ledger, with immutable daily issuance consumption."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from gorumi.accounts import Account
from gorumi.database import utcnow
from gorumi.product_models import GrowthEvent, Pet

KST = ZoneInfo("Asia/Seoul")
DAILY_CAP = 10


def kst_date(now: datetime | None = None) -> str:
    dt = now or utcnow()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(KST).date().isoformat()


def lock_account(session, owner_id: str):
    return session.scalar(select(Account).where(Account.id == owner_id).with_for_update())


def set_reward(session, owner_id, source, source_id, component, valid, *, included=True, now=None):
    """Apply current validity. Never delete receipts or reset a capped decision."""
    now = now or utcnow()
    if lock_account(session, owner_id) is None or session.get(Pet, owner_id) is None:
        return
    event = session.scalar(select(GrowthEvent).where(
        GrowthEvent.owner_id == owner_id, GrowthEvent.source == source,
        GrowthEvent.source_id == source_id, GrowthEvent.component == component,
    ))
    if event is None:
        if not valid:
            return
        event = GrowthEvent(id=str(uuid4()), owner_id=owner_id, source=source,
                            source_id=source_id, component=component,
                            awarded=False, active=False, decided=False)
        session.add(event)
    eligible = bool(valid and included)
    if eligible and not event.decided:
        day = kst_date(now)
        consumed = session.scalar(select(func.count()).select_from(GrowthEvent).where(
            GrowthEvent.owner_id == owner_id, GrowthEvent.awarded.is_(True),
            GrowthEvent.awarded_date == day,
        ))
        event.decided = True
        event.awarded = consumed < DAILY_CAP
        event.awarded_date = day if event.awarded else None
    event.active = bool(eligible and event.awarded)
    session.flush()


def revoke_source(session, owner_id: str, source: str, source_id: str):
    lock_account(session, owner_id)
    for event in session.scalars(select(GrowthEvent).where(
        GrowthEvent.owner_id == owner_id, GrowthEvent.source == source,
        GrowthEvent.source_id == source_id,
    )):
        event.active = False
    session.flush()


def growth_summary(session, owner_id: str, now=None) -> dict:
    score = session.scalar(select(func.count()).select_from(GrowthEvent).where(
        GrowthEvent.owner_id == owner_id, GrowthEvent.active.is_(True),
        GrowthEvent.awarded.is_(True),
    ))
    used = session.scalar(select(func.count()).select_from(GrowthEvent).where(
        GrowthEvent.owner_id == owner_id, GrowthEvent.awarded.is_(True),
        GrowthEvent.awarded_date == kst_date(now),
    ))
    return {"score": score, "today_earned": used, "daily_cap": DAILY_CAP,
            "stage": "adult" if score >= 100 else "child" if score >= 30 else "baby",
            "next_stage_at": None if score >= 100 else 100 if score >= 30 else 30}
