from __future__ import annotations

import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from gorumi.config import Settings
from gorumi.database import Base, Database
from gorumi.main import create_app


class ReadyRanker:
    ready = True

    def load(self):
        pass

    def info(self):
        return {"backend": "test-double", "model_id": "test-only"}

    def rank(self, question, candidates, context):
        return [candidate["id"] for candidate in candidates]


class ScenarioRecommender:
    def recommend(
        self, *, message, state, action="message", candidates=None, skip_clarification=False
    ):
        if message == "explode":
            raise RuntimeError("private token must not leak")
        if message == "slow":
            time.sleep(0.25)
        count = state.get("count", 0) + 1
        return {
            "status": "succeeded",
            "reply": "우동은 어때요?",
            "recommendation": {"id": "food-udon", "name": "우동"},
            "state": {"count": count},
            "metadata": {"backend": "test-double"},
        }


@pytest.fixture
def app_env(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        local_token="test-local-token-with-enough-length",
        enable_dev_auth=True,
        worker_interval=0.01,
    )
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)
    app = create_app(
        settings=settings,
        database=database,
        ranker=ReadyRanker(),
        recommender=ScenarioRecommender(),
    )
    with TestClient(app) as client:
        yield client, database, {"Authorization": f"Bearer {settings.local_token}"}
    database.engine.dispose()


def wait_result(client, request_id, headers):
    for _ in range(150):
        response = client.get(f"/v1/requests/{request_id}", headers=headers)
        assert response.status_code == 200
        if response.json()["status"] not in {"queued", "running"}:
            return response.json()
        time.sleep(0.01)
    pytest.fail("local recommendation did not finish")


def test_auth_health_and_openapi(app_env):
    client, _, headers = app_env
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 200
    assert client.get("/v1/catalog").status_code == 401
    assert client.get("/v1/catalog", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/v1/catalog", headers=headers).status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert "/v1/conversations/{conversation_id}/requests" in paths


def test_request_result_replay_and_payload_conflict(app_env):
    client, _, headers = app_env
    payload = {"request_id": str(uuid4()), "message": "저녁 추천해 줘"}
    accepted = client.post("/v1/conversations", json=payload, headers=headers)
    assert accepted.status_code == 202
    result = wait_result(client, payload["request_id"], headers)
    assert result["status"] == "succeeded"
    assert result["result"]["recommendation"]["name"] == "우동"
    replay = client.post("/v1/conversations", json=payload, headers=headers)
    assert replay.json()["conversation_id"] == accepted.json()["conversation_id"]
    conflict = client.post(
        "/v1/conversations", json={**payload, "message": "여가 추천"}, headers=headers
    )
    assert conflict.status_code == 409
    conversation = client.get(
        f"/v1/conversations/{accepted.json()['conversation_id']}", headers=headers
    ).json()
    assert len(conversation["requests"]) == 1


def test_followup_keeps_state_and_retries_dont_advance(app_env):
    client, _, headers = app_env
    first_id = str(uuid4())
    first = client.post(
        "/v1/conversations", json={"request_id": first_id, "message": "음식"}, headers=headers
    ).json()
    wait_result(client, first_id, headers)
    next_id = str(uuid4())
    payload = {"request_id": next_id, "action": "another"}
    path = f"/v1/conversations/{first['conversation_id']}/requests"
    assert client.post(path, json=payload, headers=headers).status_code == 202
    wait_result(client, next_id, headers)
    assert client.post(path, json=payload, headers=headers).status_code == 202
    data = client.get(f"/v1/conversations/{first['conversation_id']}", headers=headers).json()
    assert len(data["requests"]) == 2
    assert data["state"]["count"] == 2


@pytest.mark.parametrize(
    "payload",
    [
        {"message": "hello"},
        {"request_id": "not-uuid", "message": "hello"},
        {"request_id": str(uuid4()), "message": "   "},
        {"request_id": str(uuid4()), "message": "x" * 2001},
        {
            "request_id": str(uuid4()),
            "message": "골라줘",
            "candidates": [str(x) for x in range(11)],
        },
        {"request_id": str(uuid4()), "message": "골라줘", "candidates": [" "]},
    ],
)
def test_input_boundaries(app_env, payload):
    client, _, headers = app_env
    assert client.post("/v1/conversations", json=payload, headers=headers).status_code == 422


def test_missing_resources_and_invalid_action(app_env):
    client, _, headers = app_env
    assert client.get(f"/v1/requests/{uuid4()}", headers=headers).status_code == 404
    assert client.get(f"/v1/conversations/{uuid4()}", headers=headers).status_code == 404
    assert (
        client.post(
            f"/v1/conversations/{uuid4()}/requests",
            json={"request_id": str(uuid4()), "action": "another"},
            headers=headers,
        ).status_code
        == 404
    )
    assert client.get("/v1/catalog?domain=other", headers=headers).status_code == 422


def test_inference_failure_is_visible_without_private_exception(app_env):
    client, _, headers = app_env
    rid = str(uuid4())
    client.post(
        "/v1/conversations", json={"request_id": rid, "message": "explode"}, headers=headers
    )
    result = wait_result(client, rid, headers)
    assert result["status"] == "failed"
    assert "private token" not in str(result)
    assert result["error"]["code"] == "recommendation_failed"


def test_conversation_rejects_overlapping_request(app_env):
    client, _, headers = app_env
    rid = str(uuid4())
    first = client.post(
        "/v1/conversations", json={"request_id": rid, "message": "slow"}, headers=headers
    ).json()
    response = client.post(
        f"/v1/conversations/{first['conversation_id']}/requests",
        json={"request_id": str(uuid4()), "action": "another"},
        headers=headers,
    )
    assert response.status_code == 409
    wait_result(client, rid, headers)


def test_non_ascii_bearer_is_unauthorized_not_server_error(app_env):
    client, _, _ = app_env
    assert (
        client.get("/v1/catalog", headers={"Authorization": b"Bearer invalid-\xff"}).status_code
        == 401
    )


def test_simultaneous_identical_followups_are_replayed(app_env):
    from concurrent.futures import ThreadPoolExecutor

    client, _, headers = app_env
    rid = str(uuid4())
    first = client.post(
        "/v1/conversations", json={"request_id": rid, "message": "음식"}, headers=headers
    ).json()
    wait_result(client, rid, headers)
    follow = {"request_id": str(uuid4()), "action": "message", "message": "slow"}
    path = f"/v1/conversations/{first['conversation_id']}/requests"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(lambda _: client.post(path, json=follow, headers=headers), range(2))
        )
    assert [r.status_code for r in responses] == [202, 202]
    wait_result(client, follow["request_id"], headers)
