from datetime import UTC, datetime, timedelta

import pytest

from gorumi.accounts import Account
from gorumi.database import Base, Database
from gorumi.growth import growth_summary, set_reward
from gorumi.product_models import Pet


@pytest.fixture
def db(tmp_path):
    database = Database(f"sqlite:///{tmp_path / 'growth.db'}")
    Base.metadata.create_all(database.engine)
    with database.session.begin() as session:
        session.add(Account(id="owner"))
        session.flush()
        session.add(Pet(owner_id="owner", name="고르미", temperament="calm"))
    yield database
    database.engine.dispose()


def test_cap_revoke_restore_and_capped_never_roll_over(db):
    now = datetime(2026, 11, 28, 14, 59, tzinfo=UTC)
    with db.session.begin() as session:
        for i in range(11):
            set_reward(session, "owner", "initial", str(i), "answer", True, now=now)
        assert growth_summary(session, "owner", now)["score"] == 10
        set_reward(session, "owner", "initial", "0", "answer", False, now=now)
        value = growth_summary(session, "owner", now)
        assert (value["score"], value["today_earned"]) == (9, 10)
        set_reward(session, "owner", "initial", "11", "answer", True, now=now)
        assert growth_summary(session, "owner", now)["score"] == 9
        tomorrow = now + timedelta(minutes=2)
        set_reward(session, "owner", "initial", "0", "answer", True, now=tomorrow)
        set_reward(session, "owner", "initial", "10", "answer", True, now=tomorrow)
        value = growth_summary(session, "owner", tomorrow)
        assert (value["score"], value["today_earned"]) == (10, 0)


def test_deferred_reward_is_first_decided_on_reinclude(db):
    now = datetime(2026, 11, 28, 14, 59, tzinfo=UTC)
    with db.session.begin() as session:
        set_reward(session, "owner", "daily", "q", "rating", True, included=False, now=now)
        assert growth_summary(session, "owner", now)["score"] == 0
        tomorrow = now + timedelta(minutes=2)
        set_reward(session, "owner", "daily", "q", "rating", True, now=tomorrow)
        assert growth_summary(session, "owner", tomorrow)["score"] == 1
        assert growth_summary(session, "owner", tomorrow)["today_earned"] == 1
        set_reward(session, "owner", "daily", "q", "rating", True, now=tomorrow)
        assert growth_summary(session, "owner", tomorrow)["score"] == 1


@pytest.mark.parametrize(
    "count,stage,next_at",
    [
        (0, "baby", 30),
        (29, "baby", 30),
        (30, "child", 100),
        (99, "child", 100),
        (100, "adult", None),
    ],
)
def test_stage_boundaries(db, count, stage, next_at):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with db.session.begin() as session:
        for i in range(count):
            reward_time = now + timedelta(days=i // 10)
            set_reward(session, "owner", "ask", str(i), "recommendation", True, now=reward_time)
        value = growth_summary(session, "owner", now)
        assert value["stage"] == stage
        assert value["next_stage_at"] == next_at
