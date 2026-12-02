import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from gorumi.config import Settings
from gorumi.database import Base, Conversation, Database, RecommendationJob
from gorumi.main import create_app
from gorumi.worker import RecommendationWorker


class ReadyRanker:
    ready = True

    def load(self) -> None:
        pass

    def info(self) -> dict:
        return {"backend": "test-ready", "model_id": "test-only"}

    def rank(self, question: str, candidates: list[dict], context: dict) -> list[str]:
        return [c["id"] for c in candidates]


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


def test_worker_wake_processes_queued_job_immediately(tmp_path):
    db = Database(f"sqlite:///{tmp_path / 'wake.db'}")
    Base.metadata.create_all(db.engine)
    recommender = FixedRecommender()
    worker = RecommendationWorker(db, ReadyRanker(), recommender, interval=5.0)
    worker.start()
    try:
        # Let worker enter its long interval wait before queuing a job.
        time.sleep(0.05)
        cid, rid = str(uuid4()), str(uuid4())
        with db.session.begin() as session:
            session.add(Conversation(id=cid, owner_id="owner", state={}, active_request_id=rid))
            session.flush()
            session.add(
                RecommendationJob(
                    id=rid,
                    owner_id="owner",
                    conversation_id=cid,
                    fingerprint="w" * 64,
                    payload={"message": "저녁 추천"},
                    status="queued",
                )
            )
        start = time.monotonic()
        worker.wake()
        deadline = start + 2.0
        status = None
        while time.monotonic() < deadline:
            with db.session() as session:
                job = session.get(RecommendationJob, rid)
                status = job.status if job else None
            if status == "succeeded":
                break
            time.sleep(0.01)
        elapsed = time.monotonic() - start
        assert status == "succeeded"
        assert elapsed < 0.5
        assert recommender.calls == 1
    finally:
        stop_start = time.monotonic()
        worker.stop()
        assert time.monotonic() - stop_start < 0.5
        db.engine.dispose()


def test_submit_transaction_wakes_worker_immediately(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'wake-api.db'}",
        local_token="wake-test-only-development-key",
        enable_dev_auth=True,
        worker_interval=5.0,
    )
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)
    app = create_app(settings=settings, database=database, ranker=ReadyRanker())
    try:
        with TestClient(app) as client:
            dev = client.post(
                "/v1/auth/development",
                headers={"Authorization": f"Bearer {settings.local_token}"},
                json={"profile": "wake-tester"},
            ).json()
            headers = {"Authorization": f"Bearer {dev['access_token']}"}
            time.sleep(0.05)
            start = time.monotonic()
            created = client.post(
                "/v1/conversations",
                headers=headers,
                json={"request_id": str(uuid4()), "message": "저녁 추천"},
            )
            assert created.status_code == 202
            request_id = created.json()["request_id"]
            status = created.json()["status"]
            deadline = start + 2.0
            while status not in {"succeeded", "failed"} and time.monotonic() < deadline:
                time.sleep(0.01)
                status = client.get(f"/v1/requests/{request_id}", headers=headers).json()["status"]
            elapsed = time.monotonic() - start
            assert status == "succeeded"
            assert elapsed < 0.5
    finally:
        database.engine.dispose()
