from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi import HTTPException
from fastapi.testclient import TestClient

from alembic import command
from gorumi.config import Settings
from gorumi.database import Base, Database
from gorumi.main import create_app


class ReadyRanker:
    ready = True

    def load(self):
        pass

    def info(self):
        return {"backend": "test-double", "model_id": "test-only"}

    def rank(self, question, candidates, context):
        return [candidate["id"] for candidate in candidates]


@pytest.fixture
def product_env(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'product.db'}",
        local_token="product-test-only-development-key",
        enable_dev_auth=True,
        google_client_id="test-web-client",
        worker_interval=0.01,
    )
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)
    now = [datetime(2026, 11, 28, 3, 0, tzinfo=UTC)]
    tokens = {}

    def verify(provider, token):
        value = tokens.get(token)
        if value is None or value[0] != provider:
            raise HTTPException(401, "invalid proof")
        return value[1]

    app = create_app(
        settings=settings,
        database=database,
        ranker=ReadyRanker(),
        identity_verifier=verify,
        clock=lambda: now[0],
    )
    with TestClient(app) as client:
        dev = client.post(
            "/v1/auth/development",
            headers={"Authorization": f"Bearer {settings.local_token}"},
            json={"profile": "product-tester"},
        ).json()
        headers = {"Authorization": f"Bearer {dev['access_token']}"}
        yield client, database, headers, now
    database.engine.dispose()


def wait_job(client, request_id, headers):
    for _ in range(150):
        response = client.get(f"/v1/requests/{request_id}", headers=headers)
        assert response.status_code == 200
        if response.json()["status"] not in {"queued", "running"}:
            return response.json()
        time.sleep(0.01)
    pytest.fail("recommendation job did not finish")


