from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from google.auth.exceptions import TransportError
from pydantic import ValidationError
from sqlalchemy import select

from gorumi.accounts import Account, AuthSession
from gorumi.auth import ProviderVerifier, VerifiedIdentity
from gorumi.config import Settings
from gorumi.database import Base, Database
from gorumi.main import create_app


class Ranker:
    ready = True
    def load(self): pass
    def info(self): return {"backend": "test-double"}
    def rank(self, question, candidates, context): return [c["id"] for c in candidates]


@pytest.fixture
def env(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'auth.db'}",
        local_token="auth-test-only-development-key",
        enable_dev_auth=True,
        google_client_id="test-web-client",
        kakao_app_id="12345",
        worker_interval=0.01,
    )
    db = Database(settings.database_url)
    Base.metadata.create_all(db.engine)
    tokens = {}
    now = [datetime(2026, 11, 28, 3, tzinfo=UTC)]

    def verify(provider, token):
        value = tokens.get(token)
        if value is None or value[0] != provider:
            raise HTTPException(401, "invalid proof")
        return value[1]
    app = create_app(settings, db, ranker=Ranker(), identity_verifier=verify, clock=lambda: now[0])
    with TestClient(app) as client:
        def proof(provider, subject):
            payload = {"provider": provider, "token": str(uuid4())}
            nonce = None
            if provider == "google":
                challenge = client.post("/v1/auth/challenges").json()
                payload["challenge_id"] = challenge["challenge_id"]
                nonce = challenge["nonce"]
            tokens[payload["token"]] = (provider, VerifiedIdentity(subject, nonce))
            return payload
        yield client, db, settings, proof, now, tokens
    db.engine.dispose()


def headers(result): return {"Authorization": "Bearer " + result["access_token"]}


def login(env, provider="google", subject="alice"):
    client, _, _, proof, _, _ = env
    response = client.post("/v1/auth/exchange", json=proof(provider, subject))
    assert response.status_code == 200, response.text
    return response.json()


def test_same_identity_relogin_and_hash_only_storage(env):
    client, db, _, _, _, _ = env
    one, two = login(env), login(env)
    assert one["user_id"] == two["user_id"]
    assert one["access_token"] != two["access_token"]
    with db.session() as session:
        assert len(session.scalars(select(Account)).all()) == 2
        assert all(
            s.token_hash != one["access_token"] for s in session.scalars(select(AuthSession))
        )
    assert client.get("/v1/auth/session", headers=headers(two)).json()["providers"] == ["google"]


def test_logout_revokes_only_current_session_and_expiry(env):
    client, _, _, _, now, _ = env
    one, two = login(env), login(env)
    assert client.post("/v1/auth/logout", headers=headers(one)).status_code == 204
    assert client.get("/v1/auth/session", headers=headers(one)).status_code == 401
    assert client.get("/v1/auth/session", headers=headers(two)).status_code == 200
    now[0] += timedelta(days=31)
    assert client.get("/v1/auth/session", headers=headers(two)).status_code == 401


def test_google_nonce_one_use_mismatch_and_expiry(env):
    client, _, _, proof, now, tokens = env
    body = proof("google", "alice")
    assert client.post("/v1/auth/exchange", json=body).status_code == 200
    assert client.post("/v1/auth/exchange", json=body).status_code == 401
    body = proof("google", "alice")
    tokens[body["token"]] = ("google", VerifiedIdentity("alice", "wrong-nonce"))
    assert client.post("/v1/auth/exchange", json=body).status_code == 401
    body = proof("google", "alice")
    now[0] += timedelta(minutes=6)
    assert client.post("/v1/auth/exchange", json=body).status_code == 401


def test_link_both_providers_and_conflict_keeps_accounts(env):
    client, _, _, proof, _, _ = env
    alice = login(env)
    linked = client.post(
        "/v1/auth/identities", headers=headers(alice), json=proof("kakao", "alice-kakao")
    )
    assert linked.status_code == 200
    assert linked.json()["providers"] == ["google", "kakao"]
    assert login(env, "kakao", "alice-kakao")["user_id"] == alice["user_id"]
    bob = login(env, "kakao", "bob-kakao")
    conflict = client.post(
        "/v1/auth/identities", headers=headers(alice), json=proof("kakao", "bob-kakao")
    )
    assert conflict.status_code == 409
    assert login(env, "kakao", "bob-kakao")["user_id"] == bob["user_id"]


