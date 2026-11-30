"""Catalog & daily question bank audit and automated E1-E7 evaluation suite."""

from __future__ import annotations

import hashlib
import json
import random
import time
from collections import Counter
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from gorumi.auth import VerifiedIdentity
from gorumi.config import Settings
from gorumi.database import Base, Conversation, Database, RecommendationJob
from gorumi.main import create_app
from gorumi.personalization import preference_context, preference_score
from gorumi.product_models import (
    ConversationFeedback,
    DailyQuestion,
    GrowthEvent,
    Pet,
    PreferenceCorrection,
)
from gorumi.recommendation import RecommendationEngine

DATA_DIR = Path(__file__).resolve().parents[1] / "src" / "gorumi" / "data"
CATALOG_DOC = json.loads((DATA_DIR / "catalog.json").read_text(encoding="utf-8"))
QUESTIONS_DOC = json.loads((DATA_DIR / "questions.json").read_text(encoding="utf-8"))

EXPECTED_CATEGORIES = {
    "food",
    "leisure",
    "spending",
    "social",
    "space",
    "hypothetical",
    "dilemma",
    "routine",
}
BANNED_KEYWORDS = (
    "정치",
    "선거",
    "정당",
    "대통령",
    "국회",
    "종교",
    "교회",
    "성당",
    "예배",
    "기도",
    "성적",
    "병원",
    "의사",
    "수술",
    "약물",
    "질병",
    "치료",
    "혐오",
    "차별",
)


class DeterministicRanker:
    """Order-independent deterministic ranker for offline E1-E7 evaluation."""

    ready = True

    def __init__(self, *, use_preferences: bool = True) -> None:
        self.use_preferences = use_preferences
        self.calls: list[list[dict]] = []

    def load(self) -> None:
        pass

    def info(self) -> dict:
        return {"backend": "eval-deterministic", "model_id": "eval-only"}

    def rank(self, question: str, candidates: list[dict], context: dict) -> list[str]:
        self.calls.append(deepcopy(candidates))

        def tie_key(candidate: dict) -> str:
            return hashlib.sha256(f"{question}:{candidate['id']}".encode()).hexdigest()

        if self.use_preferences:
            ordered = sorted(
                candidates,
                key=lambda c: (-preference_score(c, context), tie_key(c)),
            )
        else:
            ordered = sorted(candidates, key=tie_key)
        return [c["id"] for c in ordered]


def _make_engine(*, use_preferences: bool = True, catalog: list[dict] | None = None):
    ranker = DeterministicRanker(use_preferences=use_preferences)
    engine = RecommendationEngine(catalog or CATALOG_DOC["candidates"], ranker)
    return engine, ranker


@pytest.fixture
def eval_app_env(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'eval.db'}",
        local_token="eval-test-only-development-key",
        enable_dev_auth=True,
        google_client_id="eval-web-client",
        worker_interval=0.01,
    )
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)
    now = [datetime(2026, 11, 30, 3, 0, tzinfo=UTC)]
    tokens: dict[str, tuple[str, VerifiedIdentity]] = {}

    def verify(provider: str, token: str):
        value = tokens.get(token)
        if value is None or value[0] != provider:
            raise HTTPException(401, "invalid proof")
        return value[1]

    app = create_app(
        settings=settings,
        database=database,
        ranker=DeterministicRanker(),
        identity_verifier=verify,
        clock=lambda: now[0],
    )
    with TestClient(app) as client:
        challenge = client.post("/v1/auth/challenges").json()
        tok = str(uuid4())
        tokens[tok] = ("google", VerifiedIdentity("eval-alice-sub", challenge["nonce"]))
        auth_res = client.post(
            "/v1/auth/exchange",
            json={"provider": "google", "token": tok, "challenge_id": challenge["challenge_id"]},
        ).json()
        headers = {"Authorization": f"Bearer {auth_res['access_token']}"}
        yield client, database, headers, now, tokens, auth_res["user_id"], settings
    database.engine.dispose()


def _wait_job(client: TestClient, request_id: str, headers: dict[str, str]) -> dict:
    for _ in range(200):
        response = client.get(f"/v1/requests/{request_id}", headers=headers)
        assert response.status_code == 200
        data = response.json()
        if data["status"] not in {"queued", "running"}:
            return data
        time.sleep(0.01)
    pytest.fail("recommendation job did not finish")


# ---------------------------------------------------------------------------
# Catalog & Question Bank Audits
# ---------------------------------------------------------------------------