def test_alembic_migrations_upgrade_and_downgrade(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'alembic.db'}"
    monkeypatch.setenv("GORUMI_DATABASE_URL", db_url)
    monkeypatch.setenv("GORUMI_LOCAL_TOKEN", "alembic-test-only-development-key")
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_pet_lifecycle_and_initial_answers(product_env):
    client, _, headers, now = product_env
    profile = client.get("/v1/profile", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["pet"] is None
    assert len(profile.json()["initial_questions"]) == 5

    create_payload = {
        "name": "고르미",
        "temperament": "calm",
        "answers": {"meal": "warm", "place": "home"},
        "age_confirmed": True,
    }
    created = client.post("/v1/pet", json=create_payload, headers=headers)
    assert created.status_code == 200
    assert created.json()["pet"]["name"] == "고르미"
    assert created.json()["pet"]["score"] == 2

    # Idempotent replay succeeds; conflicting recreation returns 409.
    assert client.post("/v1/pet", json=create_payload, headers=headers).status_code == 200
    assert (
        client.post(
            "/v1/pet",
            json={
                "name": "다른펫",
                "temperament": "curious",
                "answers": {},
                "age_confirmed": True,
            },
            headers=headers,
        ).status_code
        == 409
    )

    renamed = client.patch("/v1/pet", json={"name": "청자"}, headers=headers)
    assert renamed.status_code == 200
    assert renamed.json()["pet"]["name"] == "청자"

    # Same KST day allows editing/clearing; next KST day locks answered question.
    cleared = client.put("/v1/initial-answers/place", json={"option_id": None}, headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["pet"]["score"] == 1

    now[0] += timedelta(days=1)
    late_edit = client.put(
        "/v1/initial-answers/meal", json={"option_id": "light"}, headers=headers
    )
    assert late_edit.status_code == 409
    # Unanswered question can still be answered on a later day.
    later = client.put("/v1/initial-answers/company", json={"option_id": "alone"}, headers=headers)
    assert later.status_code == 200
    assert later.json()["pet"]["score"] == 2


def test_daily_questions_open_reactions_learning_and_delete(product_env):
    client, _, headers, now = product_env
    client.post(
        "/v1/pet",
        json={
            "name": "고르미",
            "temperament": "curious",
            "answers": {},
            "age_confirmed": True,
        },
        headers=headers,
    )

    daily = client.get("/v1/daily-questions", headers=headers)
    assert daily.status_code == 200
    data = daily.json()
    assert data["total"] == 3
    assert data["completed"] == 0
    first_id = data["questions"][0]["id"]
    second_id = data["questions"][1]["id"]

    # Opening persists pet answer with 0 growth points.
    opened = client.post(f"/v1/daily-questions/{first_id}/open", headers=headers)
    assert opened.status_code == 200
    assert opened.json()["pet_answer"] is not None
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 0

    # Rating & answer each award +1.
    rated = client.put(
        f"/v1/daily-questions/{first_id}/reactions",
        json={"kind": "rating", "value": "like"},
        headers=headers,
    )
    assert rated.status_code == 200
    assert rated.json()["completed"] is True
    answered = client.put(
        f"/v1/daily-questions/{first_id}/reactions",
        json={"kind": "answer", "value": "산책하기"},
        headers=headers,
    )
    assert answered.status_code == 200
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 2

    # Excluding from learning revokes points; reincluding restores them.
    excluded = client.put(
        f"/v1/daily-questions/{first_id}/learning",
        json={"included": False},
        headers=headers,
    )
    assert excluded.status_code == 200
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 0

    included = client.put(
        f"/v1/daily-questions/{first_id}/learning",
        json={"included": True},
        headers=headers,
    )
    assert included.status_code == 200
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 2

    # Next day requires confirm_late for first-ever reaction and forbids edits afterwards.
    now[0] += timedelta(days=1)
    client.post(f"/v1/daily-questions/{second_id}/open", headers=headers)
    without_confirm = client.put(
        f"/v1/daily-questions/{second_id}/reactions",
        json={"kind": "rating", "value": "neutral", "confirm_late": False},
        headers=headers,
    )
    assert without_confirm.status_code == 409
    with_confirm = client.put(
        f"/v1/daily-questions/{second_id}/reactions",
        json={"kind": "rating", "value": "neutral", "confirm_late": True},
        headers=headers,
    )
    assert with_confirm.status_code == 200
    assert with_confirm.json()["rating_editable"] is False

    # Deleting removes content and revokes points without replacing the slot.
    assert client.delete(f"/v1/daily-questions/{first_id}", headers=headers).status_code == 204
    assert client.get(f"/v1/daily-questions/{first_id}", headers=headers).status_code == 404
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 1


def test_conversation_rewards_feedback_learning_and_delete(product_env):
    client, _, headers, _ = product_env
    client.post(
        "/v1/pet",
        json={
            "name": "고르미",
            "temperament": "practical",
            "answers": {},
            "age_confirmed": True,
        },
        headers=headers,
    )

    rid1 = str(uuid4())
    conv = client.post(
        "/v1/conversations",
        json={"request_id": rid1, "message": "간단한 저녁 추천해 줘"},
        headers=headers,
    ).json()
    cid = conv["conversation_id"]
    res1 = wait_job(client, rid1, headers)
    assert res1["status"] == "succeeded"
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 1

    # Another recommendation in the same conversation gives 0 additional points.
    rid2 = str(uuid4())
    client.post(
        f"/v1/conversations/{cid}/requests",
        json={"request_id": rid2, "action": "another"},
        headers=headers,
    )
    res2 = wait_job(client, rid2, headers)
    assert res2["status"] == "succeeded"
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 1

    # Rating & actual choice add +1 each.
    assert (
        client.put(
            f"/v1/conversations/{cid}/ratings/{rid1}",
            json={"value": "like"},
            headers=headers,
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/v1/conversations/{cid}/actual-choice",
            json={"value": "우동"},
            headers=headers,
        ).status_code
        == 200
    )
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 3

    listed = client.get("/v1/conversations", headers=headers).json()["conversations"]
    assert len(listed) == 1 and listed[0]["id"] == cid

    assert client.delete(f"/v1/conversations/{cid}", headers=headers).status_code == 204
    assert client.get(f"/v1/conversations/{cid}", headers=headers).status_code == 404
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 0
