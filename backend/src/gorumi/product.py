"""Pet, daily questions, feedback and server-owned growth API."""
from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from copy import deepcopy
from datetime import date as Date
from importlib.resources import files
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import delete, select

from gorumi.database import Conversation, RecommendationJob, utcnow
from gorumi.growth import (
    growth_summary,
    kst_date,
    lock_account,
    revoke_source,
    set_reward,
)
from gorumi.personalization import (
    explain_personalization,
    learned_tastes,
    preference_context,
    select_personalized,
)
from gorumi.pii import mask_pii
from gorumi.product_models import (
    ConversationFeedback,
    DailyQuestion,
    GrowthEvent,
    Pet,
    PreferenceCorrection,
)
from gorumi.product_schemas import (
    ConsentInput,
    CreatePet,
    InitialAnswerInput,
    LearningInput,
    PetName,
    ReactionInput,
    TasteCorrectionInput,
    ValueInput,
)

BANK = json.loads(files("gorumi").joinpath("data/questions.json").read_text())
INITIAL = {question["id"]: question for question in BANK["initial"]}
RATINGS = {"like", "neutral", "dislike"}


def public_options(content):
    return [{"id": option["id"], "text": option["text"]} for option in content["options"]]


def validate_initial(question_id, value):
    question = INITIAL.get(question_id)
    if question is None:
        raise HTTPException(404, "처음 취향 질문을 찾을 수 없어요.")
    if value is not None and value not in {option["id"] for option in question["options"]}:
        raise HTTPException(422, "제시된 선택지에서 골라 주세요.")


def require_pet(session, owner_id):
    pet = session.get(Pet, owner_id)
    if pet is None:
        raise HTTPException(409, "먼저 펫을 만들어 주세요.")
    return pet


def profile_response(session, owner_id, now):
    pet = session.get(Pet, owner_id)
    answers = pet.initial_answers if pet else {}
    day = kst_date(now)
    questions = []
    for question in INITIAL.values():
        saved = answers.get(question["id"], {})
        first = saved.get("first_date")
        questions.append({"id": question["id"], "prompt": question["prompt"],
                          "options": public_options(question), "answer": saved.get("option_id"),
                          "first_answered_date": first, "editable": first is None or first == day})
    return {"user_id": owner_id, "server_date": day, "pet": None if not pet else {
        "name": pet.name,
        "temperament": pet.temperament,
        "age_confirmed": pet.age_confirmed,
        "shared_training_consent": pet.shared_training_consent,
        **growth_summary(session, owner_id, now),
    }, "initial_questions": questions}


def daily_summary(row):
    return {"id": row.id, "provided_date": row.provided_date,
            "prompt": "삭제한 질문" if row.deleted else row.content["prompt"],
            "completed": bool(not row.deleted and (row.rating or row.answer)),
            "deleted": row.deleted, "learning_included": row.learning_included}


def daily_detail(row, now):
    today = row.provided_date == kst_date(now)
    return {**daily_summary(row), "options": public_options(row.content),
            "server_date": kst_date(now), "pet_answer": row.pet_answer,
            "rating": row.rating, "answer": row.answer,
            "rating_editable": today or not row.rating_ever,
            "answer_editable": today or not row.answer_ever,
            "rating_needs_confirmation": not today and not row.rating_ever,
            "answer_needs_confirmation": not today and not row.answer_ever}


def get_daily(session, owner_id, question_id):
    row = session.get(DailyQuestion, question_id)
    if row is None or row.owner_id != owner_id or row.deleted:
        raise HTTPException(404, "오늘의 질문 기록을 찾을 수 없어요.")
    return row


def get_conversation(session, owner_id, conversation_id):
    row = session.get(Conversation, conversation_id)
    if row is None or row.owner_id != owner_id:
        raise HTTPException(404, "대화를 찾을 수 없어요.")
    return row


def get_feedback(session, owner_id, conversation_id, *, create=False):
    get_conversation(session, owner_id, conversation_id)
    row = session.get(ConversationFeedback, conversation_id)
    if row is None and create:
        row = ConversationFeedback(conversation_id=conversation_id, owner_id=owner_id,
                                   ratings={}, learning_included=True)
        session.add(row)
        session.flush()
    return row


def feedback_response(row):
    return {"ratings": row.ratings if row else {},
            "actual_choice": row.actual_choice if row else None,
            "learning_included": row.learning_included if row else True}


def sync_daily_rewards(session, row, now):
    for kind in ["rating", "answer"]:
        set_reward(session, row.owner_id, "daily", row.id, kind, bool(getattr(row, kind)),
                   included=row.learning_included and not row.deleted, now=now)