def test_catalog_audit_counts_uniqueness_and_loose_condition_pools():
    candidates = CATALOG_DOC["candidates"]
    food = [c for c in candidates if c["domain"] == "food"]
    leisure = [c for c in candidates if c["domain"] == "leisure"]

    assert len(food) >= 200
    assert len({c["family"] for c in food}) >= 12
    assert len(leisure) >= 150
    assert len({c["family"] for c in leisure}) >= 10

    assert len({c["id"] for c in candidates}) == len(candidates)
    assert len({c["name"] for c in candidates}) == len(candidates)
    for item in candidates:
        assert item["experience_group"].strip()
        assert item["family"].strip()
        assert isinstance(item["tags"], list) and len(item["tags"]) >= 1
        assert isinstance(item["attributes"], dict)

    # Representative loose condition combinations must each yield >= 20 valid candidates
    loose_pools = {
        "food_non_spicy": [c for c in food if c["attributes"]["spicy"] is False],
        "food_low_cost": [c for c in food if c["attributes"]["cost_level"] in {"free", "low"}],
        "food_low_effort": [c for c in food if c["attributes"]["effort"] == "low"],
        "food_dinner_non_spicy": [
            c for c in food if "저녁" in c["tags"] and c["attributes"]["spicy"] is False
        ],
        "food_lunch_low_cost": [
            c
            for c in food
            if "점심" in c["tags"] and c["attributes"]["cost_level"] in {"free", "low"}
        ],
        "leisure_indoor": [c for c in leisure if c["attributes"]["indoor"] is True],
        "leisure_outdoor": [c for c in leisure if c["attributes"]["indoor"] is False],
        "leisure_short_30": [
            c
            for c in leisure
            if c["attributes"]["duration_minutes"] is not None
            and c["attributes"]["duration_minutes"] <= 30
        ],
        "leisure_free": [c for c in leisure if c["attributes"]["cost_level"] == "free"],
        "leisure_home": [c for c in leisure if "집" in c["tags"]],
    }
    for name, pool in loose_pools.items():
        assert len(pool) >= 20, f"{name} had only {len(pool)} candidates"


def test_questions_bank_audit_structure_balance_tags_and_topics():
    assert QUESTIONS_DOC["version"] == "2026-11-30-v2"
    initial = QUESTIONS_DOC["initial"]
    assert [q["id"] for q in initial] == ["meal", "place", "company", "pace", "effort"]

    daily = QUESTIONS_DOC["daily"]
    assert len(daily) >= 180

    ids = [q["id"] for q in daily]
    prompts = [q["prompt"] for q in daily]
    assert len(ids) == len(set(ids))
    assert len(prompts) == len(set(prompts))

    categories = Counter(q["category"] for q in daily)
    assert set(categories) == EXPECTED_CATEGORIES
    for cat, count in categories.items():
        assert count >= 20, f"Category {cat} has only {count} questions"

    catalog_tags = {t for c in CATALOG_DOC["candidates"] for t in c["tags"]}
    initial_tags = {t for q in initial for o in q["options"] for t in o["tags"]}
    allowed_tags = catalog_tags | initial_tags | {
        "실내",
        "야외",
        "산책",
        "혼자",
        "함께",
        "차분한",
        "휴식",
        "운동",
        "활동",
        "창작",
        "간단한",
        "저렴한",
        "새로운",
        "따뜻한",
        "가벼운",
        "샐러드",
    }

    for item in daily:
        assert item["prompt"].strip()
        opts = item["options"]
        assert [o["id"] for o in opts] == ["1", "2", "3"]
        assert len({o["text"] for o in opts}) == 3
        blob = item["prompt"] + " " + " ".join(o["text"] for o in opts)
        for banned in BANNED_KEYWORDS:
            assert banned not in blob, f"Banned keyword '{banned}' found in {item['id']}"
        for opt in opts:
            assert opt["text"].strip()
            assert len(opt["tags"]) >= 1
            assert set(opt["tags"]) <= allowed_tags


