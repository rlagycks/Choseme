"""Small, transparent scores from this account's explicit, included responses only."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Callable
from importlib.resources import files

from sqlalchemy import or_, select

from gorumi.database import Conversation, RecommendationJob
from gorumi.growth import kst_date
from gorumi.product_models import (
    ConversationFeedback,
    DailyQuestion,
    Pet,
    PreferenceCorrection,
)

_INITIAL = json.loads(files("gorumi").joinpath("data/questions.json").read_text())["initial"]

_SYNONYM_GROUPS: tuple[set[str], ...] = ({"따뜻한", "따뜻함"}, {"차분한", "차분함"})

TEMPERAMENT_LABELS: dict[str, str] = {
    "calm": "차분한 성격",
    "curious": "호기심 많은 성격",
    "practical": "실속 있는 성격",
}

_TAG_TO_CATALOG_TAGS: dict[str, set[str]] = {
    "따뜻한": {"따뜻함", "국물", "국", "찌개", "죽"},
    "차분한": {"차분함", "휴식", "읽기", "감상"},
    "가벼운": {"가벼운식사", "샐러드", "간식", "샌드위치"},
    "간단한": {"간편식", "한그릇"},
    "저렴한": {"실속"},
    "실내": {"집"},
    "산책": {"야외", "자연"},
    "운동": {"몸움직이기", "활동"},
    "창작": {"만들기", "공예", "미술", "쓰기", "요리"},
    "새로운": {"호기심", "다른식문화", "배우기", "문화", "관찰"},
    "다양한": {"다른식문화", "호기심", "문화"},
}

_TAG_TO_ATTRS: dict[str, Callable[[dict], bool]] = {
    "간단한": lambda attrs: attrs.get("effort") == "low",
    "저렴한": lambda attrs: attrs.get("cost_level") in {"free", "low"},
    "혼자": lambda attrs: attrs.get("company") == "alone",
    "실내": lambda attrs: attrs.get("indoor") is True,
}


def _expand_tag(tag: str) -> set[str]:
    expanded = {tag}
    for group in _SYNONYM_GROUPS:
        if tag in group:
            expanded.update(group)
    return expanded


def _expand_corrected_keys(corrected_keys: set[str]) -> set[str]:
    expanded = set(corrected_keys)
    for key in corrected_keys:
        if not key.startswith("tag:"):
            continue
        expanded.update(f"tag:{synonym}" for synonym in _expand_tag(key[4:]))
    return expanded


def _tag_matches_candidate(tag: str, candidate: dict) -> bool:
    cand_tags = set(candidate.get("tags") or [])
    attrs = candidate.get("attributes") or {}
    for variant in _expand_tag(tag):
        if variant in cand_tags:
            return True
        mapped_tags = _TAG_TO_CATALOG_TAGS.get(variant)
        if mapped_tags and (cand_tags & mapped_tags):
            return True
        attr_fn = _TAG_TO_ATTRS.get(variant)
        if attr_fn is not None and attr_fn(attrs):
            return True
    return False


def _taste_label(taste_key: str) -> str:
    kind, value = taste_key.split(":", 1)
    if kind == "tag":
        return f"{value} 선택을 자주 좋아했어요"
    return f"{value} 관련 선택이 자주 보였어요"


def _accumulate_signals(
    pet,
    daily,
    feedback,
    jobs_by_id,
    first_job_by_conv=None,
    valid_convs=None,
    *,
    collect_evidence: bool = False,
):
    tags: Counter[str] = Counter()
    names: Counter[str] = Counter()
    evidence_by_key: defaultdict[str, dict[tuple[str, str], dict]] = defaultdict(dict)

    def record_tag(tag: str, delta: int, ev: dict | None):
        tags[tag] += delta
        if collect_evidence and delta > 0 and ev is not None:
            evidence_by_key[f"tag:{tag}"].setdefault((ev["source_type"], ev["source_id"]), ev)

    def record_name(name: str, delta: int, ev: dict | None):
        names[name] += delta
        if collect_evidence and delta > 0 and ev is not None:
            evidence_by_key[f"name:{name}"].setdefault((ev["source_type"], ev["source_id"]), ev)

    if pet:
        for question in _INITIAL:
            value = pet.initial_answers.get(question["id"], {}).get("option_id")
            for option in question["options"]:
                if option["id"] == value:
                    ev = (
                        {
                            "source_type": "initial",
                            "source_id": question["id"],
                            "meaning": "초기 취향 질문에서 골랐어요",
                            "question": question["prompt"],
                            "detail": option["text"],
                        }
                        if collect_evidence
                        else None
                    )
                    for tag in option.get("tags", []):
                        record_tag(tag, 1, ev)

    for row in daily:
        prompt = row.content.get("prompt", "")
        options = row.content.get("options", [])
        for option in options:
            if row.answer == option["text"]:
                ev = (
                    {
                        "source_type": "daily_answer",
                        "source_id": row.id,
                        "meaning": "이 상황에서 고르고 싶다고 답했어요",
                        "question": prompt,
                        "detail": row.answer,
                    }
                    if collect_evidence
                    else None
                )
                record_name(option["text"], 2, ev)
                for tag in option.get("tags", []):
                    record_tag(tag, 1, ev)
            if row.pet_answer and row.pet_answer.get("text") == option["text"]:
                delta = {"like": 1, "dislike": -1}.get(row.rating, 0)
                if delta:
                    ev = (
                        {
                            "source_type": "daily_rating",
                            "source_id": row.id,
                            "meaning": "오늘의 질문에서 펫의 답을 좋게 평가했어요",
                            "question": prompt,
                            "detail": row.pet_answer["text"],
                        }
                        if collect_evidence and delta > 0
                        else None
                    )
                    record_name(option["text"], delta, ev)
                    for tag in option.get("tags", []):
                        record_tag(tag, delta, ev)
        if row.answer and row.answer not in {x["text"] for x in options}:
            ev = (
                {
                    "source_type": "daily_answer",
                    "source_id": row.id,
                    "meaning": "이 상황에서 고르고 싶다고 답했어요",
                    "question": prompt,
                    "detail": row.answer,
                }
                if collect_evidence
                else None
            )
            record_name(row.answer, 2, ev)

    for row in feedback:
        if valid_convs is not None and row.conversation_id not in valid_convs:
            continue
        first_job = first_job_by_conv.get(row.conversation_id) if first_job_by_conv else None
        conv_prompt = (first_job.payload.get("message") if first_job else None) or "함께 고른 질문"
        if row.actual_choice:
            ev = (
                {
                    "source_type": "ask_actual_choice",
                    "source_id": row.conversation_id,
                    "meaning": "실제로 선택했다고 기록했어요",
                    "question": conv_prompt,
                    "detail": row.actual_choice,
                }
                if collect_evidence
                else None
            )
            record_name(row.actual_choice, 2, ev)
        if row.ratings:
            for job_id, rating in row.ratings.items():
                job = jobs_by_id.get(job_id)
                if job is None:
                    continue
                candidate = (job.result or {}).get("recommendation") or {}
                delta = {"like": 1, "dislike": -1}.get(rating, 0)
                if candidate.get("name") and delta:
                    job_prompt = job.payload.get("message") or conv_prompt
                    ev = (
                        {
                            "source_type": "ask_rating",
                            "source_id": job.id,
                            "meaning": "추천을 좋게 평가했어요",
                            "question": job_prompt,
                            "detail": candidate["name"],
                        }
                        if collect_evidence and delta > 0
                        else None
                    )
                    record_name(candidate["name"], delta, ev)
                    for tag in candidate.get("tags", []):
                        record_tag(tag, delta, ev)

    return tags, names, evidence_by_key


def _load_daily_and_feedback(session, owner_id):
    daily = list(
        session.scalars(
            select(DailyQuestion)
            .where(
                DailyQuestion.owner_id == owner_id,
                DailyQuestion.deleted.is_(False),
                DailyQuestion.learning_included.is_(True),
            )
            .order_by(DailyQuestion.created_at.desc())
            .limit(100)
        )
    )
    feedback = list(
        session.scalars(
            select(ConversationFeedback)
            .join(Conversation, Conversation.id == ConversationFeedback.conversation_id)
            .where(
                ConversationFeedback.owner_id == owner_id,
                ConversationFeedback.learning_included.is_(True),
            )
            .order_by(Conversation.created_at.desc(), ConversationFeedback.conversation_id.desc())
            .limit(100)
        )
    )
    return daily, feedback


def preference_context(session, owner_id):
    pet_rows = session.execute(
        select(Pet, PreferenceCorrection.taste_key)
        .outerjoin(PreferenceCorrection, PreferenceCorrection.owner_id == Pet.owner_id)
        .where(Pet.owner_id == owner_id)
    ).all()
    pet = pet_rows[0][0] if pet_rows else None
    corrected_keys = _expand_corrected_keys({row[1] for row in pet_rows if row[1] is not None})

    daily, feedback = _load_daily_and_feedback(session, owner_id)
    job_ids = {job_id for row in feedback if row.ratings for job_id in row.ratings}
    jobs_by_id: dict[str, RecommendationJob] = {}
    if job_ids:
        jobs_by_id = {
            job.id: job
            for job in session.scalars(
                select(RecommendationJob).where(
                    RecommendationJob.id.in_(list(job_ids)),
                    RecommendationJob.owner_id == owner_id,
                )
            )
        }

    tags, names, _ = _accumulate_signals(
        pet, daily, feedback, jobs_by_id, collect_evidence=False
    )
    tag_scores = {
        key: max(-5, min(5, value))
        for key, value in tags.most_common()
        if value and f"tag:{key}" not in corrected_keys
    }
    name_scores = {
        key: max(-5, min(5, value))
        for key, value in names.most_common()
        if value and f"name:{key}" not in corrected_keys
    }
    return {
        "preferred_tags": tag_scores,
        "preferred_names": name_scores,
        "temperament": pet.temperament if pet else None,
        "has_preferences": bool(tag_scores or name_scores),
    }


def learned_tastes(session, owner_id) -> dict:
    pet = session.get(Pet, owner_id)
    corrections = list(
        session.scalars(
            select(PreferenceCorrection)
            .where(PreferenceCorrection.owner_id == owner_id)
            .order_by(PreferenceCorrection.created_at.desc(), PreferenceCorrection.taste_key)
        )
    )
    corrected_keys = _expand_corrected_keys({row.taste_key for row in corrections})

    daily, feedback = _load_daily_and_feedback(session, owner_id)
    conv_ids = [row.conversation_id for row in feedback]
    job_ids = {job_id for row in feedback if row.ratings for job_id in row.ratings}
    valid_convs: set[str] | None = None
    jobs_by_id: dict[str, RecommendationJob] = {}
    first_job_by_conv: dict[str, RecommendationJob] = {}

    if conv_ids:
        valid_convs = set(
            session.scalars(
                select(Conversation.id).where(
                    Conversation.id.in_(conv_ids),
                    Conversation.owner_id == owner_id,
                )
            )
        )
        filters = [RecommendationJob.conversation_id.in_(conv_ids)]
        if job_ids:
            filters.append(RecommendationJob.id.in_(list(job_ids)))
        for job in session.scalars(
            select(RecommendationJob)
            .where(RecommendationJob.owner_id == owner_id, or_(*filters))
            .order_by(RecommendationJob.created_at)
        ):
            jobs_by_id[job.id] = job
            if job.conversation_id not in first_job_by_conv:
                first_job_by_conv[job.conversation_id] = job

    tags, names, evidence_by_key = _accumulate_signals(
        pet,
        daily,
        feedback,
        jobs_by_id,
        first_job_by_conv=first_job_by_conv,
        valid_convs=valid_convs,
        collect_evidence=True,
    )

    scored_tastes: list[tuple[int, int, str, list[dict]]] = []
    for taste_key, ev_map in evidence_by_key.items():
        if taste_key in corrected_keys or len(ev_map) < 2:
            continue
        kind, value = taste_key.split(":", 1)
        net = tags[value] if kind == "tag" else names[value]
        if net <= 0:
            continue
        scored_tastes.append((net, len(ev_map), taste_key, list(ev_map.values())))

    scored_tastes.sort(key=lambda item: (-item[0], -item[1], item[2]))
    tastes = [
        {
            "key": taste_key,
            "label": _taste_label(taste_key),
            "evidence": evidence,
        }
        for _, _, taste_key, evidence in scored_tastes
    ]
    corrected = [
        {
            "key": row.taste_key,
            "label": row.label,
            "corrected_at": kst_date(row.created_at),
        }
        for row in corrections
    ]
    return {
        "pet_temperament": pet.temperament if pet else None,
        "enough_evidence": bool(tastes),
        "tastes": tastes,
        "corrected": corrected,
    }


def preference_score(candidate, context):
    preferred_tags = context.get("preferred_tags", {})
    names = context.get("preferred_names", {})
    tag_score = sum(
        delta
        for tag, delta in preferred_tags.items()
        if _tag_matches_candidate(tag, candidate)
    )
    return 2 * names.get(candidate["name"], 0) + tag_score


def temperament_bonus(candidate, context):
    attributes = candidate.get("attributes") or {}
    tags = set(candidate.get("tags") or [])
    temperament = context.get("temperament")
    if temperament == "practical":
        return (
            0.25 * (attributes.get("effort") == "low")
            + 0.25 * (attributes.get("cost_level") in {"low", "free"})
            + 0.15 * bool(tags & {"실속", "간편식"})
        )
    if temperament == "calm":
        return (
            0.25 * bool(tags & {"차분한", "차분함", "휴식", "읽기", "감상", "따뜻함", "부드러움"})
            + 0.15 * (attributes.get("effort") == "low")
            + 0.10 * (attributes.get("indoor") is True)
        )
    if temperament == "curious":
        return (
            0.30
            * bool(
                tags
                & {
                    "새로운",
                    "호기심",
                    "다른식문화",
                    "배우기",
                    "문화",
                    "창작",
                    "만들기",
                    "공예",
                    "미술",
                    "관찰",
                }
            )
            + 0.20
            * (
                candidate.get("family")
                in {
                    "world_plate",
                    "global_noodles",
                    "culture",
                    "learning",
                    "craft",
                    "drawing_design",
                    "cooking_hobby",
                }
            )
        )
    return 0.0


def explain_personalization(candidate: dict, context: dict) -> dict:
    preferred_tags = context.get("preferred_tags", {})
    preferred_names = context.get("preferred_names", {})
    net_positive = preference_score(candidate, context) > 0
    matched_name = (
        candidate["name"]
        if net_positive and preferred_names.get(candidate["name"], 0) > 0
        else None
    )
    matched_tags = (
        [
            tag
            for tag, delta in sorted(
                preferred_tags.items(),
                key=lambda item: (-item[1], item[0]),
            )
            if delta > 0 and _tag_matches_candidate(tag, candidate)
        ][:2]
        if net_positive
        else []
    )
    return {
        "matched_name": matched_name,
        "matched_tags": matched_tags,
        "temperament": context.get("temperament"),
        "temperament_matched": temperament_bonus(candidate, context) > 0,
    }


def select_personalized(candidates, ranked, context):
    by_id = {candidate["id"]: candidate for candidate in candidates}
    winner = min(
        ranked[:3],
        key=lambda key: (
            -preference_score(by_id[key], context),
            ranked.index(key) * 0.1 - temperament_bonus(by_id[key], context),
        ),
    )
    return by_id[winner]