def test_unlink_requires_remaining_identity_proof_and_revokes_removed_provider(env):
    client, _, _, proof, _, _ = env
    google = login(env)
    client.post("/v1/auth/identities", headers=headers(google), json=proof("kakao", "same-user"))
    kakao = login(env, "kakao", "same-user")
    wrong = client.request(
        "DELETE",
        "/v1/auth/identities/kakao",
        headers=headers(google),
        json=proof("google", "unrelated"),
    )
    assert wrong.status_code == 401
    good = client.request(
        "DELETE",
        "/v1/auth/identities/kakao",
        headers=headers(google),
        json=proof("google", "alice"),
    )
    assert good.status_code == 200
    assert good.json()["providers"] == ["google"]
    assert client.get("/v1/auth/session", headers=headers(kakao)).status_code == 401
    last = client.request(
        "DELETE",
        "/v1/auth/identities/google",
        headers=headers(google),
        json=proof("google", "alice"),
    )
    assert last.status_code == 409


def test_development_login_requires_secret_and_is_distinct(env):
    client, _, settings, _, _, _ = env
    assert client.post("/v1/auth/development", json={"profile": "local"}).status_code == 401
    dev_headers = {"Authorization": "Bearer " + settings.local_token}
    one = client.post(
        "/v1/auth/development", headers=dev_headers, json={"profile": "local"}
    ).json()
    two = client.post(
        "/v1/auth/development", headers=dev_headers, json={"profile": "separate"}
    ).json()
    assert one["user_id"] == settings.local_user_id
    assert one["user_id"] != two["user_id"]
    assert one["providers"] == ["development"]
    assert client.get("/v1/auth/session", headers=headers(one)).status_code == 200


def test_account_delete_requires_proof_and_new_signup_has_new_id(env):
    client, db, _, proof, _, _ = env
    one = login(env)
    wrong = {**proof("google", "unrelated"), "confirm": True}
    wrong_resp = client.request("DELETE", "/v1/auth/account", headers=headers(one), json=wrong)
    assert wrong_resp.status_code == 401
    body = {**proof("google", "alice"), "confirm": True}
    del_resp = client.request("DELETE", "/v1/auth/account", headers=headers(one), json=body)
    assert del_resp.status_code == 204
    assert client.get("/v1/auth/session", headers=headers(one)).status_code == 401
    assert login(env)["user_id"] != one["user_id"]
    with db.session() as session:
        assert session.get(Account, one["user_id"]) is None


def test_invalid_tokens_and_empty_proof_are_rejected(env):
    client = env[0]
    bad_session = client.get("/v1/auth/session", headers={"Authorization": "Bearer wrong"})
    assert bad_session.status_code == 401
    empty_token = client.post("/v1/auth/exchange", json={"provider": "google", "token": ""})
    assert empty_token.status_code == 422
    bad_provider = client.post("/v1/auth/exchange", json={"provider": "other", "token": "bad"})
    assert bad_provider.status_code == 422


def test_provider_verifier_google_paths():
    unconfigured = ProviderVerifier(Settings(enable_dev_auth=False, google_client_id=""))
    with pytest.raises(HTTPException) as exc_info:
        unconfigured("google", "id-token")
    assert exc_info.value.status_code == 503

    verifier = ProviderVerifier(Settings(enable_dev_auth=False, google_client_id="web-client-1"))
    with patch("google.oauth2.id_token.verify_oauth2_token") as verify_mock:
        verify_mock.return_value = {"sub": "google-sub-1", "nonce": "nonce-1"}
        assert verifier("google", "good-token") == VerifiedIdentity("google-sub-1", "nonce-1")

        for bad_claims in ({"nonce": "n"}, {"sub": ""}, {"sub": "x" * 256}):
            verify_mock.return_value = bad_claims
            with pytest.raises(HTTPException) as err:
                verifier("google", "bad-sub")
            assert err.value.status_code == 401

        verify_mock.side_effect = ValueError("invalid signature")
        with pytest.raises(HTTPException) as err:
            verifier("google", "bad-token")
        assert err.value.status_code == 401

        verify_mock.side_effect = TransportError("network timeout")
        with pytest.raises(HTTPException) as err:
            verifier("google", "timeout-token")
        assert err.value.status_code == 503


