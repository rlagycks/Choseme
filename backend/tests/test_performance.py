from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from gorumi.accounts import Account
from gorumi.config import Settings
from gorumi.database import Base, Conversation, Database, RecommendationJob
from gorumi.main import create_app
from gorumi.personalization import preference_context
from gorumi.product_models import ConversationFeedback, Pet


class DummyRanker:
    ready = True

    def load(self):
        pass

    def info(self):
        return {"backend": "test-double", "model_id": "test-only"}

    def rank(self, question, candidates, context):
        return [candidate["id"] for candidate in candidates]


@pytest.fixture
def perf_env(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'perf.db'}",
        local_token="perf-test-only-development-token",
        enable_dev_auth=True,
        worker_interval=0.5,
    )
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)
    app = create_app(settings=settings, database=database, ranker=DummyRanker())
    with TestClient(app) as client:
        yield client, database, settings, {"Authorization": f"Bearer {settings.local_token}"}
    database.engine.dispose()


def _count_selects(engine):
    selects = []

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(engine, "before_cursor_execute", before_cursor_execute)
    return selects, lambda: event.remove(engine, "before_cursor_execute", before_cursor_execute)


def test_list_conversations_constant_queries(perf_env):
    client, database, settings, headers = perf_env
    empty_selects, detach = _count_selects(database.engine)
    try:
        empty_resp = client.get("/v1/conversations", headers=headers)
    finally:
        detach()
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"conversations": []}
    assert len(empty_selects) <= 3

    base_time = datetime(2026, 11, 28, 1, 0, tzinfo=UTC)
    with database.session.begin() as session:
        for idx in range(6):
            conv_id = str(uuid4())
            session.add(
                Conversation(
                    id=conv_id,
                    owner_id=settings.local_user_id,
                    state={},
                    created_at=base_time + timedelta(minutes=idx),
                )
            )
            session.flush()
            session.add(
                RecommendationJob(
                    id=str(uuid4()),
                    owner_id=settings.local_user_id,
                    conversation_id=conv_id,
                    fingerprint=f"fp-{idx}-a",
                    payload={"message": f"질문 {idx}"},
                    status="succeeded",
                    created_at=base_time + timedelta(minutes=idx, seconds=1),
                )
            )
            session.add(
                RecommendationJob(
                    id=str(uuid4()),
                    owner_id=settings.local_user_id,
                    conversation_id=conv_id,
                    fingerprint=f"fp-{idx}-b",
                    payload={"message": "후속 질문"},
                    status="needs_clarification" if idx % 2 else "succeeded",
                    created_at=base_time + timedelta(minutes=idx, seconds=2),
                )
            )

    selects, detach = _count_selects(database.engine)
    try:
        response = client.get("/v1/conversations", headers=headers)
    finally:
        detach()

    assert response.status_code == 200
    items = response.json()["conversations"]
    assert len(items) == 6
    assert items[0]["title"] == "질문 5"
    assert items[0]["status"] == "needs_clarification"
    assert items[1]["title"] == "질문 4"
    assert items[1]["status"] == "succeeded"
    assert len(selects) <= 3


def test_preference_context_constant_queries(perf_env):
    _, database, settings, _ = perf_env
    owner_id = settings.local_user_id
    with database.session.begin() as session:
        if session.get(Account, owner_id) is None:
            session.add(Account(id=owner_id))
            session.flush()
        session.add(
            Pet(
                owner_id=owner_id,
                name="고르미",
                temperament="calm",
                creation_fingerprint="fp",
                initial_answers={},
            )
        )
        for idx in range(6):
            conv_id = str(uuid4())
            session.add(Conversation(id=conv_id, owner_id=owner_id, state={}))
            session.flush()
            job_a = str(uuid4())
            job_b = str(uuid4())
            session.add(
                RecommendationJob(
                    id=job_a,
                    owner_id=owner_id,
                    conversation_id=conv_id,
                    fingerprint=f"p-{idx}-a",
                    payload={"message": "점심"},
                    status="succeeded",
                    result={"recommendation": {"name": "비빔밥", "tags": ["든든한"]}},
                )
            )
            session.add(
                RecommendationJob(
                    id=job_b,
                    owner_id=owner_id,
                    conversation_id=conv_id,
                    fingerprint=f"p-{idx}-b",
                    payload={"message": "저녁"},
                    status="succeeded",
                    result={"recommendation": {"name": "샐러드", "tags": ["가벼운"]}},
                )
            )
            session.add(
                ConversationFeedback(
                    conversation_id=conv_id,
                    owner_id=owner_id,
                    ratings={job_a: "like", job_b: "dislike"},
                    actual_choice="우동" if idx == 0 else None,
                    learning_included=True,
                )
            )

    selects, detach = _count_selects(database.engine)
    try:
        with database.session() as session:
            ctx = preference_context(session, owner_id)
    finally:
        detach()

    assert len(selects) <= 4
    assert ctx["has_preferences"] is True
    assert ctx["preferred_names"]["비빔밥"] == 5
    assert ctx["preferred_names"]["샐러드"] == -5
    assert ctx["preferred_names"]["우동"] == 2
    assert ctx["preferred_tags"]["든든한"] == 5
    assert ctx["preferred_tags"]["가벼운"] == -5


def test_database_write_lock_is_dialect_aware(tmp_path, monkeypatch):
    db = Database(f"sqlite:///{tmp_path / 'lock.db'}")
    try:
        assert db.write_lock() is db._sqlite_lock
        with db.write_lock():
            pass
        monkeypatch.setattr(db.engine.dialect, "name", "postgresql")
        lock = db.write_lock()
        assert isinstance(lock, nullcontext)
        with lock:
            pass
    finally:
        db.engine.dispose()
