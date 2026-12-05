from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.exc import DBAPIError

from gorumi.database import Conversation, RecommendationJob, utcnow
from gorumi.growth import lock_account
from gorumi.personalization import preference_context
from gorumi.product import award_ask_result
from gorumi.product_models import ConversationFeedback
from gorumi.schemas import RecommendationResult

logger = logging.getLogger(__name__)
TERMINAL_STATUSES = {"succeeded", "needs_candidates", "needs_clarification", "no_candidates"}


class RecommendationWorker:
    """One process/worker by design; PostgreSQL persists requests across restarts."""

    def __init__(self, database, ranker, recommender, interval: float):
        self.database = database
        self.ranker = ranker
        self.recommender = recommender
        self.interval = interval
        self.stop_event = threading.Event()
        self._wake_event = threading.Event()
        self.thread = threading.Thread(target=self.run, name="gorumi-recommendations", daemon=True)
        self.load_failed = False
        self._unconfirmed_claim_id: str | None = None

    def wake(self) -> None:
        self._wake_event.set()

    def start(self):
        with self.database.session.begin() as session:
            session.execute(
                update(RecommendationJob)
                .where(RecommendationJob.status == "running")
                .values(status="queued", updated_at=utcnow())
            )
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self._wake_event.set()
        self.thread.join(timeout=5)

    def run(self):
        try:
            self.ranker.load()
        except Exception as exc:
            self.load_failed = True
            # Only the exception class is logged: model/download errors may contain URLs or secrets.
            logger.error("Model initialization failed (%s)", type(exc).__name__)
            return
        while not self.stop_event.is_set():
            self._wake_event.clear()
            try:
                claimed = self.claim()
                if claimed:
                    self.process(*claimed)
                    continue
            except Exception as exc:
                logger.error("Worker iteration failed (%s)", type(exc).__name__)
            if not self.stop_event.is_set():
                self._wake_event.wait(self.interval)

    def claim(self) -> tuple[str, dict, dict] | None:
        if self._unconfirmed_claim_id is not None:
            # A COMMIT may succeed before its acknowledgement is lost. This single,
            # sequential worker has not started inference for an unconfirmed claim.
            # Recover only that request, retaining the ID until recovery commits too.
            with self.database.session.begin() as session:
                session.execute(
                    update(RecommendationJob)
                    .where(
                        RecommendationJob.id == self._unconfirmed_claim_id,
                        RecommendationJob.status == "running",
                    )
                    .values(status="queued", updated_at=utcnow())
                )
            self._unconfirmed_claim_id = None
        with self.database.session.begin() as session:
            job = session.scalar(
                select(RecommendationJob)
                .where(RecommendationJob.status == "queued")
                .order_by(RecommendationJob.created_at)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if job is None:
                return None
            self._unconfirmed_claim_id = job.id
            conversation = session.get(Conversation, job.conversation_id)
            job.status = "running"
            job.updated_at = utcnow()
            state = dict(conversation.state)
            previous = session.scalars(
                select(RecommendationJob)
                .outerjoin(
                    ConversationFeedback,
                    ConversationFeedback.conversation_id == RecommendationJob.conversation_id,
                )
                .where(
                    RecommendationJob.owner_id == job.owner_id,
                    RecommendationJob.status == "succeeded",
                    or_(
                        ConversationFeedback.conversation_id.is_(None),
                        ConversationFeedback.learning_included.is_(True),
                    ),
                )
                .order_by(RecommendationJob.created_at.desc())
                .limit(20)
            ).all()
            state["recent_recommendations"] = []
            state["preferences"] = preference_context(session, job.owner_id)
            for old in reversed(previous):
                result = old.result or {}
                candidate = result.get("recommendation") or {}
                if candidate.get("id"):
                    state["recent_recommendations"].append(
                        {
                            "id": candidate["id"],
                            "experience_group": candidate.get("experience_group", candidate["id"]),
                            "family": candidate.get("family", "user"),
                            "template_id": result.get("metadata", {}).get("template_id"),
                        }
                    )
            claimed = job.id, dict(job.payload), state
        self._unconfirmed_claim_id = None
        return claimed

    def process(self, request_id: str, payload: dict, state: dict):
        result: dict[str, Any] | None = None
        started = time.perf_counter()
        try:
            result = self.recommender.recommend(
                message=payload.get("message") or "",
                state=state,
                action=payload.get("action", "message"),
                candidates=payload.get("candidates"),
                skip_clarification=payload.get("skip_clarification", False),
            )
            if result.get("status") not in TERMINAL_STATUSES:
                raise ValueError("Unsupported recommendation status")
            new_state = result["state"]
            if not isinstance(new_state, dict) or not isinstance(result.get("reply"), str):
                raise ValueError("Invalid recommendation response")
            RecommendationResult.model_validate(result)
            json.dumps(result, allow_nan=False)
        except Exception as exc:
            logger.warning("Recommendation failed (%s)", type(exc).__name__)
            result = None
        logger.info(
            "Recommendation job processed status=%s elapsed_ms=%.1f",
            result["status"] if result else "failed",
            (time.perf_counter() - started) * 1000,
        )
        # Retry only the durable write: never recompute a successful model result after a
        # transient disconnect. On shutdown, running jobs remain recoverable on restart.
        while not self.stop_event.is_set():
            try:
                self.store_result(request_id, result)
                return
            except DBAPIError as exc:
                logger.warning("Result persistence retry (%s)", type(exc).__name__)
                self.stop_event.wait(self.interval)

    def store_result(self, request_id: str, result: dict | None):
        with self.database.write_lock(), self.database.session.begin() as session:
            job = session.get(RecommendationJob, request_id)
            if job is None or job.status != "running":
                return
            lock_account(session, job.owner_id)
            job = session.scalar(
                select(RecommendationJob)
                .where(RecommendationJob.id == request_id)
                .execution_options(populate_existing=True)
            )
            if job is None or job.status != "running":
                return
            conversation = session.get(Conversation, job.conversation_id)
            if conversation is None or conversation.active_request_id != request_id:
                return
            job.updated_at = utcnow()
            conversation.active_request_id = None
            if result is None:
                job.status = "failed"
                job.error = {
                    "code": "recommendation_failed",
                    "message": "추천 처리에 실패했어요. 다시 시도해 주세요.",
                }
            else:
                job.status = result["status"]
                job.result = {k: v for k, v in result.items() if k != "state"}
                conversation.state = result["state"]
                job.error = None
                if result["status"] == "succeeded":
                    award_ask_result(session, job.owner_id, job.conversation_id)
