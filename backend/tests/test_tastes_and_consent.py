from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from alembic import command
from gorumi.auth import VerifiedIdentity
from gorumi.config import Settings
from gorumi.database import Base, Conversation, Database, RecommendationJob
from gorumi.growth import kst_date
from gorumi.main import create_app
from gorumi.personalization import learned_tastes, preference_context
from gorumi.product_models import DailyQuestion, GrowthEvent, Pet, PreferenceCorrection


class ReadyRanker:
    ready = True

    def load(self):
        pass

    def info(self):
        return {"backend": "test-double", "model_id": "test-only"}

    def rank(self, question, candidates, context):
        return [candidate["id"] for candidate in candidates]


class StaticRecommender:
    def __init__(self, rec_name="우동", rec_tags=None):
        self.rec_name = rec_name
        self.rec_tags = rec_tags if rec_tags is not None else ["따뜻한", "간단한"]

    def recommend(
        self, *, message, state, action="message", candidates=None, skip_clarification=False
    ):
        return {
            "status": "succeeded",
            "reply": f"{self.rec_name} 어때요?",
            "recommendation": {
                "id": "rec-1",
                "name": self.rec_name,
                "tags": list(self.rec_tags),
            },
            "state": state,
            "metadata": {"backend": "test-double"},
        }


@pytest.fixture
def env(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'tastes.db'}",
        local_token="tastes-test-only-development-key",
        enable_dev_auth=True,
        google_client_id="test-web-client",
        worker_interval=0.01,
    )
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)
    now = [datetime(2026, 11, 30, 3, 0, tzinfo=UTC)]
    tokens = {}

    def verify(provider, token):
        value = tokens.get(token)
        if value is None or value[0] != provider:
            raise HTTPException(401, "invalid proof")
        return value[1]

    recommender = StaticRecommender()
    app = create_app(
        settings=settings,
        database=database,
        ranker=ReadyRanker(),
        recommender=recommender,
        identity_verifier=verify,
        clock=lambda: now[0],
    )
    with TestClient(app) as client:
        challenge = client.post("/v1/auth/challenges").json()
        tok = str(uuid4())
        tokens[tok] = ("google", VerifiedIdentity("alice-sub", challenge["nonce"]))
        auth_res = client.post(
            "/v1/auth/exchange",
            json={"provider": "google", "token": tok, "challenge_id": challenge["challenge_id"]},
        ).json()
        headers = {"Authorization": f"Bearer {auth_res['access_token']}"}
        yield client, database, headers, now, tokens, auth_res["user_id"], recommender
    database.engine.dispose()


def wait_job(client, request_id, headers):
    for _ in range(150):
        response = client.get(f"/v1/requests/{request_id}", headers=headers)
        assert response.status_code == 200
        if response.json()["status"] not in {"queued", "running"}:
            return response.json()
        time.sleep(0.01)
    pytest.fail("recommendation job did not finish")