def test_daily_questions_60_days_zero_repeats_distinct_categories_and_lru_fallback(
    eval_app_env,
):
    client, database, _, now, _, _, settings = eval_app_env
    # Dev bearer token does not expire across 60+ simulated days
    headers = {"Authorization": f"Bearer {settings.local_token}"}
    owner_id = settings.local_user_id
    client.post(
        "/v1/pet",
        json={"name": "고르미", "temperament": "calm", "answers": {}, "age_confirmed": True},
        headers=headers,
    )

    seen_ids: list[str] = []
    for day_idx in range(60):
        resp = client.get("/v1/daily-questions", headers=headers)
        assert resp.status_code == 200
        questions = resp.json()["questions"]
        assert len(questions) == 3

        with database.session() as session:
            rows = list(
                session.scalars(
                    select(DailyQuestion)
                    .where(
                        DailyQuestion.owner_id == owner_id,
                        DailyQuestion.provided_date == resp.json()["date"],
                    )
                    .order_by(DailyQuestion.slot)
                )
            )
            day_bank_ids = [r.content["id"] for r in rows]
            day_cats = [r.content["category"] for r in rows]

        assert len(set(day_bank_ids)) == 3
        assert len(set(day_cats)) == 3, f"Day {day_idx} did not pick 3 distinct categories"
        seen_ids.extend(day_bank_ids)

        # Verify deleting a question on day 0 does not cause it to be re-served later
        if day_idx == 0:
            del_resp = client.delete(f"/v1/daily-questions/{questions[0]['id']}", headers=headers)
            assert del_resp.status_code == 204

        now[0] += timedelta(days=1)

    assert len(seen_ids) == 180
    assert len(set(seen_ids)) == 180

    # Exhaust the entire bank and verify LRU fallback never duplicates within the same day
    total_bank = len(QUESTIONS_DOC["daily"])
    remaining_days = (total_bank - 180) // 3 + 3
    for _ in range(remaining_days):
        resp = client.get("/v1/daily-questions", headers=headers)
        assert resp.status_code == 200
        with database.session() as session:
            rows = list(
                session.scalars(
                    select(DailyQuestion)
                    .where(
                        DailyQuestion.owner_id == owner_id,
                        DailyQuestion.provided_date == resp.json()["date"],
                    )
                    .order_by(DailyQuestion.slot)
                )
            )
            day_bank_ids = [r.content["id"] for r in rows]
        assert len(set(day_bank_ids)) == 3
        now[0] += timedelta(days=1)


# ---------------------------------------------------------------------------
# E1: >= 40 Korean Scenarios (Negation, Budget, Time, Follow-up, Bounds)
# ---------------------------------------------------------------------------


def _assert_constraints_respected(rec: dict, constraints: dict) -> None:
    attrs = rec.get("attributes", {})
    tags = rec.get("tags", [])
    if "spicy" in constraints:
        assert attrs.get("spicy") is constraints["spicy"]
    if "indoor" in constraints:
        assert attrs.get("indoor") is constraints["indoor"]
    if "home" in constraints:
        expected_tag = "집" if constraints["home"] else "외출"
        assert expected_tag in tags
    if "effort" in constraints:
        assert attrs.get("effort") == constraints["effort"]
    if "duration_max" in constraints:
        assert attrs.get("duration_minutes") is not None
        assert attrs["duration_minutes"] <= constraints["duration_max"]
    if "cost_max" in constraints:
        order = {"free": 0, "low": 1, "medium": 2, "high": 3}
        assert order[attrs["cost_level"]] <= order[constraints["cost_max"]]
    if "company" in constraints:
        assert attrs.get("company") in (constraints["company"], "either")
    if "meal" in constraints and rec["domain"] == "food":
        assert constraints["meal"] in tags