def sync_conversation_rewards(session, row, now):
    succeeded = session.scalar(select(RecommendationJob.id).where(
        RecommendationJob.conversation_id == row.conversation_id,
        RecommendationJob.owner_id == row.owner_id,
        RecommendationJob.status == "succeeded",
    ).limit(1)) is not None
    for component, valid in [("recommendation", succeeded), ("rating", bool(row.ratings)),
                             ("actual_choice", bool(row.actual_choice))]:
        set_reward(session, row.owner_id, "ask", row.conversation_id, component, valid,
                   included=row.learning_included, now=now)


def award_ask_result(session, owner_id, conversation_id, *, now=None):
    feedback = session.get(ConversationFeedback, conversation_id)
    set_reward(session, owner_id, "ask", conversation_id, "recommendation", True,
               included=feedback.learning_included if feedback else True, now=now)


def purge_product_data(session, owner_id):
    """Account deletion only; individual deletions retain anonymous reward receipts."""
    for model in [PreferenceCorrection, ConversationFeedback, DailyQuestion, GrowthEvent, Pet]:
        session.execute(delete(model).where(model.owner_id == owner_id))


def create_product_router(database, owner_dependency, ranker, settings, *, clock=None):
    router = APIRouter(prefix="/v1", tags=["product"])
    owner = Depends(owner_dependency)
    clock = clock or utcnow
    # A fixed striped lock set bounds memory while serializing repeated opens of each record.
    prediction_locks = [Lock() for _ in range(32)]

    def mutation(session, owner_id):
        if lock_account(session, owner_id) is None:
            raise HTTPException(401, "다시 로그인해 주세요.")

    @router.get("/profile")
    def get_profile(owner_id: str = owner):
        with database.session() as session:
            return profile_response(session, owner_id, clock())

    @router.post("/pet")
    def create_pet(body: CreatePet, owner_id: str = owner):
        for qid, value in body.answers.items():
            validate_initial(qid, value)
        raw_body = json.dumps(body.model_dump(), sort_keys=True).encode()
        fingerprint = hashlib.sha256(raw_body).hexdigest()
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            pet = session.get(Pet, owner_id)
            if pet:
                if pet.creation_fingerprint != fingerprint:
                    raise HTTPException(
                        409,
                        "이미 함께하는 펫이 있어요. 이름은 프로필에서 바꿀 수 있어요.",
                    )
                return profile_response(session, owner_id, clock())
            now = clock()
            pet = Pet(
                owner_id=owner_id,
                name=body.name,
                temperament=body.temperament,
                creation_fingerprint=fingerprint,
                initial_answers={
                    qid: {"option_id": value, "first_date": kst_date(now)}
                    for qid, value in body.answers.items()
                },
                age_confirmed=body.age_confirmed,
                shared_training_consent=body.shared_training_consent,
                consent_updated_at=now,
            )
            session.add(pet)
            session.flush()
            for qid in body.answers:
                set_reward(session, owner_id, "initial", qid, "answer", True, now=now)
            return profile_response(session, owner_id, now)

    @router.patch("/pet")
    def rename_pet(body: PetName, owner_id: str = owner):
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            require_pet(session, owner_id).name = body.name
            session.flush()
            return profile_response(session, owner_id, clock())

    @router.put("/consent")
    def update_consent(body: ConsentInput, owner_id: str = owner):
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            pet = require_pet(session, owner_id)
            now = clock()
            pet.shared_training_consent = body.shared_training_consent
            pet.consent_updated_at = now
            session.flush()
            return profile_response(session, owner_id, now)

    @router.get("/tastes")
    def get_tastes(owner_id: str = owner):
        with database.session() as session:
            require_pet(session, owner_id)
            return learned_tastes(session, owner_id)

    @router.post("/tastes/corrections")
    def add_taste_correction(body: TasteCorrectionInput, owner_id: str = owner):
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            require_pet(session, owner_id)
            existing = session.scalar(
                select(PreferenceCorrection).where(
                    PreferenceCorrection.owner_id == owner_id,
                    PreferenceCorrection.taste_key == body.key,
                )
            )
            if existing is None:
                session.add(
                    PreferenceCorrection(
                        id=str(uuid4()),
                        owner_id=owner_id,
                        taste_key=body.key,
                        label=body.label,
                        created_at=clock(),
                    )
                )
                session.flush()
            return learned_tastes(session, owner_id)

    @router.delete("/tastes/corrections")
    def delete_taste_correction(
        key: str = Query(..., min_length=3, max_length=512, pattern=r"(?s)^(tag|name):.+$"),
        owner_id: str = owner,
    ):
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            require_pet(session, owner_id)
            session.execute(
                delete(PreferenceCorrection).where(
                    PreferenceCorrection.owner_id == owner_id,
                    PreferenceCorrection.taste_key == key,
                )
            )
            session.flush()
            return learned_tastes(session, owner_id)

    @router.put("/initial-answers/{question_id}")
    def initial_answer(question_id: str, body: InitialAnswerInput, owner_id: str = owner):
        validate_initial(question_id, body.option_id)
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            pet = require_pet(session, owner_id)
            now = clock()
            answers = deepcopy(pet.initial_answers)
            saved = answers.get(question_id, {})
            if saved.get("first_date") and saved["first_date"] != kst_date(now):
                # Exact replay remains safe after midnight; no content or reward changes.
                if saved.get("option_id") == body.option_id:
                    return profile_response(session, owner_id, now)
                raise HTTPException(
                    409,
                    "처음 답한 날이 지나 이 답을 바꾸거나 다시 입력할 수 없어요.",
                )
            if body.option_id is not None:
                saved.setdefault("first_date", kst_date(now))
            if saved:
                saved["option_id"] = body.option_id
                answers[question_id] = saved
                pet.initial_answers = answers
            set_reward(session, owner_id, "initial", question_id, "answer",
                       body.option_id is not None, now=now)
            session.flush()
            return profile_response(session, owner_id, now)

    @router.get("/daily-questions")
    def daily_questions(date: Date | None = None, owner_id: str = owner):
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            require_pet(session, owner_id)
            now = clock()
            day = date.isoformat() if date else kst_date(now)
            rows = list(session.scalars(select(DailyQuestion).where(
                DailyQuestion.owner_id == owner_id, DailyQuestion.provided_date == day,
            ).order_by(DailyQuestion.slot)))
            if not rows and day != kst_date(now):
                raise HTTPException(404, "그날 제공된 질문 기록이 없어요.")
            if not rows:
                past_contents = list(
                    session.scalars(
                        select(DailyQuestion.content)
                        .where(DailyQuestion.owner_id == owner_id)
                        .order_by(DailyQuestion.provided_date.desc(), DailyQuestion.slot.desc())
                    )
                )
                seen_order: list[str] = []
                seen_set: set[str] = set()
                for past in past_contents:
                    qid = past.get("id") if isinstance(past, dict) else None
                    if qid and qid not in seen_set:
                        seen_set.add(qid)
                        seen_order.append(qid)

                seed = int(hashlib.sha256(owner_id.encode()).hexdigest()[:8], 16)
                shuffled = list(BANK["daily"])
                random.Random(seed).shuffle(shuffled)
                unseen = [item for item in shuffled if item["id"] not in seen_set]

                chosen: list[dict] = []
                chosen_ids: set[str] = set()
                used_categories: set[str] = set()
                for item in unseen:
                    category = item.get("category")
                    if category not in used_categories:
                        chosen.append(item)
                        chosen_ids.add(item["id"])
                        if category:
                            used_categories.add(category)
                        if len(chosen) == 3:
                            break
                if len(chosen) < 3:
                    for item in unseen:
                        if item["id"] not in chosen_ids:
                            chosen.append(item)
                            chosen_ids.add(item["id"])
                            if len(chosen) == 3:
                                break
                if len(chosen) < 3:
                    by_id = {item["id"]: item for item in BANK["daily"]}
                    for qid in reversed(seen_order):
                        if qid in by_id and qid not in chosen_ids:
                            chosen.append(by_id[qid])
                            chosen_ids.add(qid)
                            if len(chosen) == 3:
                                break

                for slot, item in enumerate(chosen):
                    content = deepcopy(item)
                    content["version"] = BANK["version"]
                    row = DailyQuestion(id=str(uuid4()), owner_id=owner_id,
                                        provided_date=day, slot=slot, content=content,
                                        rating_ever=False, answer_ever=False,
                                        learning_included=True, deleted=False)
                    session.add(row)
                    rows.append(row)
                session.flush()
            summaries = [daily_summary(row) for row in rows]
            return {"server_date": kst_date(now), "date": day, "completed": sum(
                item["completed"] for item in summaries), "total": 3, "questions": summaries}

    @router.get("/daily-history")
    def daily_history(owner_id: str = owner):
        with database.session() as session:
            rows = session.scalars(select(DailyQuestion).where(
                DailyQuestion.owner_id == owner_id, DailyQuestion.deleted.is_(False),
            ).order_by(DailyQuestion.provided_date.desc(), DailyQuestion.slot).limit(100))
            return {"questions": [daily_summary(row) for row in rows]}

    @router.get("/daily-questions/{question_id}")
    def read_daily(question_id: str, owner_id: str = owner):
        with database.session() as session:
            return daily_detail(get_daily(session, owner_id, question_id), clock())

    @router.post("/daily-questions/{question_id}/open")
    def open_daily(question_id: str, owner_id: str = owner):
        q_hash = int(hashlib.sha256(question_id.encode()).hexdigest()[:8], 16)
        index = q_hash % len(prediction_locks)
        with prediction_locks[index]:
            with database.session() as session:
                row = get_daily(session, owner_id, question_id)
                require_pet(session, owner_id)
                if row.pet_answer:
                    return daily_detail(row, clock())
                content = deepcopy(row.content)
                context = preference_context(session, owner_id)
            if not ranker.ready:
                raise HTTPException(503, "펫이 답을 준비하는 중이에요. 잠시 후 다시 시도해 주세요.")
            candidates = [{"id": option["id"], "name": option["text"],
                           "tags": option.get("tags", [])} for option in content["options"]]
            try:
                ranked = ranker.rank(content["prompt"], candidates, context)
                if len(ranked) != len(candidates) or set(ranked) != {c["id"] for c in candidates}:
                    raise ValueError("invalid model choice")
                selected = select_personalized(candidates, ranked, context)
                exp = explain_personalization(selected, context)
                temperament_labels = {
                    "calm": "차분한 성격",
                    "curious": "호기심 많은 성격",
                    "practical": "실속 있는 성격",
                }
                if exp["matched_tags"] or exp["matched_name"]:
                    matched = exp["matched_tags"][0] if exp["matched_tags"] else exp["matched_name"]
                    reason = f"평소 '{matched}' 쪽 취향과 지금 상황을 함께 참고해 골랐어요."
                elif exp["temperament_matched"] and exp["temperament"] in temperament_labels:
                    reason = (
                        f"{temperament_labels[exp['temperament']]}대로 "
                        "이 상황에서 어울리는 답을 골라봤어요."
                    )
                else:
                    reason = "이 상황에서 해볼 만한 선택으로 골랐어요."
                answer = {
                    "text": selected["name"],
                    "reason": reason,
                    "backend": ranker.info().get("backend", "laya"),
                }
            except Exception as exc:
                raise HTTPException(503, "답을 고르지 못했어요. 다시 시도해 주세요.") from exc
            # Never hold a DB transaction/account lock across Laya inference. Deletion or
            # account withdrawal during inference wins; reopening never rerolls an answer.
            with database.write_lock(), database.session.begin() as session:
                mutation(session, owner_id)
                row = get_daily(session, owner_id, question_id)
                if row.pet_answer is None:
                    row.pet_answer = answer
                return daily_detail(row, clock())

    @router.put("/daily-questions/{question_id}/reactions")
    def daily_reaction(question_id: str, body: ReactionInput, owner_id: str = owner):
        if body.kind == "rating" and body.value is not None and body.value not in RATINGS:
            raise HTTPException(422, "평가는 좋아요·보통이에요·아쉬워요 중에서 골라 주세요.")
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            row = get_daily(session, owner_id, question_id)
            if row.pet_answer is None:
                raise HTTPException(409, "펫의 답을 먼저 확인해 주세요.")
            now = clock()
            value = mask_pii(body.value) if body.kind == "answer" else body.value
            old = getattr(row, body.kind)
            ever = getattr(row, body.kind + "_ever")
            if old == value:
                return daily_detail(row, now)
            if row.provided_date != kst_date(now):
                if ever or value is None:
                    raise HTTPException(409, "질문 제공일이 지나 이 반응은 바꿀 수 없어요.")
                if not body.confirm_late:
                    raise HTTPException(
                        409,
                        "저장 후 수정·지우기가 불가능해요. 확인 후 저장해 주세요.",
                    )
            setattr(row, body.kind, value)
            if value is not None:
                setattr(row, body.kind + "_ever", True)
            sync_daily_rewards(session, row, now)
            return daily_detail(row, now)

    @router.put("/daily-questions/{question_id}/learning")
    def daily_learning(question_id: str, body: LearningInput, owner_id: str = owner):
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            row = get_daily(session, owner_id, question_id)
            row.learning_included = body.included
            sync_daily_rewards(session, row, clock())
            return daily_detail(row, clock())

    @router.delete("/daily-questions/{question_id}", status_code=204)
    def delete_daily(question_id: str, owner_id: str = owner):
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            row = session.get(DailyQuestion, question_id)
            if row is None or row.owner_id != owner_id:
                raise HTTPException(404, "질문을 찾을 수 없어요.")
            revoke_source(session, owner_id, "daily", row.id)
            deleted_id = row.content.get("id") if isinstance(row.content, dict) else None
            row.deleted = True
            row.learning_included = False
            row.content = {"id": deleted_id} if deleted_id else {}
            row.pet_answer = None
            row.rating = row.answer = None
            return Response(status_code=204)

    @router.get("/conversations")
    def conversations(owner_id: str = owner):
        with database.session() as session:
            records = list(
                session.scalars(
                    select(Conversation)
                    .where(Conversation.owner_id == owner_id)
                    .order_by(Conversation.created_at.desc())
                    .limit(100)
                )
            )
            if not records:
                return {"conversations": []}
            conv_ids = [c.id for c in records]
            jobs_by_conv: dict[str, list[RecommendationJob]] = defaultdict(list)
            for job in session.scalars(
                select(RecommendationJob)
                .where(RecommendationJob.conversation_id.in_(conv_ids))
                .order_by(RecommendationJob.created_at)
            ):
                jobs_by_conv[job.conversation_id].append(job)
            result = []
            for conversation in records:
                jobs = jobs_by_conv[conversation.id]
                title = (
                    (jobs[0].payload.get("message") or "함께 고른 질문")[:120]
                    if jobs
                    else "함께 고른 질문"
                )
                result.append(
                    {
                        "id": conversation.id,
                        "title": title,
                        "status": jobs[-1].status if jobs else "queued",
                    }
                )
            return {"conversations": result}

    @router.get("/conversations/{conversation_id}/feedback")
    def conversation_feedback(conversation_id: str, owner_id: str = owner):
        with database.session() as session:
            return feedback_response(get_feedback(session, owner_id, conversation_id))

    @router.put("/conversations/{conversation_id}/ratings/{request_id}")
    def rate_recommendation(
        conversation_id: str,
        request_id: str,
        body: ValueInput,
        owner_id: str = owner,
    ):
        if body.value is not None and body.value not in RATINGS:
            raise HTTPException(422, "평가는 좋아요·보통이에요·아쉬워요 중에서 골라 주세요.")
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            row = get_feedback(session, owner_id, conversation_id, create=True)
            job = session.get(RecommendationJob, request_id)
            if job is None or job.owner_id != owner_id or job.conversation_id != conversation_id:
                raise HTTPException(404, "추천을 찾을 수 없어요.")
            if job.status != "succeeded":
                raise HTTPException(409, "완료된 추천에만 평가를 남길 수 있어요.")
            ratings = dict(row.ratings)
            if body.value is None:
                ratings.pop(request_id, None)
            else:
                ratings[request_id] = body.value
            row.ratings = ratings
            sync_conversation_rewards(session, row, clock())
            return feedback_response(row)

    @router.put("/conversations/{conversation_id}/actual-choice")
    def actual_choice(conversation_id: str, body: ValueInput, owner_id: str = owner):
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            row = get_feedback(session, owner_id, conversation_id, create=True)
            if session.scalar(select(RecommendationJob.id).where(
                RecommendationJob.conversation_id == conversation_id,
                RecommendationJob.status == "succeeded",
            ).limit(1)) is None:
                raise HTTPException(409, "추천을 받은 뒤 실제 선택을 남겨 주세요.")
            row.actual_choice = mask_pii(body.value)
            sync_conversation_rewards(session, row, clock())
            return feedback_response(row)

    @router.put("/conversations/{conversation_id}/learning")
    def conversation_learning(conversation_id: str, body: LearningInput, owner_id: str = owner):
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            row = get_feedback(session, owner_id, conversation_id, create=True)
            row.learning_included = body.included
            sync_conversation_rewards(session, row, clock())
            return feedback_response(row)

    @router.delete("/conversations/{conversation_id}", status_code=204)
    def delete_conversation(conversation_id: str, owner_id: str = owner):
        with database.write_lock(), database.session.begin() as session:
            mutation(session, owner_id)
            get_conversation(session, owner_id, conversation_id)
            revoke_source(session, owner_id, "ask", conversation_id)
            session.execute(
                delete(ConversationFeedback).where(
                    ConversationFeedback.conversation_id == conversation_id
                )
            )
            session.execute(
                delete(RecommendationJob).where(
                    RecommendationJob.conversation_id == conversation_id
                )
            )
            session.execute(delete(Conversation).where(Conversation.id == conversation_id))
            return Response(status_code=204)

    return router