def test_age_confirmation_and_consent_lifecycle(env):
    client, database, headers, now, _, owner_id, _ = env

    # Must provide age_confirmed (no implicit default)
    missing_age = client.post(
        "/v1/pet",
        json={"name": "고르미", "temperament": "calm", "answers": {}},
        headers=headers,
    )
    assert missing_age.status_code == 422

    # Must confirm age >= 14
    rejected = client.post(
        "/v1/pet",
        json={
            "name": "고르미",
            "temperament": "calm",
            "answers": {},
            "age_confirmed": False,
            "shared_training_consent": False,
        },
        headers=headers,
    )
    assert rejected.status_code == 422
    assert "만 14세 이상만 이용할 수 있어요." in str(rejected.json())

    # Consent endpoint requires pet
    assert (
        client.put(
            "/v1/consent",
            json={"shared_training_consent": True},
            headers=headers,
        ).status_code
        == 409
    )

    # Create pet with required age_confirmed and default shared_training_consent=False
    created = client.post(
        "/v1/pet",
        json={
            "name": "고르미",
            "temperament": "calm",
            "answers": {},
            "age_confirmed": True,
        },
        headers=headers,
    )
    assert created.status_code == 200
    pet_json = created.json()["pet"]
    assert pet_json["age_confirmed"] is True
    assert pet_json["shared_training_consent"] is False

    # Profile, PATCH /v1/pet, PUT /v1/initial-answers include consent flags
    profile_pet = client.get("/v1/profile", headers=headers).json()["pet"]
    assert profile_pet["shared_training_consent"] is False
    assert (
        client.patch("/v1/pet", json={"name": "청자"}, headers=headers).json()["pet"][
            "age_confirmed"
        ]
        is True
    )
    assert (
        client.put(
            "/v1/initial-answers/meal", json={"option_id": "warm"}, headers=headers
        ).json()["pet"]["shared_training_consent"]
        is False
    )

    # Toggle consent on and off
    now[0] += timedelta(minutes=5)
    toggled_on = client.put(
        "/v1/consent",
        json={"shared_training_consent": True},
        headers=headers,
    )
    assert toggled_on.status_code == 200
    assert toggled_on.json()["pet"]["shared_training_consent"] is True
    assert toggled_on.json()["pet"]["age_confirmed"] is True

    with database.session() as session:
        pet = session.get(Pet, owner_id)
        assert pet is not None
        assert pet.shared_training_consent is True
        assert pet.consent_updated_at is not None

    now[0] += timedelta(minutes=5)
    toggled_off = client.put(
        "/v1/consent",
        json={"shared_training_consent": False},
        headers=headers,
    )
    assert toggled_off.status_code == 200
    assert toggled_off.json()["pet"]["shared_training_consent"] is False