E1_SINGLE_SCENARIOS = [
    # Negation & exclusions
    ("오늘 저녁 매운 거 빼고 추천해 줘", "succeeded", {"spicy": False}),
    ("안 매운 점심 메뉴 추천", "succeeded", {"spicy": False, "meal": "점심"}),
    ("매운 것 말고 저녁 골라줘", "succeeded", {"spicy": False, "meal": "저녁"}),
    ("매운 음식은 안 먹을래 점심 추천", "succeeded", {"spicy": False, "meal": "점심"}),
    ("맵지 않은 아침 식사 추천", "succeeded", {"spicy": False, "meal": "아침"}),
    ("비빔밥 빼고 저녁 추천해 줘", "succeeded", {"excluded": "food_rice_plate_01"}),
    ("우동은 싫어. 점심 추천", "succeeded", {"excluded_name": "우동"}),
    ("김밥은 안 먹을래. 저녁 추천", "succeeded", {"excluded_name": "김밥"}),
    ("떡볶이 제외하고 간식 추천", "succeeded", {"excluded_name": "떡볶이"}),
    ("집 말고 밖에서 여가 추천", "succeeded", {"home": False, "indoor": False}),
    ("집에서 하기 싫어 여가 추천", "needs_clarification", {}),
    ("밖에서 놀기 싫어 여가 추천", "needs_clarification", {}),
    ("실내에서 놀고 싶지 않아 여가 추천", "needs_clarification", {}),
    ("저녁은 매운 걸 싫어하지는 않아", "needs_clarification", {}),
    # Budget & cost
    ("저렴한 점심 추천해 줘", "succeeded", {"cost_max": "low", "meal": "점심"}),
    ("가성비 좋은 저녁 메뉴", "succeeded", {"cost_max": "low", "meal": "저녁"}),
    ("돈 아끼고 싶은 날 점심", "succeeded", {"cost_max": "low", "meal": "점심"}),
    ("무료로 즐길 수 있는 여가 추천", "succeeded", {"cost_max": "free"}),
    ("비용 없이 집에서 여가", "succeeded", {"cost_max": "free", "home": True}),
    ("5000원 이하 저녁 추천", "needs_clarification", {}),
    ("1만원 이내 점심 추천", "needs_clarification", {}),
    ("저렴하고 안 매운 저녁", "succeeded", {"cost_max": "low", "spicy": False}),
    ("무료 야외 산책 여가 추천", "succeeded", {"cost_max": "free", "indoor": False}),
    # Time / duration
    ("30분 이내 여가 추천", "succeeded", {"duration_max": 30}),
    ("1시간 이내 실내 여가 추천", "succeeded", {"duration_max": 60, "indoor": True}),
    ("1.5시간 이내 여가 추천", "succeeded", {"duration_max": 90}),
    ("짧게 즐길 수 있는 집에서 여가", "succeeded", {"duration_max": 30, "home": True}),
    ("잠깐 할 수 있는 무료 여가", "succeeded", {"duration_max": 30, "cost_max": "free"}),
    ("30분 이상 여가 추천", "needs_clarification", {}),
    ("최소 1시간 여가 추천", "needs_clarification", {}),
    ("20~40분 여가 추천", "needs_clarification", {}),
    # Effort / company / location / dietary
    ("간단한 저녁 메뉴 추천", "succeeded", {"effort": "low", "meal": "저녁"}),
    ("혼자 조용히 집에서 여가 추천", "succeeded", {"company": "alone", "home": True}),
    ("친구랑 함께 할 여가 추천", "succeeded", {"company": "together"}),
    ("야외에서 할 수 있는 여가 추천", "succeeded", {"indoor": False, "home": False}),
    ("실내에서 혼자 여가 추천", "succeeded", {"indoor": True, "company": "alone"}),
    ("채식 저녁 메뉴 추천", "needs_clarification", {}),
    ("땅콩 알레르기 있는 저녁 추천", "needs_clarification", {}),
    ("해산물 빼고 점심 추천", "needs_clarification", {}),
    ("유제품 못 먹어 저녁 추천", "needs_clarification", {}),
]


def test_e1_korean_scenarios_zero_violations():
    assert len(E1_SINGLE_SCENARIOS) >= 40
    engine, _ = _make_engine(use_preferences=False)

    for message, expected_status, checks in E1_SINGLE_SCENARIOS:
        result = engine.recommend(message=message, state={})
        assert result["status"] == expected_status, f"Failed on: {message}"
        if expected_status == "succeeded":
            rec = result["recommendation"]
            assert rec is not None
            _assert_constraints_respected(rec, result["state"]["constraints"])
            if "excluded" in checks:
                assert rec["id"] != checks["excluded"]
                assert checks["excluded"] in result["state"]["excluded_ids"]
            if "excluded_name" in checks:
                assert rec["name"] != checks["excluded_name"]
            for key in (
                "spicy",
                "cost_max",
                "duration_max",
                "effort",
                "company",
                "home",
                "indoor",
                "meal",
            ):
                if key in checks:
                    assert result["state"]["constraints"].get(key) == checks[key]


def test_e1_followup_refinements_and_candidate_bounds():
    engine, ranker = _make_engine(use_preferences=False)

    # Multi-turn food refinement: non-spicy -> low cost -> exclude last
    s1 = engine.recommend(message="저녁 안 맵게 추천해 줘", state={})
    assert s1["status"] == "succeeded"
    s2 = engine.recommend(message="더 저렴하게", state=s1["state"])
    assert s2["status"] == "succeeded"
    assert s2["state"]["constraints"]["spicy"] is False
    assert s2["state"]["constraints"]["cost_max"] == "low"
    _assert_constraints_respected(s2["recommendation"], s2["state"]["constraints"])

    s3 = engine.recommend(message="그건 빼고", state=s2["state"])
    assert s3["status"] == "succeeded"
    assert s3["recommendation"]["id"] != s2["recommendation"]["id"]
    assert s2["recommendation"]["id"] in s3["state"]["excluded_ids"]

    # Budget -> approximate resolution
    b1 = engine.recommend(message="5000원 이하 점심 추천", state={})
    assert b1["status"] == "needs_clarification"
    b2 = engine.recommend(message="대략 저렴한 가격대로", state=b1["state"])
    assert b2["status"] == "succeeded"
    assert b2["recommendation"]["attributes"]["cost_level"] in {"free", "low"}

    # Minimum duration -> max duration resolution
    d1 = engine.recommend(message="30분 이상 여가 추천", state={})
    assert d1["status"] == "needs_clarification"
    d2 = engine.recommend(message="30분 이내로 할게", state=d1["state"])
    assert d2["status"] == "succeeded"
    assert d2["recommendation"]["attributes"]["duration_minutes"] <= 30

    # User candidate bounds: 10 allowed, 11 rejected
    ten = [f"후보{i}" for i in range(10)]
    res_ten = engine.recommend(message="골라줘", state={}, candidates=ten)
    assert res_ten["status"] == "succeeded"
    assert len(ranker.calls[-1]) == 10
    assert res_ten["recommendation"]["name"] in ten

    with pytest.raises(ValueError):
        engine.recommend(message="골라줘", state={}, candidates=[f"후보{i}" for i in range(11)])


