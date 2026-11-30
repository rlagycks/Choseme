from __future__ import annotations

import time
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from gorumi.config import Settings
from gorumi.database import Base, Conversation, Database, RecommendationJob
from gorumi.main import create_app
from gorumi.pii import mask_pii
from gorumi.product_models import ConversationFeedback, DailyQuestion


class ReadyRanker:
    ready = True

    def load(self):
        pass

    def info(self):
        return {"backend": "test-double", "model_id": "test-only"}

    def rank(self, question, candidates, context):
        return [candidate["id"] for candidate in candidates]


class RecordingRecommender:
    def __init__(self):
        self.calls = []

    def recommend(
        self, *, message, state, action="message", candidates=None, skip_clarification=False
    ):
        self.calls.append({"message": message, "candidates": candidates})
        return {
            "status": "succeeded",
            "reply": "우동은 어때요?",
            "recommendation": {"id": "food-udon", "name": "우동", "tags": ["따뜻한"]},
            "state": state,
            "metadata": {"backend": "test-double"},
        }


@pytest.fixture
def pii_env(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'pii.db'}",
        local_token="pii-test-only-development-key",
        enable_dev_auth=True,
        worker_interval=0.01,
    )
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)
    now = datetime(2026, 11, 30, 3, 0, tzinfo=UTC)
    recommender = RecordingRecommender()
    app = create_app(
        settings=settings,
        database=database,
        ranker=ReadyRanker(),
        recommender=recommender,
        clock=lambda: now,
    )
    with TestClient(app) as client:
        dev = client.post(
            "/v1/auth/development",
            headers={"Authorization": f"Bearer {settings.local_token}"},
            json={"profile": "pii-tester"},
        ).json()
        headers = {"Authorization": f"Bearer {dev['access_token']}"}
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
        yield client, database, headers, recommender
    database.engine.dispose()


def wait_job(client, request_id, headers):
    for _ in range(150):
        response = client.get(f"/v1/requests/{request_id}", headers=headers)
        assert response.status_code == 200
        if response.json()["status"] not in {"queued", "running"}:
            return response.json()
        time.sleep(0.01)
    pytest.fail("recommendation job did not finish")


def test_mask_pii_handles_none_and_all_pii_types():
    assert mask_pii(None) is None
    assert mask_pii("") == ""

    assert mask_pii("이메일은 user.name+1@sub.example.co.kr 입니다") == "이메일은 [이메일] 입니다"
    assert mask_pii("메일:test@domain.com으로") == "메일:[이메일]으로"

    for phone in [
        "010-1234-5678",
        "010 1234 5678",
        "010.1234.5678",
        "01012345678",
        "011-123-4567",
        "02-123-4567",
        "02-1234-5678",
        "0212345678",
        "031-123-4567",
        "064.1234.5678",
        "070 1234 5678",
        "+82-10-1234-5678",
        "+82 10 1234 5678",
        "+82-010-1234-5678",
        "+82 010 1234 5678",
        "0507-1234-5678",
    ]:
        assert mask_pii(f"연락처:{phone}확인") == "연락처:[연락처]확인"

    assert mask_pii("문의 +82-10-1234-5678") == "문의 [연락처]"
    assert mask_pii("안심번호 0507-1234-5678 주세요") == "안심번호 [연락처] 주세요"

    assert mask_pii("주민번호 900101-1234567") == "주민번호 [개인정보]"
    assert mask_pii("주민번호9001012234567확인") == "주민번호[개인정보]확인"
    assert mask_pii("외국인/신규 021231-4567890") == "외국인/신규 [개인정보]"
    # Digit boundary and gender-digit guards
    assert mask_pii("코드 1234567-1234567") == "코드 1234567-1234567"
    assert mask_pii("코드 900101-12345678") == "코드 900101-12345678"
    assert mask_pii("코드 900101-5234567") == "코드 900101-5234567"

    assert mask_pii("카드 1234-5678-9012-3456") == "카드 [결제정보]"
    assert mask_pii("카드 0212 3456 7890 1234") == "카드 [결제정보]"
    assert mask_pii("카드 1234567890123456") == "카드 [결제정보]"
    assert mask_pii("카드 3782-822463-10005") == "카드 [결제정보]"
    assert mask_pii("카드 3782 822463 10005") == "카드 [결제정보]"
    assert mask_pii("번호 12345-5678-9012-3456") == "번호 12345-5678-9012-3456"