def test_learned_tastes_threshold_evidence_meanings_and_removal(env):
    client, database, headers, _, _, owner_id, _ = env

    # Requires pet
    assert client.get("/v1/tastes", headers=headers).status_code == 409

    # Baby stage, 0 score, temperament calm -> empty tastes, never inferred from temperament
    client.post(
        "/v1/pet",
        json={
            "name": "고르미",
            "temperament": "calm",
            "answers": {"meal": "warm"},
            "age_confirmed": True,
        },
        headers=headers,
    )
    initial_only = client.get("/v1/tastes", headers=headers)
    assert initial_only.status_code == 200
    assert initial_only.json() == {
        "pet_temperament": "calm",
        "enough_evidence": False,
        "tastes": [],
        "corrected": [],
    }

    # Single actual_choice (+2 score, but only 1 evidence entry) -> still empty!
    rid1 = str(uuid4())
    conv1 = client.post(
        "/v1/conversations",
        json={"request_id": rid1, "message": "오늘 점심 추천해 줘"},
        headers=headers,
    ).json()
    cid1 = conv1["conversation_id"]
    wait_job(client, rid1, headers)
    client.put(
        f"/v1/conversations/{cid1}/actual-choice",
        json={"value": "우동"},
        headers=headers,
    )
    one_choice = client.get("/v1/tastes", headers=headers).json()
    assert one_choice["enough_evidence"] is False
    assert one_choice["tastes"] == []

    # Second distinct evidence for "따뜻한" and "우동": ask_rating like on rid1
    client.put(
        f"/v1/conversations/{cid1}/ratings/{rid1}",
        json={"value": "like"},
        headers=headers,
    )

    # Also add daily_answer and daily_rating evidence for tags
    daily = client.get("/v1/daily-questions", headers=headers).json()
    dq_id = daily["questions"][0]["id"]
    opened = client.post(f"/v1/daily-questions/{dq_id}/open", headers=headers).json()
    # Pick an option text or custom answer; seed daily option tags via DB for deterministic check
    with database.session.begin() as session:
        dq = session.get(DailyQuestion, dq_id)
        assert dq is not None
        dq.content = {
            "id": "custom",
            "prompt": "비 오는 날 따뜻한 게 끌리나요?",
            "options": [
                {"id": "1", "text": "따뜻한 차", "tags": ["따뜻한", "차분한"]},
                {"id": "2", "text": "시원한 주스", "tags": ["시원한"]},
            ],
        }
        dq.pet_answer = {"text": "따뜻한 차", "reason": "test", "backend": "test"}

    client.put(
        f"/v1/daily-questions/{dq_id}/reactions",
        json={"kind": "rating", "value": "like"},
        headers=headers,
    )
    client.put(
        f"/v1/daily-questions/{dq_id}/reactions",
        json={"kind": "answer", "value": "따뜻한 차"},
        headers=headers,
    )

    tastes_res = client.get("/v1/tastes", headers=headers).json()
    assert tastes_res["pet_temperament"] == "calm"
    assert tastes_res["enough_evidence"] is True
    by_key = {item["key"]: item for item in tastes_res["tastes"]}

    assert "tag:따뜻한" in by_key
    warm_ev = {ev["source_type"]: ev for ev in by_key["tag:따뜻한"]["evidence"]}
    assert set(warm_ev.keys()) == {"initial", "daily_answer", "daily_rating", "ask_rating"}
    assert warm_ev["initial"]["meaning"] == "초기 취향 질문에서 골랐어요"
    assert warm_ev["daily_answer"]["meaning"] == "이 상황에서 고르고 싶다고 답했어요"
    assert warm_ev["daily_rating"]["meaning"] == "오늘의 질문에서 펫의 답을 좋게 평가했어요"
    assert warm_ev["ask_rating"]["meaning"] == "추천을 좋게 평가했어요"

    assert "name:우동" in by_key
    udon_ev = {ev["source_type"]: ev for ev in by_key["name:우동"]["evidence"]}
    assert set(udon_ev.keys()) == {"ask_rating", "ask_actual_choice"}
    assert udon_ev["ask_actual_choice"]["meaning"] == "실제로 선택했다고 기록했어요"
    assert udon_ev["ask_actual_choice"]["question"] == "오늘 점심 추천해 줘"
    assert udon_ev["ask_actual_choice"]["detail"] == "우동"

    assert "name:따뜻한 차" in by_key
    assert len(by_key["name:따뜻한 차"]["evidence"]) == 2  # daily_answer + daily_rating

    # Dislike offsets positive signals: add 2 dislikes for "tag:차분한" -> net 0 -> excluded
    rid2 = str(uuid4())
    conv2 = client.post(
        "/v1/conversations",
        json={"request_id": rid2, "message": "휴식 추천"},
        headers=headers,
    ).json()
    cid2 = conv2["conversation_id"]
    wait_job(client, rid2, headers)
    with database.session.begin() as session:
        job2 = session.get(RecommendationJob, rid2)
        assert job2 is not None
        job2.result = {
            "status": "succeeded",
            "reply": "독서 어때요?",
            "recommendation": {"id": "rec-2", "name": "독서", "tags": ["차분한"]},
            "metadata": {},
        }
    client.put(
        f"/v1/conversations/{cid2}/ratings/{rid2}",
        json={"value": "dislike"},
        headers=headers,
    )
    # Also add another dislike in another job so net for 차분한 = +1 +1 -1 -1 = 0
    rid3 = str(uuid4())
    client.post(
        f"/v1/conversations/{cid2}/requests",
        json={"request_id": rid3, "action": "another"},
        headers=headers,
    )
    wait_job(client, rid3, headers)
    with database.session.begin() as session:
        job3 = session.get(RecommendationJob, rid3)
        assert job3 is not None
        job3.result = {
            "status": "succeeded",
            "reply": "명상 어때요?",
            "recommendation": {"id": "rec-3", "name": "명상", "tags": ["차분한"]},
            "metadata": {},
        }
    client.put(
        f"/v1/conversations/{cid2}/ratings/{rid3}",
        json={"value": "dislike"},
        headers=headers,
    )
    after_dislike = {
        item["key"] for item in client.get("/v1/tastes", headers=headers).json()["tastes"]
    }
    assert "tag:차분한" not in after_dislike

    # Excluding daily question removes name:따뜻한 차 (< 2 remaining evidence)
    client.put(
        f"/v1/daily-questions/{dq_id}/learning",
        json={"included": False},
        headers=headers,
    )
    after_exclude = {
        item["key"] for item in client.get("/v1/tastes", headers=headers).json()["tastes"]
    }
    assert "name:따뜻한 차" not in after_exclude

    # Deleting conversation removes name:우동
    client.delete(f"/v1/conversations/{cid1}", headers=headers)
    after_delete = client.get("/v1/tastes", headers=headers).json()
    assert after_delete["enough_evidence"] is False
    assert after_delete["tastes"] == []
    assert opened is not None


