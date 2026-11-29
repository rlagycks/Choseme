from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from gorumi.config import Settings
from gorumi.database import Database
from gorumi.main import create_app

LIMIT = 64 * 1024


def exercise(chunks, headers=(), scope_type="http"):
    from gorumi.body_limit import BodyLimitMiddleware

    sent = []
    downstream_bodies = []
    receive_count = 0
    messages = iter(chunks)

    async def receive():
        nonlocal receive_count
        receive_count += 1
        return next(messages, {"type": "http.disconnect"})

    async def send(message):
        sent.append(message)

    async def downstream(scope, receive, send):
        if scope["type"] != "http":
            await send({"type": "lifespan.startup.complete"})
            return
        body = bytearray()
        while True:
            event = await receive()
            assert event["type"] == "http.request"
            body.extend(event.get("body", b""))
            if not event.get("more_body", False):
                break
        downstream_bodies.append(bytes(body))
        # Subsequent receives must retain the original disconnect semantics.
        assert await receive() == {"type": "http.disconnect"}
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    asyncio.run(
        BodyLimitMiddleware(downstream)(
            {"type": scope_type, "headers": list(headers)}, receive, send
        )
    )
    return sent, downstream_bodies, receive_count


def test_api_rejects_oversized_json_before_auth_or_json_parsing():
    class Ranker:
        ready = False

    database = Database("sqlite://")
    app = create_app(
        Settings(local_token="test-only-body-limit-local-token"), database, ranker=Ranker()
    )
    try:
        # No lifespan/database schema is needed: rejection happens before the route.
        client = TestClient(app)
        response = client.post(
            "/v1/conversations",
            content=b'{"message":"' + b"a" * LIMIT,
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 413
        assert len(response.content) < 300
    finally:
        database.engine.dispose()


def test_declared_oversize_is_rejected_without_receiving_body():
    sent, bodies, received = exercise([], [(b"content-length", str(LIMIT + 1).encode())])
    assert sent[0]["status"] == 413
    assert bodies == []
    assert received == 0


@pytest.mark.parametrize("headers", [[], [(b"content-length", b"1")]])
def test_streamed_oversize_cannot_bypass_limit_with_missing_or_false_length(headers):
    sent, bodies, received = exercise(
        [
            {"type": "http.request", "body": b"a" * LIMIT, "more_body": True},
            {"type": "http.request", "body": b"b", "more_body": True},
            {"type": "http.request", "body": b"unread", "more_body": False},
        ],
        headers,
    )
    assert sent[0]["status"] == 413
    assert bodies == []
    assert received == 2


@pytest.mark.parametrize("declared", [False, True])
def test_exact_limit_passes_and_preserves_chunked_body(declared):
    body = b"a" * (LIMIT // 2) + b"b" * (LIMIT // 2)
    headers = [(b"content-length", str(LIMIT).encode())] if declared else []
    sent, bodies, _ = exercise(
        [
            {"type": "http.request", "body": body[: LIMIT // 2], "more_body": True},
            {"type": "http.request", "body": b"", "more_body": True},
            {"type": "http.request", "body": body[LIMIT // 2 :], "more_body": False},
        ],
        headers,
    )
    assert sent[0]["status"] == 204
    assert bodies == [body]


def test_limit_counts_utf8_bytes_not_characters():
    body = ("한" * (LIMIT // 3 + 1)).encode()
    sent, bodies, _ = exercise([{"type": "http.request", "body": body}])
    assert sent[0]["status"] == 413
    assert bodies == []


@pytest.mark.parametrize("value", [b"", b"-1", b"no", b"1.5"])
def test_malformed_content_length_is_rejected_before_read(value):
    sent, bodies, received = exercise([], [(b"content-length", value)])
    assert sent[0]["status"] == 400
    assert bodies == []
    assert received == 0


def test_arbitrarily_large_numeric_length_is_rejected_without_integer_conversion():
    sent, _, received = exercise([], [(b"content-length", b"9" * 5000)])
    assert sent[0]["status"] == 413
    assert received == 0


def test_leading_zeroes_do_not_make_valid_length_invalid():
    sent, bodies, _ = exercise(
        [{"type": "http.request", "body": b"ok"}], [(b"content-length", b"0" * 25 + b"2")]
    )
    assert sent[0]["status"] == 204
    assert bodies == [b"ok"]


def test_duplicate_content_length_is_rejected():
    sent, _, received = exercise([], [(b"content-length", b"1"), (b"content-length", b"2")])
    assert sent[0]["status"] == 400
    assert received == 0


def test_empty_request_passes():
    sent, bodies, _ = exercise([{"type": "http.request"}], [(b"content-length", b"0")])
    assert sent[0]["status"] == 204
    assert bodies == [b""]


def test_disconnect_during_body_does_not_call_downstream_or_send_response():
    sent, bodies, _ = exercise(
        [
            {"type": "http.request", "body": b"partial", "more_body": True},
            {"type": "http.disconnect"},
        ]
    )
    assert sent == []
    assert bodies == []


def test_non_http_scope_passes_through_without_reading():
    sent, _, received = exercise([], scope_type="lifespan")
    assert sent == [{"type": "lifespan.startup.complete"}]
    assert received == 0