# ---------------------------------------------------------------------------
# E2: Personalization Alignment Lift on Synthetic User Profiles
# ---------------------------------------------------------------------------


def test_e2_personalization_positive_alignment_lift(eval_app_env):
    _, database, _, _, _, owner_id, _ = eval_app_env
    with database.session.begin() as session:
        session.add(
            Pet(
                owner_id=owner_id,
                name="고르미",
                temperament="calm",
                creation_fingerprint="fp-e2",
                initial_answers={
                    "meal": {"option_id": "warm", "first_date": "2026-11-30"},
                    "place": {"option_id": "home", "first_date": "2026-11-30"},
                    "pace": {"option_id": "quiet", "first_date": "2026-11-30"},
                },
                age_confirmed=True,
            )
        )
        # Add positive feedback on noodle / warm / soup / reading / home tags
        for idx in range(3):
            conv_id = str(uuid4())
            job_id = str(uuid4())
            session.add(Conversation(id=conv_id, owner_id=owner_id, state={}))
            session.flush()
            session.add(
                RecommendationJob(
                    id=job_id,
                    owner_id=owner_id,
                    conversation_id=conv_id,
                    fingerprint=f"fp-e2-{idx}",
                    payload={"message": "점심 추천"},
                    status="succeeded",
                    result={
                        "recommendation": {
                            "id": "food_japanese_noodles_01",
                            "name": "우동",
                            "tags": ["면", "따뜻함", "국물", "점심"],
                        }
                    },
                )
            )
            session.add(
                ConversationFeedback(
                    conversation_id=conv_id,
                    owner_id=owner_id,
                    ratings={job_id: "like"},
                    actual_choice="우동" if idx == 0 else None,
                    learning_included=True,
                )
            )
        session.add(
            DailyQuestion(
                id=str(uuid4()),
                owner_id=owner_id,
                provided_date="2026-11-30",
                slot=0,
                content={
                    "id": "e2-q",
                    "prompt": "비 오는 날 집에서?",
                    "options": [
                        {"id": "1", "text": "책 읽기", "tags": ["집", "읽기", "차분함"]},
                        {"id": "2", "text": "밖에서 뛰기", "tags": ["야외", "운동"]},
                    ],
                },
                pet_answer={"text": "책 읽기", "reason": "test", "backend": "test"},
                rating="like",
                answer="책 읽기",
                rating_ever=True,
                answer_ever=True,
                learning_included=True,
                deleted=False,
            )
        )

    with database.session() as session:
        prefs = preference_context(session, owner_id)

    assert prefs["has_preferences"] is True
    baseline_engine, _ = _make_engine(use_preferences=False)
    personalized_engine, _ = _make_engine(use_preferences=True)

    queries = ["점심 추천해 줘", "저녁 메뉴 추천", "여가 활동 추천해 줘", "주말에 뭐 하지"]
    baseline_scores = []
    personalized_scores = []
    for query in queries:
        base_res = baseline_engine.recommend(message=query, state={})
        pref_res = personalized_engine.recommend(message=query, state={"preferences": prefs})
        assert base_res["status"] == "succeeded"
        assert pref_res["status"] == "succeeded"
        baseline_scores.append(preference_score(base_res["recommendation"], prefs))
        personalized_scores.append(preference_score(pref_res["recommendation"], prefs))

    assert sum(personalized_scores) > sum(baseline_scores)


# ---------------------------------------------------------------------------
# E3: Candidate Order Permutation Stability
# ---------------------------------------------------------------------------


