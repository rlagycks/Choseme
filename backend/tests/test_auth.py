from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from gorumi.accounts import Account, AuthSession
from gorumi.auth import VerifiedIdentity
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
