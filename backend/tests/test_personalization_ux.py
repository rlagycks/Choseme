"""Tests for Issue #15 personalization bridging, temperament UX, Laya criteria/retry, and rules."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from gorumi.config import Settings
from gorumi.database import Base, Conversation, Database, RecommendationJob
from gorumi.laya_client import LayaRanker, ModelUnavailable, _candidate_criterion
from gorumi.main import create_app
from gorumi.personalization import (
    explain_personalization,
    learned_tastes,
    preference_context,
    preference_score,
    select_personalized,
    temperament_bonus,
)
from gorumi.product_models import ConversationFeedback, DailyQuestion, Pet, PreferenceCorrection
from gorumi.recommendation import RecommendationEngine, _domain

CATALOG = json.loads(
    (Path(__file__).resolve().parents[1] / "src" / "gorumi" / "data" / "catalog.json").read_text(
        encoding="utf-8"
    )
)["candidates"]


class TieRanker:
    """Neutral ranker preserving shortlist order so personalization decides among top 3."""

    ready = True

    def load(self) -> None:
        pass

    def info(self) -> dict:
        return {"backend": "test-tie", "model_id": "test-only"}

    def rank(self, question: str, candidates: list[dict], context: dict) -> list[str]:
        return [c["id"] for c in candidates]


@pytest.fixture
def app_env(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'ux.db'}",
        local_token="ux-test-only-development-key",
        enable_dev_auth=True,
        worker_interval=0.01,
    )
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)
    now = [datetime(2026, 12, 1, 3, 0, tzinfo=UTC)]
    app = create_app(
        settings=settings,
        database=database,
        ranker=TieRanker(),
        clock=lambda: now[0],
    )
    with TestClient(app) as client:
        dev = client.post(
            "/v1/auth/development",
            headers={"Authorization": f"Bearer {settings.local_token}"},
            json={"profile": "ux-tester"},
        ).json()
        headers = {"Authorization": f"Bearer {dev['access_token']}"}
        yield client, database, headers, dev["user_id"]
    database.engine.dispose()


def test_all_twelve_bridged_tags_score_catalog_without_double_counting():
    bridged_tags = (
        "따뜻한",
        "차분한",
        "가벼운",
        "간단한",
        "저렴한",
        "혼자",
        "실내",
        "산책",
        "운동",
        "창작",
        "새로운",
        "다양한",
    )
    for tag in bridged_tags:
        context = {"preferred_tags": {tag: 3}, "preferred_names": {}}
        scores = [preference_score(item, context) for item in CATALOG]
        positive = [s for s in scores if s > 0]
        assert positive, f"Bridged tag '{tag}' matched zero catalog items"
        assert max(positive) == 3, f"Bridged tag '{tag}' double-counted a single candidate"

    # Candidate with multiple matching catalog tags ("따뜻함", "국물", "국") still scores once.
    soup = {
        "id": "soup",
        "name": "테스트국",
        "tags": ["따뜻함", "국물", "국", "따뜻한"],
        "attributes": {"effort": "low", "cost_level": "low", "company": "alone", "indoor": True},
    }
    ctx = {"preferred_tags": {"따뜻한": 2, "간단한": 1}, "preferred_names": {}}
    assert preference_score(soup, ctx) == 3


def test_temperament_bonuses_differentiate_catalog_and_never_claim_user_taste():
    for temperament in ("calm", "curious", "practical"):
        bonuses = [temperament_bonus(item, {"temperament": temperament}) for item in CATALOG]
        assert any(b > 0 for b in bonuses), f"No positive bonus for {temperament}"
        assert any(b == 0 for b in bonuses), f"All items matched {temperament}"

    engine = RecommendationEngine(CATALOG, TieRanker())

    # Craft a shortlist/catalog where top-3 differ on temperament attributes & tags.
    curated = [
        {
            "id": "neutral_item",
            "name": "일반정식",
            "domain": "food",
            "family": "rice_plate",
            "experience_group": "g1",
            "aliases": [],
            "tags": ["밥", "저녁"],
            "attributes": {
                "spicy": False,
                "indoor": None,
                "duration_minutes": None,
                "cost_level": "high",
                "effort": "high",
                "company": "either",
            },
        },
        {
            "id": "curious_item",
            "name": "타코",
            "domain": "food",
            "family": "world_plate",
            "experience_group": "g2",
            "aliases": [],
            "tags": ["다른식문화", "호기심", "저녁"],
            "attributes": {
                "spicy": False,
                "indoor": None,
                "duration_minutes": None,
                "cost_level": "medium",
                "effort": "medium",
                "company": "either",
            },
        },
        {
            "id": "practical_item",
            "name": "참치김밥",
            "domain": "food",
            "family": "street_meal",
            "experience_group": "g3",
            "aliases": [],
            "tags": ["실속", "간편식", "저녁"],
            "attributes": {
                "spicy": False,
                "indoor": None,
                "duration_minutes": None,
                "cost_level": "low",
                "effort": "low",
                "company": "either",
            },
        },
        {
            "id": "calm_item",
            "name": "백숙죽",
            "domain": "food",
            "family": "porridge",
            "experience_group": "g4",
            "aliases": [],
            "tags": ["따뜻함", "부드러움", "저녁"],
            "attributes": {
                "spicy": False,
                "indoor": True,
                "duration_minutes": None,
                "cost_level": "medium",
                "effort": "low",
                "company": "either",
            },
        },
    ]

    # Put 3 items per test so ranked[:3] contains the neutral + temperament targets.
    picks = {}
    replies = {}
    for temp, candidates in (
        ("calm", [curated[0], curated[1], curated[3]]),
        ("curious", [curated[0], curated[2], curated[1]]),
        ("practical", [curated[0], curated[1], curated[2]]),
    ):
        temp_engine = RecommendationEngine(candidates, TieRanker())
        res = temp_engine.recommend(
            message="저녁 추천해 줘",
            state={"preferences": {"temperament": temp, "has_preferences": False}},
        )
        assert res["status"] == "succeeded"
        picks[temp] = res["recommendation"]["id"]
        replies[temp] = res["reply"]
        assert res["metadata"]["template_id"] == "recommend-1"
        assert "취향" not in res["recommendation"]["reason"]
        assert "좋아하신" not in res["recommendation"]["reason"]

    assert picks == {
        "calm": "calm_item",
        "curious": "curious_item",
        "practical": "practical_item",
    }
    assert "천천히 고른다면" in replies["calm"]
    assert "색다르게" in replies["curious"]
    assert "딱 깔끔하게" in replies["practical"]
    assert "차분한 성격의 고르미" in replies["calm"]
    assert "호기심 많은 성격의 고르미" in replies["curious"]
    assert "실속 있는 성격의 고르미" in replies["practical"]

    # Verify all 10 templates rotate cleanly per temperament.
    for temp in ("calm", "curious", "practical"):
        state = {"preferences": {"temperament": temp}}
        seen_templates = []
        for idx in range(10):
            res = engine.recommend(
                message="저녁 추천" if idx == 0 else "",
                state=state,
                action="message" if idx == 0 else "another",
            )
            assert res["status"] == "succeeded"
            seen_templates.append(res["metadata"]["template_id"])
            state = res["state"]
        assert seen_templates == [f"recommend-{i}" for i in range(1, 11)]


def test_synonym_correction_suppresses_synonyms_in_context_and_tastes(app_env):
    _, database, _, owner_id = app_env
    with database.session.begin() as session:
        session.add(
            Pet(
                owner_id=owner_id,
                name="고르미",
                temperament="calm",
                creation_fingerprint="fp-syn",
                initial_answers={
                    "meal": {"option_id": "warm", "first_date": "2026-12-01"},
                    "pace": {"option_id": "quiet", "first_date": "2026-12-01"},
                },
                age_confirmed=True,
            )
        )
        for idx in range(2):
            conv_id = str(uuid4())
            job_id = str(uuid4())
            session.add(Conversation(id=conv_id, owner_id=owner_id, state={}))
            session.flush()
            session.add(
                RecommendationJob(
                    id=job_id,
                    owner_id=owner_id,
                    conversation_id=conv_id,
                    fingerprint=f"fp-syn-{idx}",
                    payload={"message": "점심 추천"},
                    status="succeeded",
                    result={
                        "recommendation": {
                            "id": f"rec-{idx}",
                            "name": "우동",
                            "tags": ["따뜻함", "차분함"],
                        }
                    },
                )
            )
            session.add(
                ConversationFeedback(
                    conversation_id=conv_id,
                    owner_id=owner_id,
                    ratings={job_id: "like"},
                    learning_included=True,
                )
            )
        session.add(
            PreferenceCorrection(
                id=str(uuid4()),
                owner_id=owner_id,
                taste_key="tag:따뜻한",
                label="따뜻한 선택을 자주 좋아했어요",
            )
        )
        session.add(
            PreferenceCorrection(
                id=str(uuid4()),
                owner_id=owner_id,
                taste_key="tag:차분함",
                label="차분함 선택을 자주 좋아했어요",
            )
        )

    with database.session() as session:
        ctx = preference_context(session, owner_id)
        tastes = learned_tastes(session, owner_id)

    for tag in ("따뜻한", "따뜻함", "차분한", "차분함"):
        assert tag not in ctx["preferred_tags"]
        assert all(item["key"] != f"tag:{tag}" for item in tastes["tastes"])
    # Original corrected entries are preserved without inventing opposite tags.
    assert {item["key"] for item in tastes["corrected"]} == {"tag:따뜻한", "tag:차분함"}


def test_laya_ranker_criteria_and_compact_retry_on_truncation():
    catalog_item = {
        "id": "food_1",
        "name": "우동",
        "domain": "food",
        "tags": ["면", "따뜻함", "저렴", "국물"],
        "attributes": {"cost_level": "low", "effort": "low", "duration_minutes": 15},
    }
    assert _candidate_criterion(catalog_item) == "우동 (면·따뜻함·저렴)"
    assert _candidate_criterion(catalog_item, compact=True) == "우동"
    assert (
        _candidate_criterion(
            {"id": "u1", "name": "내 후보", "domain": "user", "tags": ["면"]},
        )
        == "내 후보"
    )
    assert (
        _candidate_criterion(
            {
                "id": "l1",
                "name": "산책",
                "domain": "leisure",
                "tags": [],
                "attributes": {"cost_level": "free", "effort": "low", "duration_minutes": 20},
            }
        )
        == "산책 (무료·간편·20분)"
    )

    # Rich call truncated -> retries ONCE with compact payload and succeeds.
    ranker = LayaRanker("convaiinnovations/laya-multilingual", "e" * 40)
    ranker._agent = Mock()
    ranker._agent.predict.side_effect = [
        {
            "usage": {"truncated": True},
            "answers": {"pick": {"choice": "A", "probabilities": {"A": 0.6, "B": 0.4}}},
        },
        {
            "usage": {"truncated": False},
            "answers": {"pick": {"choice": "B", "probabilities": {"A": 0.3, "B": 0.7}}},
        },
    ]
    context = {
        "temperament": "calm",
        "has_preferences": True,
        "preferred_tags": {f"tag{i}": i for i in range(1, 11)},
        "preferred_names": {f"name{i}": i for i in range(1, 11)},
    }
    candidates = [
        catalog_item,
        {
            "id": "food_2",
            "name": "김밥",
            "domain": "food",
            "tags": ["분식"],
            "attributes": {"cost_level": "low", "effort": "low"},
        },
    ]
    ranked = ranker.rank("점심 추천", candidates, context)
    assert ranked == ["food_2", "food_1"]
    assert ranker._agent.predict.call_count == 2

    first_call, second_call = ranker._agent.predict.call_args_list
    first_state = json.loads(first_call.args[0]["body"])
    second_state = json.loads(second_call.args[0]["body"])
    assert len(first_state["explicit_preference_tags"]) == 8
    assert len(second_state["explicit_preference_tags"]) == 3
    assert len(second_state["explicit_preference_choices"]) == 3
    assert first_call.args[1]["pick"]["criteria"]["A"] == "우동 (면·따뜻함·저렴)"
    assert second_call.args[1]["pick"]["criteria"] == {"A": "우동", "B": "김밥"}

    # If compact retry is ALSO truncated, fails closed with ModelUnavailable.
    ranker._agent.predict.reset_mock()
    ranker._agent.predict.side_effect = [
        {"usage": {"truncated": True}, "answers": {"pick": {"choice": "A", "probabilities": {}}}},
        {"usage": {"truncated": True}, "answers": {"pick": {"choice": "A", "probabilities": {}}}},
    ]
    with pytest.raises(ModelUnavailable, match="truncated"):
        ranker.rank("점심 추천", candidates, context)
    assert ranker._agent.predict.call_count == 2


def test_category_exclusions_and_unknown_exclusion_fallback():
    engine = RecommendationEngine(CATALOG, TieRanker())

    cases = [
        (
            "면 빼고 저녁 추천",
            lambda r: r["family"] not in {"korean_noodles", "japanese_noodles", "global_noodles"}
            and "면" not in r["tags"],
        ),
        (
            "국물 말고 점심 추천",
            lambda r: r["family"] not in {"clear_soup", "stew"}
            and not (set(r["tags"]) & {"국물", "국", "찌개"}),
        ),
        (
            "일식 제외하고 저녁 추천",
            lambda r: r["family"] != "japanese_noodles" and "일식" not in r["tags"],
        ),
        (
            "밥류 빼고 점심 추천",
            lambda r: r["family"] not in {"rice_plate", "rice_bowl", "fried_rice", "porridge"}
            and not (set(r["tags"]) & {"밥", "덮밥", "볶음밥", "죽"}),
        ),
        (
            "튀김 제외하고 저녁 추천",
            lambda r: r["family"] != "fried_pancake" and "튀김" not in r["tags"],
        ),
        (
            "빵 말고 간식 추천",
            lambda r: r["family"] not in {"bakery", "sandwich"}
            and not (set(r["tags"]) & {"빵", "샌드위치"}),
        ),
        (
            "한식 빼고 저녁 추천",
            lambda r: "한식" not in r["tags"],
        ),
        (
            "운동 빼고 여가 추천",
            lambda r: r["family"] != "movement"
            and not (set(r["tags"]) & {"몸움직이기", "활동"}),
        ),
        (
            "독서 말고 여가 추천",
            lambda r: r["family"] != "reading_writing" and "읽기" not in r["tags"],
        ),
    ]

    for prompt, check in cases:
        res = engine.recommend(message=prompt, state={})
        assert res["status"] == "succeeded", f"Failed on {prompt}: {res}"
        assert check(res["recommendation"]), (
            f"Excluded item picked for {prompt}: {res['recommendation']}"
        )
        # Follow-up reroll preserves category exclusion.
        reroll = engine.recommend(message="", state=res["state"], action="another")
        assert reroll["status"] == "succeeded"
        assert check(reroll["recommendation"]), f"Excluded item picked on reroll for {prompt}"

    # Unknown exclusions still require clarification.
    for unknown_prompt in ("땅콩 빼고 저녁 추천", "해산물 빼고 점심 추천"):
        res = engine.recommend(message=unknown_prompt, state={})
        assert res["status"] == "needs_clarification"


def test_expanded_domain_expressions_preserve_unsupported_guard():
    for msg in ("혼밥 추천해 줘", "한 끼 뭐 먹지", "반찬 추천", "국물 요리 추천", "디저트 추천"):
        assert _domain(msg) == "food"
    for msg in (
        "퇴근하고 심심해",
        "주말에 할 거 추천",
        "오늘 할 일 추천해 줘",
        "기분 전환 추천",
        "집에서 쉬고 싶어",
        "혼자 시간 보내기",
    ):
        assert _domain(msg) == "leisure"
    for msg in ("선물 추천", "퇴근하고 노트북 구매 추천", "심심한데 휴대폰 바꿀까"):
        assert _domain(msg) is None


def test_explain_personalization_and_open_daily_grounded_reasons(app_env):
    client, database, headers, owner_id = app_env

    # Unit check on explain_personalization ordering and positive-only filter.
    exp = explain_personalization(
        {"id": "x", "name": "비빔밥", "tags": ["따뜻함", "밥", "한식"], "attributes": {}},
        {
            "preferred_tags": {"가벼운": 5, "밥": 2, "따뜻한": 4, "한식": -3},
            "preferred_names": {"비빔밥": 1},
            "temperament": "calm",
        },
    )
    assert exp == {
        "matched_name": "비빔밥",
        "matched_tags": ["따뜻한", "밥"],
        "temperament": "calm",
        "temperament_matched": True,
    }

    # Recommendation reason combines constraints + taste tag or matched name cleanly.
    engine = RecommendationEngine(CATALOG, TieRanker())
    res_tag = engine.recommend(
        message="안 매운 저녁 추천",
        state={"preferences": {"preferred_tags": {"따뜻한": 3}, "preferred_names": {}}},
    )
    assert res_tag["status"] == "succeeded"
    assert "말씀한 조건에 맞춰" in res_tag["recommendation"]["reason"]
    assert "따뜻한" in res_tag["recommendation"]["reason"]

    res_name = engine.recommend(
        message="안 매운 저녁 추천",
        state={
            "preferences": {
                "preferred_tags": {},
                "preferred_names": {res_tag["recommendation"]["name"]: 4},
            }
        },
    )
    assert res_name["status"] == "succeeded"
    assert "말씀한 조건에 맞춰" in res_name["recommendation"]["reason"]
    assert "평소 자주 고르신 취향도 함께 반영했어요." in res_name["recommendation"]["reason"]

    # 1. Open daily with temperament-only (no tastes) -> temperament reason, never taste claim.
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
    daily = client.get("/v1/daily-questions", headers=headers).json()
    q0, q1, q2 = [q["id"] for q in daily["questions"]]

    with database.session.begin() as session:
        dq0 = session.get(DailyQuestion, q0)
        dq0.content = {
            "id": "ux-q0",
            "prompt": "쉬는 시간 뭐 할까요?",
            "options": [
                {"id": "1", "text": "조용히 독서", "tags": ["차분함", "읽기"]},
                {"id": "2", "text": "달리기", "tags": ["운동"]},
            ],
        }
        dq1 = session.get(DailyQuestion, q1)
        dq1.content = {
            "id": "ux-q1",
            "prompt": "무난한 간식은?",
            "options": [
                {"id": "1", "text": "견과류", "tags": ["기타"]},
                {"id": "2", "text": "과일", "tags": ["상큼"]},
            ],
        }

    open0 = client.post(f"/v1/daily-questions/{q0}/open", headers=headers).json()
    assert open0["pet_answer"]["text"] == "조용히 독서"
    assert "차분한 성격" in open0["pet_answer"]["reason"]
    assert "취향" not in open0["pet_answer"]["reason"]

    # Neither taste nor temperament matches -> neutral fallback reason.
    open1 = client.post(f"/v1/daily-questions/{q1}/open", headers=headers).json()
    assert open1["pet_answer"]["reason"] == "이 상황에서 해볼 만한 선택으로 골랐어요."

    # 2. Add initial preference answer and verify open_daily cites matched taste honestly.
    client.put("/v1/initial-answers/meal", json={"option_id": "warm"}, headers=headers)
    with database.session.begin() as session:
        dq2 = session.get(DailyQuestion, q2)
        dq2.content = {
            "id": "ux-q2",
            "prompt": "저녁 메뉴는?",
            "options": [
                {"id": "1", "text": "시원한 냉면", "tags": ["시원함"]},
                {"id": "2", "text": "따뜻한 국밥", "tags": ["따뜻함", "국물"]},
            ],
        }
    open2 = client.post(f"/v1/daily-questions/{q2}/open", headers=headers).json()
    assert open2["pet_answer"]["text"] == "따뜻한 국밥"
    assert "따뜻한" in open2["pet_answer"]["reason"]
    assert "취향" in open2["pet_answer"]["reason"]


def test_exhaustive_category_exclusions_and_custom_candidate_fail_closed():
    engine = RecommendationEngine(CATALOG, TieRanker())
    by_name = {item["name"]: item for item in CATALOG}

    # 1. 한식 빼고 저녁 추천
    res_korean = engine.recommend(message="한식 빼고 저녁 추천", state={})
    assert res_korean["status"] == "succeeded"
    excluded_korean = set(res_korean["state"]["excluded_ids"])
    for name in ("갈비찜", "김치찌개", "설렁탕", "떡볶이", "불고기덮밥", "삼겹살구이"):
        assert by_name[name]["id"] in excluded_korean
    assert res_korean["recommendation"]["id"] not in excluded_korean

    # 2. 일식 제외하고 저녁 추천
    res_japanese = engine.recommend(message="일식 제외하고 저녁 추천", state={})
    assert res_japanese["status"] == "succeeded"
    excluded_japanese = set(res_japanese["state"]["excluded_ids"])
    for name in (
        "규동",
        "가츠동",
        "오야코동",
        "텐동",
        "돈가스",
        "우동",
        "돈코츠라멘",
        "쇼유라멘",
        "미소라멘",
    ):
        assert by_name[name]["id"] in excluded_japanese
    assert res_japanese["recommendation"]["id"] not in excluded_japanese

    # 3. 면 / 국물 있는 건 / 밥 / 양식 / 달달한 건 / 기름진 걸
    category_cases = [
        ("면 빼고 저녁 추천", ("라면",)),
        ("국물 있는 건 빼고 저녁 추천", ("어묵탕", "떡국", "닭볶음탕", "우동")),
        ("밥 빼고 점심 추천", ("김밥",)),
        ("양식 말고 저녁 추천", ("토마토스파게티", "크림파스타")),
        ("달달한 건 말고 간식 추천", ("바닐라아이스크림", "크루아상", "호떡")),
        ("기름진 걸 빼줘 저녁 추천", ("텐동", "가츠동", "피시앤칩스")),
    ]
    for prompt, expected_excluded_names in category_cases:
        res = engine.recommend(message=prompt, state={})
        assert res["status"] == "succeeded", f"Failed on {prompt}: {res}"
        excluded_ids = set(res["state"]["excluded_ids"])
        for name in expected_excluded_names:
            assert by_name[name]["id"] in excluded_ids, f"{name} not excluded for {prompt}"
        assert res["recommendation"]["id"] not in excluded_ids

    # 4. Unverified custom "user" candidates fail closed on category exclusion.
    res_user_inline = engine.recommend(
        message="면 빼고 골라줘",
        candidates=["커스텀A", "커스텀B"],
        state={},
    )
    assert res_user_inline["status"] == "needs_clarification"
    assert res_user_inline["state"]["constraints"].get("unverified_exclusion")

    first_user = engine.recommend(
        message="추천해 줘",
        candidates=["커스텀A", "커스텀B"],
        state={},
    )
    assert first_user["status"] == "succeeded"
    followup_user = engine.recommend(message="면 빼고", state=first_user["state"])
    assert followup_user["status"] == "needs_clarification"
    assert followup_user["state"]["constraints"].get("unverified_exclusion")


def test_reverse_synonym_matching_and_narrow_walk_preference():
    # Catalog-learned "따뜻함" and "차분함" match daily options tagged "따뜻한" and "차분한".
    warm_options = [
        {"id": "opt1", "name": "시원한 냉면", "tags": ["시원함"]},
        {"id": "opt2", "name": "따뜻한 차 마시기", "tags": ["따뜻한"]},
    ]
    warm_ctx = {"preferred_tags": {"따뜻함": 3}, "preferred_names": {}}
    picked_warm = select_personalized(warm_options, ["opt1", "opt2"], warm_ctx)
    assert picked_warm["id"] == "opt2"
    exp_warm = explain_personalization(warm_options[1], warm_ctx)
    assert exp_warm["matched_tags"] == ["따뜻함"]

    calm_options = [
        {"id": "opt1", "name": "신나는 댄스", "tags": ["활동"]},
        {"id": "opt2", "name": "차분한 산책", "tags": ["차분한"]},
    ]
    calm_ctx = {"preferred_tags": {"차분함": 3}, "preferred_names": {}}
    picked_calm = select_personalized(calm_options, ["opt1", "opt2"], calm_ctx)
    assert picked_calm["id"] == "opt2"
    exp_calm = explain_personalization(calm_options[1], calm_ctx)
    assert exp_calm["matched_tags"] == ["차분함"]

    # "산책" preference does NOT match indoor "외출" items.
    by_name = {item["name"]: item for item in CATALOG}
    walk_ctx = {"preferred_tags": {"산책": 4}, "preferred_names": {}}
    for indoor_outing in ("실내 클라이밍 체험하기", "카페에서 차 마시며 쉬기"):
        item = by_name[indoor_outing]
        assert preference_score(item, walk_ctx) == 0
        assert explain_personalization(item, walk_ctx)["matched_tags"] == []
    assert preference_score(by_name["동네 공원 산책"], walk_ctx) == 4


def test_laya_ranker_handles_none_usage():
    ranker = LayaRanker("convaiinnovations/laya-multilingual", "e" * 40)
    ranker._agent = Mock()
    ranker._agent.predict.return_value = {
        "usage": None,
        "answers": {"pick": {"choice": "B", "probabilities": {"A": 0.2, "B": 0.8}}},
    }
    candidates = [
        {"id": "a", "name": "김밥", "domain": "food", "tags": ["분식"], "attributes": {}},
        {"id": "b", "name": "우동", "domain": "food", "tags": ["면"], "attributes": {}},
    ]
    ranked = ranker.rank("점심 추천", candidates, {"constraints": {}})
    assert ranked == ["b", "a"]


def test_soup_domain_scoping_and_bibim_exempt():
    engine = RecommendationEngine(CATALOG, TieRanker())
    by_name = {item["name"]: item for item in CATALOG}

    res = engine.recommend(message="국물 빼고 저녁 추천", state={})
    assert res["status"] == "succeeded"
    excluded = set(res["state"]["excluded_ids"])

    for kept_name in ("비빔국수", "막국수", "외국어 표현 다섯 개 익히기"):
        assert by_name[kept_name]["id"] not in excluded
    for soup_name in ("소고기무국", "잔치국수", "칼국수", "콩국수", "쌀국수", "들깨칼국수", "우동"):
        assert by_name[soup_name]["id"] in excluded
    for exempt_name in ("야키우동", "붓카케우동"):
        assert by_name[exempt_name]["id"] not in excluded


def test_cross_family_leisure_exclusions_and_subject_particles():
    engine = RecommendationEngine(CATALOG, TieRanker())
    by_name = {item["name"]: item for item in CATALOG}

    res_game = engine.recommend(message="게임 빼고", state={"domain": "leisure"})
    assert res_game["status"] == "succeeded"
    excluded_game = set(res_game["state"]["excluded_ids"])
    for game_name in ("친구와 보드게임 하기", "다트 게임 하기", "스도쿠 풀기"):
        assert by_name[game_name]["id"] in excluded_game
    assert res_game["recommendation"]["id"] not in excluded_game

    res_book = engine.recommend(message="책 말고", state={"domain": "leisure"})
    assert res_book["status"] == "succeeded"
    excluded_book = set(res_book["state"]["excluded_ids"])
    assert by_name["도서관에서 책 고르기"]["id"] in excluded_book
    assert by_name["읽은 책 감상문 쓰기"]["id"] in excluded_book
    assert by_name["단편소설 읽기"]["id"] in excluded_book
    for non_book_name in (
        "동네 공원 산책",
        "강변 산책",
        "동네 사진 산책",
        "책상 한 구역 정리하기",
        "책장 한 칸 정리하기",
        "펠트 책갈피 만들기",
    ):
        assert by_name[non_book_name]["id"] not in excluded_book
    assert res_book["recommendation"]["id"] not in excluded_book

    res_noodle_ga = engine.recommend(message="면이 싫어 저녁 추천", state={})
    assert res_noodle_ga["status"] == "succeeded"
    excluded_noodle = set(res_noodle_ga["state"]["excluded_ids"])
    assert by_name["라면"]["id"] in excluded_noodle
    assert by_name["비빔국수"]["id"] in excluded_noodle
    assert res_noodle_ga["recommendation"]["id"] not in excluded_noodle

    res_soup_ga = engine.recommend(message="국물이 싫어요", state={})
    assert res_soup_ga["status"] == "succeeded"
    excluded_soup = set(res_soup_ga["state"]["excluded_ids"])
    assert by_name["김치찌개"]["id"] in excluded_soup
    assert by_name["소고기무국"]["id"] in excluded_soup
    assert res_soup_ga["recommendation"]["id"] not in excluded_soup

    res_spicy_do = engine.recommend(message="매운 음식도 싫어 점심 추천", state={})
    assert res_spicy_do["status"] == "succeeded"
    assert res_spicy_do["state"]["constraints"].get("spicy") is False
    assert "unverified_exclusion" not in res_spicy_do["state"]["constraints"]
    assert "매운맛" not in res_spicy_do["recommendation"]["tags"]


def test_explain_personalization_net_score_guard():
    candidate = {
        "id": "x",
        "name": "비빔밥",
        "tags": ["따뜻함", "한식"],
        "attributes": {},
    }
    # +1 name (*2 = +2) and +1 tag (+1) outweighed by -4 tag => net score -1 <= 0.
    context_negative = {
        "preferred_tags": {"따뜻한": 1, "한식": -4},
        "preferred_names": {"비빔밥": 1},
        "temperament": "calm",
    }
    assert preference_score(candidate, context_negative) <= 0
    assert explain_personalization(candidate, context_negative) == {
        "matched_name": None,
        "matched_tags": [],
        "temperament": "calm",
        "temperament_matched": True,
    }

    # +1 tag (+1) cancelled by -1 tag => net score 0.
    context_zero = {
        "preferred_tags": {"따뜻한": 1, "한식": -1},
        "preferred_names": {},
        "temperament": None,
    }
    assert preference_score(candidate, context_zero) == 0
    assert explain_personalization(candidate, context_zero) == {
        "matched_name": None,
        "matched_tags": [],
        "temperament": None,
        "temperament_matched": False,
    }