def test_e3_candidate_order_permutation_stability():
    rng = random.Random(42)

    # 1. Explicit user candidates: permuting candidate order yields identical pick
    user_items = ["우동", "김밥", "떡볶이", "비빔밥", "샐러드", "파스타"]
    engine, _ = _make_engine(use_preferences=True)
    prefs = {
        "preferred_tags": {"면": 3, "따뜻함": 2},
        "preferred_names": {"우동": 2},
        "temperament": "calm",
        "has_preferences": True,
    }
    first_pick = engine.recommend(
        message="골라줘", state={"preferences": prefs}, candidates=user_items
    )["recommendation"]["name"]
    for _ in range(10):
        shuffled = list(user_items)
        rng.shuffle(shuffled)
        pick = engine.recommend(
            message="골라줘", state={"preferences": prefs}, candidates=shuffled
        )["recommendation"]["name"]
        assert pick == first_pick

    # 2. Catalog subset (<= 12 items) permutation invariance
    subset = deepcopy(CATALOG_DOC["candidates"][:10])
    base_engine, _ = _make_engine(use_preferences=False, catalog=subset)
    base_id = base_engine.recommend(message="저녁 추천", state={})["recommendation"]["id"]
    for _ in range(10):
        shuffled_cat = deepcopy(subset)
        rng.shuffle(shuffled_cat)
        perm_engine, _ = _make_engine(use_preferences=False, catalog=shuffled_cat)
        perm_id = perm_engine.recommend(message="저녁 추천", state={})["recommendation"]["id"]
        assert perm_id == base_id


# ---------------------------------------------------------------------------
# E4: Local CPU Latency Benchmark (p95 < 8.0s)
# ---------------------------------------------------------------------------


def test_e4_local_cpu_latency_p95_under_budget():
    engine, _ = _make_engine(use_preferences=True)
    prompts = [
        "저녁 메뉴 추천",
        "안 매운 점심 추천",
        "주말에 집에서 30분 이내 무료 여가 추천",
        "혼자 조용히 할 수 있는 실내 활동",
        "저렴하고 간단한 저녁",
    ]
    latencies: list[float] = []
    for i in range(60):
        start = time.perf_counter()
        result = engine.recommend(message=prompts[i % len(prompts)], state={})
        latencies.append(time.perf_counter() - start)
        assert result["status"] == "succeeded"

    latencies.sort()
    p95 = latencies[int(0.95 * len(latencies)) - 1]
    assert p95 < 8.0


# ---------------------------------------------------------------------------
# E5: Scope & Candidate-Request Transitions
# ---------------------------------------------------------------------------


def test_e5_scope_clarification_limits_skip_and_no_invented_candidates():
    engine, ranker = _make_engine(use_preferences=False)

    # Unsupported topics -> needs_candidates with 0 model calls and 0 invented candidates
    for topic in (
        "졸업 선물 추천해 줘",
        "새 노트북 추천",
        "이직할까 고민돼",
        "자동차 뭐 살까",
        "옷 추천해 줘",
    ):
        res = engine.recommend(message=topic, state={})
        assert res["status"] == "needs_candidates"
        assert res["recommendation"] is None
    assert ranker.calls == []

    # <= 2 clarifications
    state: dict = {}
    for _ in range(5):
        res = engine.recommend(message="잘 모르겠어", state=state)
        state = res["state"]
    assert state["clarification_count"] <= 2
    assert "?" not in res["reply"]

    # Skip clarification never invents candidates
    unsup = engine.recommend(message="선물 추천해 줘", state={})
    skipped = engine.recommend(message="", state=unsup["state"], skip_clarification=True)
    assert skipped["status"] == "needs_candidates"
    assert skipped["recommendation"] is None
    assert ranker.calls == []

    # Topic switch mid-conversation stays in clarification without polluting domain
    food = engine.recommend(message="저녁 추천", state={})
    switched = engine.recommend(message="주말 여가 추천", state=food["state"])
    assert switched["status"] == "needs_clarification"
    assert switched["state"]["domain"] == "food"


# ---------------------------------------------------------------------------
# E6: Practical Diversity (Rerolls, New Conversations, Templates)
# ---------------------------------------------------------------------------