def _mock_httpx_client(responses: list[MagicMock] | Exception):
    client = MagicMock()
    if isinstance(responses, Exception):
        client.get.side_effect = responses
    else:
        client.get.side_effect = responses
    cm = MagicMock()
    cm.__enter__.return_value = client
    cm.__exit__.return_value = False
    return cm


def _json_response(status_code: int, body: dict | None = None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = body or {}
    return resp


def test_provider_verifier_kakao_paths():
    unconfigured = ProviderVerifier(Settings(enable_dev_auth=False, kakao_app_id=""))
    with pytest.raises(HTTPException) as exc_info:
        unconfigured("kakao", "access-token")
    assert exc_info.value.status_code == 503

    verifier = ProviderVerifier(Settings(enable_dev_auth=False, kakao_app_id="12345"))

    # Valid Kakao token matching app_id and user id.
    with patch(
        "gorumi.auth.httpx.Client",
        return_value=_mock_httpx_client(
            [
                _json_response(200, {"app_id": 12345, "id": 999, "expires_in": 3600}),
                _json_response(200, {"id": 999}),
            ]
        ),
    ):
        assert verifier("kakao", "good-kakao") == VerifiedIdentity("999", None)

    # Expired / invalid Kakao token (401).
    with patch(
        "gorumi.auth.httpx.Client",
        return_value=_mock_httpx_client(
            [_json_response(401), _json_response(200, {"id": 999})]
        ),
    ):
        with pytest.raises(HTTPException) as err:
            verifier("kakao", "expired-kakao")
        assert err.value.status_code == 401

    # Upstream 500 -> 503.
    with patch(
        "gorumi.auth.httpx.Client",
        return_value=_mock_httpx_client(
            [_json_response(500), _json_response(200, {"id": 999})]
        ),
    ):
        with pytest.raises(HTTPException) as err:
            verifier("kakao", "upstream-500")
        assert err.value.status_code == 503

    # app_id mismatch / id mismatch / non-positive expires_in -> 401.
    for info_body, me_body in (
        ({"app_id": 99999, "id": 999, "expires_in": 3600}, {"id": 999}),
        ({"app_id": 12345, "id": 999, "expires_in": 3600}, {"id": 888}),
        ({"app_id": 12345, "id": 999, "expires_in": 0}, {"id": 999}),
    ):
        with patch(
            "gorumi.auth.httpx.Client",
            return_value=_mock_httpx_client(
                [_json_response(200, info_body), _json_response(200, me_body)]
            ),
        ):
            with pytest.raises(HTTPException) as err:
                verifier("kakao", "mismatch")
            assert err.value.status_code == 401

    # Network error -> 503.
    with patch(
        "gorumi.auth.httpx.Client",
        return_value=_mock_httpx_client(httpx.ConnectError("connection refused")),
    ):
        with pytest.raises(HTTPException) as err:
            verifier("kakao", "network-err")
        assert err.value.status_code == 503


def test_settings_dev_token_and_docs_defaults(tmp_path):
    prod = Settings(enable_dev_auth=False)
    assert prod.local_token == ""
    assert prod.docs_enabled is False

    with pytest.raises(ValidationError):
        Settings(enable_dev_auth=True, local_token="")
    with pytest.raises(ValidationError):
        Settings(enable_dev_auth=True, local_token="too-short")

    prod_db = Database(f"sqlite:///{tmp_path / 'prod.db'}")
    Base.metadata.create_all(prod_db.engine)
    prod_app = create_app(prod, prod_db, ranker=Ranker())
    with TestClient(prod_app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404
    prod_db.engine.dispose()

    docs_enabled = Settings(enable_dev_auth=False, enable_docs=True)
    docs_db = Database(f"sqlite:///{tmp_path / 'docs.db'}")
    Base.metadata.create_all(docs_db.engine)
    docs_app = create_app(docs_enabled, docs_db, ranker=Ranker())
    with TestClient(docs_app) as client:
        assert client.get("/docs").status_code == 200
        assert client.get("/openapi.json").status_code == 200
    docs_db.engine.dispose()


def test_sliding_session_renewal_and_stale_session_pruning(env):
    client, db, _, _, now, _ = env
    t0 = now[0]
    alice = login(env, "google", "alice")
    initial_exp = datetime.fromisoformat(alice["expires_at"])
    assert initial_exp == t0 + timedelta(days=30)

    # At day 5 (25 days remaining >= 15 days), /v1/auth/session does NOT extend.
    now[0] = t0 + timedelta(days=5)
    check_day5 = client.get("/v1/auth/session", headers=headers(alice))
    assert check_day5.status_code == 200
    assert datetime.fromisoformat(check_day5.json()["expires_at"]) == t0 + timedelta(days=30)

    # At day 20 (10 days remaining < 15 days), /v1/auth/session extends to now + 30d.
    now[0] = t0 + timedelta(days=20)
    check_day20 = client.get("/v1/auth/session", headers=headers(alice))
    assert check_day20.status_code == 200
    assert datetime.fromisoformat(check_day20.json()["expires_at"]) == now[0] + timedelta(days=30)

    # Session remains valid past original day 30 expiry (checked at day 40).
    now[0] = t0 + timedelta(days=40)
    assert client.get("/v1/auth/session", headers=headers(alice)).status_code == 200

    # Create expired and revoked sessions, then confirm issue() prunes expired + >7d revoked only.
    now[0] = t0
    old_revoked = login(env, "google", "old-revoked")
    assert client.post("/v1/auth/logout", headers=headers(old_revoked)).status_code == 204
    expired_bob = login(env, "google", "expired-bob")  # expires t0 + 30d

    now[0] = t0 + timedelta(days=35)
    recent_revoked = login(env, "google", "recent-revoked")
    assert client.post("/v1/auth/logout", headers=headers(recent_revoked)).status_code == 204

    now[0] = t0 + timedelta(days=36)
    dave = login(env, "google", "dave")
    assert client.get("/v1/auth/session", headers=headers(dave)).status_code == 200

    with db.session() as session:
        remaining_users = set(session.scalars(select(AuthSession.user_id)).all())
    assert old_revoked["user_id"] not in remaining_users
    assert expired_bob["user_id"] not in remaining_users
    assert recent_revoked["user_id"] in remaining_users
    assert dave["user_id"] in remaining_users
    # Recently revoked session is still rejected even while retained for 7-day audit window.
    assert client.get("/v1/auth/session", headers=headers(recent_revoked)).status_code == 401


def test_android_auth_proof_default_confirm_false_compatibility(env):
    client, _, _, proof, _, _ = env
    kakao_payload = {**proof("kakao", "android-kakao"), "confirm": False}
    exchanged = client.post("/v1/auth/exchange", json=kakao_payload)
    assert exchanged.status_code == 200, exchanged.text
    session = exchanged.json()

    google_link_payload = {**proof("google", "android-google"), "confirm": False}
    linked = client.post("/v1/auth/identities", headers=headers(session), json=google_link_payload)
    assert linked.status_code == 200, linked.text
    assert linked.json()["providers"] == ["google", "kakao"]

    unlink_payload = {**proof("google", "android-google"), "confirm": False}
    unlinked = client.request(
        "DELETE", "/v1/auth/identities/kakao", headers=headers(session), json=unlink_payload
    )
    assert unlinked.status_code == 200, unlinked.text
    assert unlinked.json()["providers"] == ["google"]

    # Account deletion must still reject confirm=false or omitted confirm.
    delete_false = client.request(
        "DELETE",
        "/v1/auth/account",
        headers=headers(session),
        json={**proof("google", "android-google"), "confirm": False},
    )
    assert delete_false.status_code == 422
    delete_omitted = client.request(
        "DELETE",
        "/v1/auth/account",
        headers=headers(session),
        json=proof("google", "android-google"),
    )
    assert delete_omitted.status_code == 422
