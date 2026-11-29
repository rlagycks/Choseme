from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from gorumi.database import Base, Conversation, Database, RecommendationJob
from gorumi.worker import RecommendationWorker


class FixedRecommender:
    calls = 0

    def recommend(self, **kwargs):
        self.calls += 1
        return {
            "status": "succeeded",
            "reply": "추천",
            "recommendation": {"id": "x", "name": "선택"},
            "state": {"turn": 1},
            "metadata": {},
        }


@pytest.fixture
def pending_job(tmp_path):
    db = Database(f"sqlite:///{tmp_path / 'worker.db'}")
    Base.metadata.create_all(db.engine)
    cid, rid = str(uuid4()), str(uuid4())
    with db.session.begin() as session:
        session.add(Conversation(id=cid, owner_id="owner", state={}, active_request_id=rid))
        session.flush()
        session.add(
            RecommendationJob(
                id=rid,
                owner_id="owner",
                conversation_id=cid,
                fingerprint="f" * 64,
                payload={"message": "food"},
                status="queued",
            )
        )
    yield db, cid, rid
    db.engine.dispose()


def test_result_commit_retries_without_repeating_inference(pending_job):
    db, cid, rid = pending_job
    recommender = FixedRecommender()
    worker = RecommendationWorker(db, None, recommender, 0.01)
    claim = worker.claim()
    failures = []

    def fail_once(conn):
        if not failures:
            failures.append(True)
            raise OperationalError("COMMIT", {}, RuntimeError("temporary disconnect"))

    event.listen(db.engine, "commit", fail_once)
    try:
        worker.process(*claim)
    finally:
        event.remove(db.engine, "commit", fail_once)
    with db.session() as session:
        assert session.get(RecommendationJob, rid).status == "succeeded"
        assert session.get(Conversation, cid).active_request_id is None
    assert recommender.calls == 1


def test_claim_loads_previous_successful_recommendations(pending_job):
    db, cid, rid = pending_job
    with db.session.begin() as session:
        session.add(
            RecommendationJob(
                id=str(uuid4()),
                owner_id="owner",
                conversation_id=cid,
                fingerprint="a" * 64,
                payload={},
                status="succeeded",
                result={
                    "recommendation": {
                        "id": "old-choice",
                        "experience_group": "group",
                        "family": "noodles",
                    },
                    "metadata": {"template_id": "recommend-1"},
                },
            )
        )
    worker = RecommendationWorker(db, None, FixedRecommender(), 0.01)
    _, _, state = worker.claim()
    assert state["recent_recommendations"][0]["id"] == "old-choice"


def test_start_recovers_interrupted_job_without_losing_active_request(pending_job):
    from unittest.mock import Mock

    db, cid, rid = pending_job
    with db.session.begin() as session:
        session.get(RecommendationJob, rid).status = "running"
    worker = RecommendationWorker(db, None, FixedRecommender(), 0.01)
    worker.thread = Mock()
    worker.start()
    worker.thread.start.assert_called_once()
    with db.session() as session:
        assert session.get(RecommendationJob, rid).status == "queued"
        assert session.get(Conversation, cid).active_request_id == rid
    claim = worker.claim()
    worker.process(*claim)
    with db.session() as session:
        assert session.get(RecommendationJob, rid).status == "succeeded"
        assert session.get(Conversation, cid).active_request_id is None


@pytest.mark.parametrize("committed", [False, True])
def test_claim_commit_failure_recovers_without_server_restart(pending_job, committed):
    db, cid, rid = pending_job
    recommender = FixedRecommender()
    worker = RecommendationWorker(db, None, recommender, 0.01)
    target, signal = (db.session, "after_commit") if committed else (db.engine, "commit")

    def disconnect(_):
        raise OperationalError("COMMIT", {}, RuntimeError("connection lost"))

    event.listen(target, signal, disconnect)
    try:
        with pytest.raises(OperationalError):
            worker.claim()
    finally:
        event.remove(target, signal, disconnect)
    with db.session() as session:
        assert session.get(RecommendationJob, rid).status == ("running" if committed else "queued")
        assert session.get(Conversation, cid).active_request_id == rid
    assert recommender.calls == 0
    recovered = worker.claim()
    assert recovered is not None, "An uncertain claim must not strand a running request"
    assert recovered[0] == rid
    worker.process(*recovered)
    assert recommender.calls == 1
    with db.session() as session:
        assert session.get(RecommendationJob, rid).status == "succeeded"
        assert session.get(Conversation, cid).active_request_id is None


def test_claim_recovery_survives_another_lost_commit_ack(pending_job):
    db, cid, rid = pending_job
    recommender = FixedRecommender()
    worker = RecommendationWorker(db, None, recommender, 0.01)

    def disconnect(_):
        raise OperationalError("COMMIT acknowledgement", {}, RuntimeError("connection lost"))

    event.listen(db.session, "after_commit", disconnect)
    try:
        with pytest.raises(OperationalError):
            worker.claim()
        with pytest.raises(OperationalError):
            worker.claim()
    finally:
        event.remove(db.session, "after_commit", disconnect)
    recovered = worker.claim()
    assert recovered is not None
    assert recovered[0] == rid
    worker.process(*recovered)
    assert recommender.calls == 1
    with db.session() as session:
        assert session.get(RecommendationJob, rid).status == "succeeded"
        assert session.get(Conversation, cid).active_request_id is None


def test_result_commit_ack_loss_does_not_repeat_inference(pending_job):
    db, cid, rid = pending_job
    recommender = FixedRecommender()
    worker = RecommendationWorker(db, None, recommender, 0.01)
    claimed = worker.claim()
    failures = []

    def disconnect_once(_):
        if not failures:
            failures.append(True)
            raise OperationalError("COMMIT acknowledgement", {}, RuntimeError("connection lost"))

    event.listen(db.session, "after_commit", disconnect_once)
    try:
        worker.process(*claimed)
    finally:
        event.remove(db.session, "after_commit", disconnect_once)
    assert recommender.calls == 1
    with db.session() as session:
        assert session.get(RecommendationJob, rid).status == "succeeded"
        assert session.get(Conversation, cid).active_request_id is None