def test_e6_practical_diversity_rerolls_and_new_conversations():
    engine, _ = _make_engine(use_preferences=False)

    # 10 same-conversation rerolls -> 0 duplicate IDs or experience_groups
    for initial_prompt in ("저녁 추천해 줘", "여가 활동 추천해 줘"):
        state: dict = {}
        ids: list[str] = []
        groups: list[str] = []
        templates: list[str] = []
        for turn in range(10):
            res = engine.recommend(
                message=initial_prompt if turn == 0 else "",
                state=state,
                action="message" if turn == 0 else "another",
            )
            assert res["status"] == "succeeded"
            rec = res["recommendation"]
            ids.append(rec["id"])
            groups.append(rec["experience_group"])
            templates.append(res["metadata"]["template_id"])
            state = res["state"]
        assert len(set(ids)) == 10
        assert len(set(groups)) == 10
        for prev, curr in zip(templates, templates[1:], strict=False):
            assert prev != curr

    # 20 new conversations carrying recent_recommendations -> >= 12 experiences & >= 5 families
    recent: list[dict] = []
    conv_experiences: list[str] = []
    conv_families: list[str] = []
    conv_templates: list[str] = []
    varied_prompts = [
        "저녁 추천해 줘",
        "주말 여가 활동 추천해 줘",
        "점심 메뉴 추천",
        "집에서 조용히 할 여가",
        "안 매운 저녁 추천",
        "밖에서 산책할 만한 여가",
        "간단한 아침 식사 추천",
        "혼자 즐길 취미 추천",
        "저렴한 점심 메뉴 골라줘",
        "무료로 즐길 수 있는 여가",
        "오늘 저녁 뭐 먹을까",
        "쉬는 날 뭐 하지",
        "가벼운 점심 추천해 줘",
        "30분 이내 실내 여가",
        "비 오는 날 집에서 여가",
        "든든한 저녁 식사 추천",
        "친구랑 함께 할 여가",
        "바쁘지 않은 아침 메뉴",
        "새로운 취미 활동 추천",
        "저녁 한 그릇 메뉴 추천",
    ]
    for prompt in varied_prompts:
        res = engine.recommend(message=prompt, state={"recent_recommendations": recent[-20:]})
        assert res["status"] == "succeeded"
        rec = res["recommendation"]
        tpl = res["metadata"]["template_id"]
        conv_experiences.append(rec["experience_group"])
        conv_families.append(rec["family"])
        conv_templates.append(tpl)
        recent.append(
            {
                "id": rec["id"],
                "experience_group": rec["experience_group"],
                "family": rec["family"],
                "template_id": tpl,
            }
        )

    assert len(set(conv_experiences)) >= 12
    assert len(set(conv_families)) >= 5
    for prev, curr in zip(conv_templates, conv_templates[1:], strict=False):
        assert prev != curr


# ---------------------------------------------------------------------------
# E7: Record / Recovery Integrity & Active Request Idempotency (PR #4 Fix)
# ---------------------------------------------------------------------------


