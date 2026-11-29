"""Small, transparent scores from this account's explicit, included responses only."""
from __future__ import annotations

import json
from collections import Counter
from importlib.resources import files

from sqlalchemy import select

from gorumi.database import RecommendationJob
from gorumi.product_models import ConversationFeedback, DailyQuestion, Pet

_INITIAL = json.loads(files("gorumi").joinpath("data/questions.json").read_text())["initial"]


def preference_context(session, owner_id):
    pet = session.get(Pet, owner_id)
    tags, names = Counter(), Counter()
    if pet:
        for question in _INITIAL:
            value = pet.initial_answers.get(question["id"], {}).get("option_id")
            for option in question["options"]:
                if option["id"] == value:
                    tags.update(option.get("tags", []))
    daily = session.scalars(select(DailyQuestion).where(
        DailyQuestion.owner_id == owner_id, DailyQuestion.deleted.is_(False),
        DailyQuestion.learning_included.is_(True),
    ).order_by(DailyQuestion.created_at.desc()).limit(100))
    for row in daily:
        for option in row.content["options"]:
            if row.answer == option["text"]:
                names[option["text"]] += 2
                tags.update(option.get("tags", []))
            if row.pet_answer and row.pet_answer["text"] == option["text"]:
                delta = {"like": 1, "dislike": -1}.get(row.rating, 0)
                names[option["text"]] += delta
                for tag in option.get("tags", []):
                    tags[tag] += delta
        if row.answer and row.answer not in {x["text"] for x in row.content["options"]}:
            names[row.answer] += 2
    feedback = session.scalars(select(ConversationFeedback).where(
        ConversationFeedback.owner_id == owner_id,
        ConversationFeedback.learning_included.is_(True),
    ).limit(100))
    for row in feedback:
        if row.actual_choice:
            names[row.actual_choice] += 2
        if row.ratings:
            jobs = session.scalars(select(RecommendationJob).where(
                RecommendationJob.id.in_(list(row.ratings)), RecommendationJob.owner_id == owner_id,
            ))
            for job in jobs:
                candidate = (job.result or {}).get("recommendation") or {}
                delta = {"like": 1, "dislike": -1}.get(row.ratings.get(job.id), 0)
                if candidate.get("name"):
                    names[candidate["name"]] += delta
                    for tag in candidate.get("tags", []):
                        tags[tag] += delta
    tag_scores = {key: max(-5, min(5, value)) for key, value in tags.most_common() if value}
    name_scores = {key: max(-5, min(5, value)) for key, value in names.most_common() if value}
    return {"preferred_tags": tag_scores, "preferred_names": name_scores,
            "temperament": pet.temperament if pet else None,
            "has_preferences": bool(tag_scores or name_scores)}


def preference_score(candidate, context):
    tags = context.get("preferred_tags", {})
    names = context.get("preferred_names", {})
    return 2 * names.get(candidate["name"], 0) + sum(tags.get(tag, 0) for tag in candidate.get("tags", []))


def temperament_bonus(candidate, context):
    attributes = candidate.get("attributes", {})
    temperament = context.get("temperament")
    if temperament == "practical":
        return 0.2 * (attributes.get("effort") == "low") + 0.2 * (attributes.get("cost_level") in {"low", "free"})
    if temperament == "calm":
        return 0.2 * ("차분한" in candidate.get("tags", [])) + 0.1 * (attributes.get("effort") == "low")
    if temperament == "curious":
        return 0.2 * ("새로운" in candidate.get("tags", []))
    return 0.0


def select_personalized(candidates, ranked, context):
    by_id = {candidate["id"]: candidate for candidate in candidates}
    winner = min(ranked[:3], key=lambda key: (
        -preference_score(by_id[key], context), ranked.index(key) * 0.1 - temperament_bonus(by_id[key], context),
    ))
    return by_id[winner]