def test_mask_pii_preserves_prices_times_dates_and_normal_text():
    text = "2026-11-30 19:30에 친구와 15,000원 또는 12000원짜리 따뜻한 우동 먹고 산책하기"
    assert mask_pii(text) == text


def test_pii_masked_before_persisting_conversations_daily_and_actual_choice(pii_env):
    client, database, headers, recommender = pii_env

    # 1. Conversation creation & continuation mask message + candidates before persistence
    rid1 = str(uuid4())
    create_body = {
        "request_id": rid1,
        "message": "내 번호 010-1234-5678 메일 foo@bar.com 15,000원 점심 추천해 줘",
        "candidates": ["우동(02-123-4567)", "김밥(1234-5678-9012-3456)"],
    }
    accepted = client.post("/v1/conversations", json=create_body, headers=headers)
    assert accepted.status_code == 202
    cid = accepted.json()["conversation_id"]
    wait_job(client, rid1, headers)

    # Idempotent replay with same unmasked payload succeeds; conflict returns 409.
    assert client.post("/v1/conversations", json=create_body, headers=headers).status_code == 202
    assert (
        client.post(
            "/v1/conversations",
            json={**create_body, "message": "다른 점심 추천"},
            headers=headers,
        ).status_code
        == 409
    )

    rid2 = str(uuid4())
    cont = client.post(
        f"/v1/conversations/{cid}/requests",
        json={
            "request_id": rid2,
            "action": "message",
            "message": "주민번호 900101-1234567 말고 19:30 저녁",
            "candidates": ["샐러드(070-9999-8888)"],
        },
        headers=headers,
    )
    assert cont.status_code == 202
    wait_job(client, rid2, headers)

    with database.session() as session:
        job1 = session.get(RecommendationJob, rid1)
        job2 = session.get(RecommendationJob, rid2)
        conv = session.get(Conversation, cid)
        assert job1 is not None and job2 is not None and conv is not None
        assert job1.payload["message"] == "내 번호 [연락처] 메일 [이메일] 15,000원 점심 추천해 줘"
        assert job1.payload["candidates"] == ["우동([연락처])", "김밥([결제정보])"]
        assert job2.payload["message"] == "주민번호 [개인정보] 말고 19:30 저녁"
        assert job2.payload["candidates"] == ["샐러드([연락처])"]

    listed = client.get("/v1/conversations", headers=headers).json()["conversations"]
    assert listed[0]["title"] == "내 번호 [연락처] 메일 [이메일] 15,000원 점심 추천해 줘"
    assert recommender.calls[0] == {
        "message": "내 번호 [연락처] 메일 [이메일] 15,000원 점심 추천해 줘",
        "candidates": ["우동([연락처])", "김밥([결제정보])"],
    }

    # 2. Actual choice masks PII before persisting
    choice = client.put(
        f"/v1/conversations/{cid}/actual-choice",
        json={"value": "우동 010-2222-3333 12000원"},
        headers=headers,
    )
    assert choice.status_code == 200
    assert choice.json()["actual_choice"] == "우동 [연락처] 12000원"
    with database.session() as session:
        fb = session.get(ConversationFeedback, cid)
        assert fb is not None
        assert fb.actual_choice == "우동 [연락처] 12000원"

    # 3. Daily answer masks PII before persisting and supports idempotent replay
    daily = client.get("/v1/daily-questions", headers=headers).json()
    qid = daily["questions"][0]["id"]
    assert client.post(f"/v1/daily-questions/{qid}/open", headers=headers).status_code == 200

    raw_answer = "010-8888-7777로 연락할 1234-5678-9012-3456 산책"
    ans = client.put(
        f"/v1/daily-questions/{qid}/reactions",
        json={"kind": "answer", "value": raw_answer},
        headers=headers,
    )
    assert ans.status_code == 200
    assert ans.json()["answer"] == "[연락처]로 연락할 [결제정보] 산책"
    # Replay same unmasked text
    replay_ans = client.put(
        f"/v1/daily-questions/{qid}/reactions",
        json={"kind": "answer", "value": raw_answer},
        headers=headers,
    )
    assert replay_ans.status_code == 200
    with database.session() as session:
        dq = session.get(DailyQuestion, qid)
        assert dq is not None
        assert dq.answer == "[연락처]로 연락할 [결제정보] 산책"