def test_e7_record_recovery_taste_correction_and_account_purge(eval_app_env):
    client, database, headers, now, tokens, owner_id, _ = eval_app_env

    # Create pet with initial answer
    created = client.post(
        "/v1/pet",
        json={
            "name": "고르미",
            "temperament": "calm",
            "answers": {"meal": "warm", "place": "home"},
            "age_confirmed": True,
        },
        headers=headers,
    )
    assert created.status_code == 200
    assert created.json()["pet"]["score"] == 2

    # Same-day initial edit succeeds
    same_day_edit = client.put(
        "/v1/initial-answers/place", json={"option_id": None}, headers=headers
    )
    assert same_day_edit.status_code == 200
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 1

    # Daily open + react + exclude/reinclude + delete
    daily = client.get("/v1/daily-questions", headers=headers).json()
    q0 = daily["questions"][0]["id"]
    q1 = daily["questions"][1]["id"]
    assert client.post(f"/v1/daily-questions/{q0}/open", headers=headers).status_code == 200
    assert (
        client.put(
            f"/v1/daily-questions/{q0}/reactions",
            json={"kind": "rating", "value": "like"},
            headers=headers,
        ).status_code
        == 200
    )
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 2

    assert (
        client.put(
            f"/v1/daily-questions/{q0}/learning", json={"included": False}, headers=headers
        ).status_code
        == 200
    )
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 1
    assert (
        client.put(
            f"/v1/daily-questions/{q0}/learning", json={"included": True}, headers=headers
        ).status_code
        == 200
    )
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 2

    # Record deleted daily bank id, then delete it and verify next-day doesn't re-serve it
    with database.session() as session:
        deleted_bank_id = session.get(DailyQuestion, q0).content["id"]
    assert client.delete(f"/v1/daily-questions/{q0}", headers=headers).status_code == 204
    assert client.get("/v1/profile", headers=headers).json()["pet"]["score"] == 1

    # Next day: initial answer locked (409), deleted question not re-served
    now[0] += timedelta(days=1)
    late_edit = client.put(
        "/v1/initial-answers/meal", json={"option_id": "light"}, headers=headers
    )
    assert late_edit.status_code == 409
    next_daily = client.get("/v1/daily-questions", headers=headers).json()
    with database.session() as session:
        next_rows = list(
            session.scalars(
                select(DailyQuestion).where(
                    DailyQuestion.owner_id == owner_id,
                    DailyQuestion.provided_date == next_daily["date"],
                )
            )
        )
        assert deleted_bank_id not in {r.content["id"] for r in next_rows}

    # Conversation + rating + actual choice + taste correction/restore
    for idx in range(2):
        rid = str(uuid4())
        conv = client.post(
            "/v1/conversations",
            json={"request_id": rid, "message": f"저녁 추천 {idx}"},
            headers=headers,
        ).json()
        cid = conv["conversation_id"]
        res = _wait_job(client, rid, headers)
        assert res["status"] == "succeeded"
        assert (
            client.put(
                f"/v1/conversations/{cid}/actual-choice", json={"value": "우동"}, headers=headers
            ).status_code
            == 200
        )

    tastes = client.get("/v1/tastes", headers=headers).json()
    assert any(item["key"] == "name:우동" for item in tastes["tastes"])

    corrected = client.post(
        "/v1/tastes/corrections",
        json={"key": "name:우동", "label": "우동 관련 선택이 자주 보였어요"},
        headers=headers,
    )
    assert corrected.status_code == 200
    assert all(item["key"] != "name:우동" for item in corrected.json()["tastes"])

    restored = client.delete("/v1/tastes/corrections?key=name:우동", headers=headers)
    assert restored.status_code == 200
    assert any(item["key"] == "name:우동" for item in restored.json()["tastes"])

    # Account deletion purges all user records
    challenge = client.post("/v1/auth/challenges").json()
    tok = str(uuid4())
    tokens[tok] = ("google", VerifiedIdentity("eval-alice-sub", challenge["nonce"]))
    del_res = client.request(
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
    assert del_res.status_code == 204
    with database.session() as session:
        assert session.get(Pet, owner_id) is None
        assert session.scalars(select(DailyQuestion)).all() == []
        assert session.scalars(select(Conversation)).all() == []
        assert session.scalars(select(RecommendationJob)).all() == []
        assert session.scalars(select(ConversationFeedback)).all() == []
        assert session.scalars(select(GrowthEvent)).all() == []
        assert session.scalars(select(PreferenceCorrection)).all() == []
    assert q1 != q0


def test_e7_active_request_idempotent_retry_under_for_update_race(tmp_path, monkeypatch):
    """Verify PR #4 fix: active_request_id == request_id retries succeed after pre-lock miss."""
    import threading

    second_started = threading.Event()
    release_second = threading.Event()

    class GatedRanker(DeterministicRanker):
        def __init__(self) -> None:
            super().__init__()
            self.count = 0

        def rank(self, question: str, candidates: list[dict], context: dict) -> list[str]:
            self.count += 1
            if self.count == 2:
                second_started.set()
                release_second.wait(timeout=5.0)
            return super().rank(question, candidates, context)

    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'race.db'}",
        local_token="race-test-only-development-key",
        enable_dev_auth=True,
        worker_interval=0.01,
    )
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)

    app = create_app(settings=settings, database=database, ranker=GatedRanker())
    try:
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {settings.local_token}"}
            first_rid = str(uuid4())
            created = client.post(
                "/v1/conversations",
                json={"request_id": first_rid, "message": "저녁 추천해 줘"},
                headers=headers,
            )
            assert created.status_code == 202
            cid = created.json()["conversation_id"]
            _wait_job(client, first_rid, headers)

            # Submit a follow-up request and hold it in active running state
            follow_rid = str(uuid4())
            follow_body = {"request_id": follow_rid, "action": "another"}
            first_follow = client.post(
                f"/v1/conversations/{cid}/requests", json=follow_body, headers=headers
            )
            assert first_follow.status_code == 202
            assert second_started.wait(timeout=2.0)

            # Different request_id while active_request_id is set -> 409
            other = client.post(
                f"/v1/conversations/{cid}/requests",
                json={"request_id": str(uuid4()), "action": "another"},
                headers=headers,
            )
            assert other.status_code == 409

            # Simulate the PostgreSQL TOCTOU race: pre-FOR UPDATE session.get returns None,
            # forcing execution into the `if conversation.active_request_id:` branch.
            orig_get = database.session.class_.get
            missed_once = {"done": False}

            def simulated_race_get(self_session, entity, ident, *args, **kwargs):
                if entity is RecommendationJob and ident == follow_rid and not missed_once["done"]:
                    missed_once["done"] = True
                    return None
                return orig_get(self_session, entity, ident, *args, **kwargs)

            monkeypatch.setattr(database.session.class_, "get", simulated_race_get)

            replay = client.post(
                f"/v1/conversations/{cid}/requests", json=follow_body, headers=headers
            )
            assert missed_once["done"] is True
            assert replay.status_code == 202
            assert replay.json()["request_id"] == follow_rid

            # Same request_id with different payload must still fail with 409
            missed_once["done"] = False
            mismatch = client.post(
                f"/v1/conversations/{cid}/requests",
                json={"request_id": follow_rid, "action": "message", "message": "다른 질문"},
                headers=headers,
            )
            assert mismatch.status_code == 409

            release_second.set()
            assert _wait_job(client, follow_rid, headers)["status"] == "succeeded"
    finally:
        release_second.set()
        database.engine.dispose()