def test_taste_correction_restore_and_account_purge(env):
    client, database, headers, now, tokens, owner_id, _ = env

    client.post(
        "/v1/pet",
        json={
            "name": "고르미",
            "temperament": "calm",
            "answers": {"meal": "warm"},
            "age_confirmed": True,
        },
        headers=headers,
    )
    rid = str(uuid4())
    conv = client.post(
        "/v1/conversations",
        json={"request_id": rid, "message": "점심 메뉴 골라줘"},
        headers=headers,
    ).json()
    cid = conv["conversation_id"]
    wait_job(client, rid, headers)
    client.put(
        f"/v1/conversations/{cid}/ratings/{rid}",
        json={"value": "like"},
        headers=headers,
    )
    client.put(
        f"/v1/conversations/{cid}/actual-choice",
        json={"value": "우동"},
        headers=headers,
    )

    score_before = client.get("/v1/profile", headers=headers).json()["pet"]["score"]
    assert score_before == 4  # 1 initial + 3 ask

    # Invalid correction key returns 422 on both POST and DELETE
    assert (
        client.post(
            "/v1/tastes/corrections",
            json={"key": "invalid:따뜻한", "label": "bad"},
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.delete(
            "/v1/tastes/corrections",
            params={"key": "invalid"},
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.delete(
            "/v1/tastes/corrections",
            params={"key": "invalid:따뜻한"},
            headers=headers,
        ).status_code
        == 422
    )

    # Correct tag:따뜻한
    corrected = client.post(
        "/v1/tastes/corrections",
        json={"key": "tag:따뜻한", "label": "따뜻한 선택을 자주 좋아했어요"},
        headers=headers,
    )
    assert corrected.status_code == 200
    body = corrected.json()
    assert all(item["key"] != "tag:따뜻한" for item in body["tastes"])
    assert len(body["corrected"]) == 1
    assert body["corrected"][0]["key"] == "tag:따뜻한"
    assert body["corrected"][0]["corrected_at"] == kst_date(now[0])

    # Idempotent repeat does not duplicate
    repeat = client.post(
        "/v1/tastes/corrections",
        json={"key": "tag:따뜻한", "label": "따뜻한 선택을 자주 좋아했어요"},
        headers=headers,
    )
    assert repeat.status_code == 200
    assert len(repeat.json()["corrected"]) == 1

    # Excluded from preference_context without negation/inversion; records & growth untouched
    with database.session() as session:
        ctx = preference_context(session, owner_id)
        assert "따뜻한" not in ctx["preferred_tags"]
        assert ctx["preferred_names"]["우동"] == 3
        pet = session.get(Pet, owner_id)
        assert pet is not None and pet.initial_answers["meal"]["option_id"] == "warm"
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == score_before

    # Restore while evidence still exists -> comes back to tastes and preference_context
    restored = client.delete("/v1/tastes/corrections?key=tag:따뜻한", headers=headers)
    assert restored.status_code == 200
    assert restored.json()["corrected"] == []
    assert any(item["key"] == "tag:따뜻한" for item in restored.json()["tastes"])
    with database.session() as session:
        assert preference_context(session, owner_id)["preferred_tags"]["따뜻한"] > 0

    # Idempotent delete when absent
    assert (
        client.delete("/v1/tastes/corrections?key=tag:따뜻한", headers=headers).status_code
        == 200
    )

    # Correct name:우동, then delete the conversation so evidence disappears, then restore:
    # must NOT resurrect when evidence is gone!
    client.post(
        "/v1/tastes/corrections",
        json={"key": "name:우동", "label": "우동 관련 선택이 자주 보였어요"},
        headers=headers,
    )
    client.delete(f"/v1/conversations/{cid}", headers=headers)
    restored_gone = client.delete("/v1/tastes/corrections?key=name:우동", headers=headers)
    assert restored_gone.status_code == 200
    assert restored_gone.json()["corrected"] == []
    assert all(item["key"] != "name:우동" for item in restored_gone.json()["tastes"])

    # Add correction again and verify account deletion purges PreferenceCorrection + product rows
    client.post(
        "/v1/tastes/corrections",
        json={"key": "tag:따뜻한", "label": "따뜻한 선택을 자주 좋아했어요"},
        headers=headers,
    )
    challenge = client.post("/v1/auth/challenges").json()
    tok = str(uuid4())
    tokens[tok] = ("google", VerifiedIdentity("alice-sub", challenge["nonce"]))
    del_resp = client.request(
        "DELETE",
        "/v1/auth/account",
        headers=headers,
        json={
            "provider": "google",
            "token": tok,
            "challenge_id": challenge["challenge_id"],
            "confirm": True,
        },
    )
    assert del_resp.status_code == 204
    with database.session() as session:
        assert (
            session.scalars(
                select(PreferenceCorrection).where(PreferenceCorrection.owner_id == owner_id)
            ).all()
            == []
        )
        assert (
            session.scalars(
                select(GrowthEvent).where(GrowthEvent.owner_id == owner_id)
            ).all()
            == []
        )
        assert session.get(Pet, owner_id) is None
        assert session.scalars(select(Conversation)).all() == []


def test_learned_tastes_ignores_missing_pet_safely(env):
    _, database, _, _, _, _, _ = env
    with database.session() as session:
        res = learned_tastes(session, "non-existent-owner")
        assert res == {
            "pet_temperament": None,
            "enough_evidence": False,
            "tastes": [],
            "corrected": [],
        }


def test_alembic_0004_columns_and_table_exist(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'mig0004.db'}"
    monkeypatch.setenv("GORUMI_DATABASE_URL", db_url)
    monkeypatch.setenv("GORUMI_LOCAL_TOKEN", "alembic-test-only-development-key")
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    command.upgrade(cfg, "head")
    db = Database(db_url)
    try:
        insp = inspect(db.engine)
        pet_cols = {c["name"] for c in insp.get_columns("pets")}
        assert {"age_confirmed", "shared_training_consent", "consent_updated_at"} <= pet_cols
        assert "preference_corrections" in insp.get_table_names()
    finally:
        db.engine.dispose()

    command.downgrade(cfg, "0003_product")
    db = Database(db_url)
    try:
        insp = inspect(db.engine)
        pet_cols = {c["name"] for c in insp.get_columns("pets")}
        assert not ({"age_confirmed", "shared_training_consent", "consent_updated_at"} & pet_cols)
        assert "preference_corrections" not in insp.get_table_names()
    finally:
        db.engine.dispose()

    command.upgrade(cfg, "head")


def test_long_multiline_free_text_taste_correction_and_restore(env):
    client, _, headers, _, _, _, _ = env

    client.post(
        "/v1/pet",
        json={
            "name": "고르미",
            "temperament": "calm",
            "answers": {},
            "age_confirmed": True,
        },
        headers=headers,
    )

    line = "비 오는 날에는 따뜻한 국물 요리와 조용한 산책이 좋아요"
    long_multiline = "\n".join([line] * 4) + "\n" + "가" * (250 - 4 * (len(line) + 1))
    assert len(long_multiline) == 250
    assert "\n" in long_multiline

    # Submit the same 250-char multi-line free-text answer across two conversations
    for i in range(2):
        rid = str(uuid4())
        conv = client.post(
            "/v1/conversations",
            json={"request_id": rid, "message": f"오늘 추천 {i}"},
            headers=headers,
        ).json()
        cid = conv["conversation_id"]
        wait_job(client, rid, headers)
        res = client.put(
            f"/v1/conversations/{cid}/actual-choice",
            json={"value": long_multiline},
            headers=headers,
        )
        assert res.status_code == 200

    tastes_res = client.get("/v1/tastes", headers=headers)
    assert tastes_res.status_code == 200
    expected_key = f"name:{long_multiline}"
    matching = [item for item in tastes_res.json()["tastes"] if item["key"] == expected_key]
    assert len(matching) == 1
    expected_label = matching[0]["label"]

    # Correct the long multi-line taste -> 200 and excluded from tastes
    corrected = client.post(
        "/v1/tastes/corrections",
        json={"key": expected_key, "label": expected_label},
        headers=headers,
    )
    assert corrected.status_code == 200
    assert all(item["key"] != expected_key for item in corrected.json()["tastes"])
    assert any(item["key"] == expected_key for item in corrected.json()["corrected"])

    # Restore cleanly -> back in tastes
    restored = client.delete(
        "/v1/tastes/corrections",
        params={"key": expected_key},
        headers=headers,
    )
    assert restored.status_code == 200
    assert restored.json()["corrected"] == []
    assert any(item["key"] == expected_key for item in restored.json()["tastes"])
