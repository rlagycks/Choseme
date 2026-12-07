"""Verified Google/Kakao identities, isolated development access, and revocable sessions."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from threading import RLock
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError

from gorumi.accounts import Account, AuthChallenge, AuthIdentity, AuthSession
from gorumi.database import Conversation, RecommendationJob, utcnow


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def unauthorized(message="로그인이 만료되었거나 유효하지 않아요. 다시 로그인해 주세요."):
    return HTTPException(401, message, headers={"WWW-Authenticate": "Bearer"})


@dataclass(frozen=True)
class VerifiedIdentity:
    subject: str
    nonce: str | None = None


class ProviderVerifier:
    def __init__(self, settings):
        self.settings = settings

    def __call__(self, provider: str, token: str) -> VerifiedIdentity:
        if provider == "google":
            if not self.settings.google_client_id:
                raise HTTPException(503, "Google 로그인 설정이 아직 준비되지 않았어요.")
            from google.auth.exceptions import TransportError
            from google.auth.transport.requests import Request as GoogleRequest
            from google.oauth2.id_token import verify_oauth2_token

            try:
                claims = verify_oauth2_token(
                    token,
                    partial(GoogleRequest(), timeout=8),
                    self.settings.google_client_id,
                )
            except TransportError as error:
                raise HTTPException(
                    503, "인증 서버에 연결하지 못했어요. 다시 시도해 주세요."
                ) from error
            except (ValueError, KeyError) as error:
                raise unauthorized("Google 인증을 확인하지 못했어요.") from error
            sub = claims.get("sub")
            if not isinstance(sub, str) or not sub or len(sub) > 255:
                raise unauthorized()
            return VerifiedIdentity(sub, claims.get("nonce"))
        if not self.settings.kakao_app_id:
            raise HTTPException(503, "Kakao 로그인 설정이 아직 준비되지 않았어요.")
        try:
            with httpx.Client(timeout=8, follow_redirects=False) as client:
                header = {"Authorization": f"Bearer {token}"}
                info = client.get(
                    "https://kapi.kakao.com/v1/user/access_token_info", headers=header
                )
                profile = client.get("https://kapi.kakao.com/v2/user/me", headers=header)
            if info.status_code == 401 or profile.status_code == 401:
                raise unauthorized("Kakao 인증이 만료되었어요.")
            if info.status_code != 200 or profile.status_code != 200:
                raise HTTPException(503, "Kakao 인증을 확인하지 못했어요. 다시 시도해 주세요.")
            data, user = info.json(), profile.json()
            valid_app = str(data.get("app_id")) == self.settings.kakao_app_id
            valid_id = isinstance(data.get("id"), int) and data["id"] == user.get("id")
            if not valid_app or not valid_id or data.get("expires_in", 0) <= 0:
                raise unauthorized("이 앱의 Kakao 인증이 아니에요.")
            return VerifiedIdentity(str(data["id"]))
        except (httpx.HTTPError, ValueError, TypeError) as error:
            raise HTTPException(
                503, "인증 서버에 연결하지 못했어요. 다시 시도해 주세요."
            ) from error


class Proof(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["google", "kakao"]
    token: str = Field(min_length=1, max_length=8192, repr=False)
    challenge_id: str | None = Field(default=None, max_length=36)
    confirm: bool = False


class DeleteAccount(Proof):
    confirm: Literal[True]


class DevelopmentLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: str = Field(default="local", pattern=r"^[a-z0-9_-]{1,40}$")


class AuthService:
    def __init__(self, database, settings, verifier=None, clock=None):
        self.database, self.settings = database, settings
        self.verifier = verifier or ProviderVerifier(settings)
        self.clock = clock or utcnow
        self.lock = RLock()
        self.attempts = defaultdict(deque)
        bearer = HTTPBearer(auto_error=False)
        bearer_dependency = Depends(bearer)

        def owner(credentials: HTTPAuthorizationCredentials | None = bearer_dependency):
            if credentials is None:
                raise unauthorized()
            token = credentials.credentials
            if self.is_development_secret(token):
                return self.settings.local_user_id
            with self.database.session() as session:
                return self.session_for(session, token).user_id
        self.owner = owner
        self.bearer_dependency = bearer_dependency

    def is_development_secret(self, token):
        return (
            self.settings.enable_dev_auth
            and bool(self.settings.local_token)
            and hmac.compare_digest(token.encode(), self.settings.local_token.encode())
        )

    def session_for(self, session, token):
        record = session.scalar(select(AuthSession).where(AuthSession.token_hash == digest(token)))
        if (
            record is None
            or record.revoked_at is not None
            or aware(record.expires_at) <= self.clock()
            or session.get(Account, record.user_id) is None
        ):
            raise unauthorized()
        return record

    def locked_account(self, session, user_id):
        account = session.scalar(select(Account).where(Account.id == user_id).with_for_update())
        if account is None:
            raise unauthorized()
        return account

    def providers(self, session, user_id):
        rows = session.scalars(select(AuthIdentity.provider).where(AuthIdentity.user_id == user_id))
        return sorted(rows.all())

    def describe(self, session, record):
        return {
            "user_id": record.user_id,
            "providers": self.providers(session, record.user_id),
            "expires_at": aware(record.expires_at),
        }

    def issue(self, session, user_id, provider):
        token = secrets.token_urlsafe(48)
        now = self.clock()
        cutoff = now - timedelta(days=7)
        session.execute(
            delete(AuthSession).where(
                or_(AuthSession.expires_at <= now, AuthSession.revoked_at < cutoff)
            )
        )
        record = AuthSession(
            id=str(uuid4()),
            user_id=user_id,
            provider=provider,
            token_hash=digest(token),
            created_at=now,
            expires_at=now + timedelta(days=30),
        )
        session.add(record)
        session.flush()
        return {**self.describe(session, record), "access_token": token}

    def consume_proof(self, session, body, identity):
        if body.provider != "google":
            return
        challenge = session.scalar(
            select(AuthChallenge).where(AuthChallenge.id == body.challenge_id).with_for_update()
        )
        if (
            challenge is None
            or challenge.consumed_at is not None
            or aware(challenge.expires_at) <= self.clock()
            or not isinstance(identity.nonce, str)
            or not hmac.compare_digest(challenge.nonce_hash, digest(identity.nonce))
        ):
            raise unauthorized("인증 요청이 만료되었어요. 다시 로그인해 주세요.")
        challenge.consumed_at = self.clock()

    def rate_limit(self, request):
        key = request.client.host if request.client else "unknown"
        now = time.monotonic()
        with self.lock:
            if len(self.attempts) >= 4096 and key not in self.attempts:
                fresh = {k: v for k, v in self.attempts.items() if v and v[-1] > now - 60}
                self.attempts = defaultdict(deque, fresh)
                if len(self.attempts) >= 4096:
                    raise HTTPException(429, "잠시 후 다시 시도해 주세요.")
            attempts = self.attempts[key]
            while attempts and attempts[0] <= now - 60:
                attempts.popleft()
            if len(attempts) >= 60:
                raise HTTPException(
                    429,
                    "인증 요청이 많아요. 잠시 후 다시 시도해 주세요.",
                    headers={"Retry-After": "60"},
                )
            attempts.append(now)

    def router(self):
        router = APIRouter(prefix="/v1/auth", tags=["accounts"])
        bearer = self.bearer_dependency

        def require_token(credentials):
            if credentials is None:
                raise unauthorized()
            return credentials.credentials

        @router.get("/config")
        def config():
            return {
                "google_enabled": bool(self.settings.google_client_id),
                "kakao_enabled": bool(self.settings.kakao_app_id),
                "development_enabled": self.settings.enable_dev_auth,
            }

        @router.post("/challenges")
        def challenge(request: Request):
            self.rate_limit(request)
            nonce, challenge_id = secrets.token_urlsafe(32), str(uuid4())
            with self.database.session.begin() as session:
                cutoff = self.clock() - timedelta(minutes=10)
                session.execute(delete(AuthChallenge).where(AuthChallenge.expires_at < cutoff))
                session.add(
                    AuthChallenge(
                        id=challenge_id,
                        nonce_hash=digest(nonce),
                        expires_at=self.clock() + timedelta(minutes=5),
                    )
                )
            return {"challenge_id": challenge_id, "nonce": nonce}

        @router.post("/exchange")
        def exchange(body: Proof, request: Request):
            self.rate_limit(request)
            identity = self.verifier(body.provider, body.token)
            try:
                with self.lock, self.database.session.begin() as session:
                    self.consume_proof(session, body, identity)
                    existing = session.scalar(
                        select(AuthIdentity).where(
                            AuthIdentity.provider == body.provider,
                            AuthIdentity.subject == identity.subject,
                        )
                    )
                    if existing is None:
                        account = Account(id=str(uuid4()))
                        session.add(account)
                        session.flush()
                        existing = AuthIdentity(
                            id=str(uuid4()),
                            user_id=account.id,
                            provider=body.provider,
                            subject=identity.subject,
                        )
                        session.add(existing)
                        session.flush()
                    else:
                        self.locked_account(session, existing.user_id)
                    return self.issue(session, existing.user_id, body.provider)
            except IntegrityError as error:
                raise HTTPException(
                    409, "동시에 로그인 정보가 변경됐어요. 다시 로그인해 주세요."
                ) from error

        @router.post("/development")
        def development(
            body: DevelopmentLogin,
            request: Request,
            credentials: HTTPAuthorizationCredentials | None = bearer,
        ):
            self.rate_limit(request)
            if not self.settings.enable_dev_auth:
                raise HTTPException(404, "개발 로그인을 사용할 수 없어요.")
            if not self.is_development_secret(require_token(credentials)):
                raise unauthorized()
            with self.lock, self.database.session.begin() as session:
                identity = session.scalar(
                    select(AuthIdentity).where(
                        AuthIdentity.provider == "development",
                        AuthIdentity.subject == body.profile,
                    )
                )
                if identity is None:
                    user_id = (
                        self.settings.local_user_id
                        if body.profile == "local"
                        else str(uuid4())
                    )
                    if session.get(Account, user_id) is None:
                        session.add(Account(id=user_id))
                        session.flush()
                    identity = AuthIdentity(
                        id=str(uuid4()),
                        user_id=user_id,
                        provider="development",
                        subject=body.profile,
                    )
                    session.add(identity)
                    session.flush()
                return self.issue(session, identity.user_id, "development")

        @router.get("/session")
        def current(credentials: HTTPAuthorizationCredentials | None = bearer):
            raw_token = require_token(credentials)
            now = self.clock()
            with self.database.session() as session:
                record = self.session_for(session, raw_token)
                if aware(record.expires_at) - now >= timedelta(days=15):
                    return self.describe(session, record)
            with self.database.write_lock(), self.database.session.begin() as session:
                record = self.session_for(session, raw_token)
                if aware(record.expires_at) - now < timedelta(days=15):
                    record.expires_at = now + timedelta(days=30)
                    session.flush()
                return self.describe(session, record)

        @router.post("/logout", status_code=204)
        def logout(credentials: HTTPAuthorizationCredentials | None = bearer):
            with self.database.session.begin() as session:
                self.session_for(session, require_token(credentials)).revoked_at = self.clock()
            return Response(status_code=204)

        @router.post("/identities")
        def link(
            body: Proof,
            request: Request,
            credentials: HTTPAuthorizationCredentials | None = bearer,
        ):
            self.rate_limit(request)
            token = require_token(credentials)
            with self.database.session() as session:
                self.session_for(session, token)
            identity = self.verifier(body.provider, body.token)
            try:
                with self.lock, self.database.session.begin() as session:
                    record = self.session_for(session, token)
                    self.locked_account(session, record.user_id)
                    self.consume_proof(session, body, identity)
                    existing = session.scalar(
                        select(AuthIdentity).where(
                            AuthIdentity.provider == body.provider,
                            AuthIdentity.subject == identity.subject,
                        )
                    )
                    if existing is not None and existing.user_id != record.user_id:
                        raise HTTPException(
                            409,
                            "이미 다른 계정에 연결된 로그인 수단이에요. 계정을 합칠 수 없어요.",
                        )
                    own = session.scalar(
                        select(AuthIdentity).where(
                            AuthIdentity.user_id == record.user_id,
                            AuthIdentity.provider == body.provider,
                        )
                    )
                    if own is not None and own.subject != identity.subject:
                        raise HTTPException(409, "같은 공급자의 다른 계정이 이미 연결되어 있어요.")
                    if existing is None:
                        session.add(
                            AuthIdentity(
                                id=str(uuid4()),
                                user_id=record.user_id,
                                provider=body.provider,
                                subject=identity.subject,
                            )
                        )
                        session.flush()
                    return self.describe(session, record)
            except IntegrityError as error:
                raise HTTPException(409, "이미 연결된 로그인 수단이에요.") from error

        def confirm_identity(session, record, body, verified):
            self.consume_proof(session, body, verified)
            own = session.scalar(
                select(AuthIdentity).where(
                    AuthIdentity.user_id == record.user_id,
                    AuthIdentity.provider == body.provider,
                    AuthIdentity.subject == verified.subject,
                )
            )
            if own is None:
                raise unauthorized("현재 계정에 연결된 수단으로 다시 인증해 주세요.")

        @router.delete("/identities/{provider}")
        def unlink(
            provider: Literal["google", "kakao"],
            body: Proof,
            request: Request,
            credentials: HTTPAuthorizationCredentials | None = bearer,
        ):
            self.rate_limit(request)
            token = require_token(credentials)
            with self.database.session() as session:
                self.session_for(session, token)
            verified = self.verifier(body.provider, body.token)
            with self.lock, self.database.session.begin() as session:
                record = self.session_for(session, token)
                self.locked_account(session, record.user_id)
                providers = self.providers(session, record.user_id)
                if provider not in providers:
                    raise HTTPException(404, "연결된 수단을 찾을 수 없어요.")
                if len(providers) <= 1:
                    raise HTTPException(409, "로그인 수단을 한 가지 이상 남겨 주세요.")
                if body.provider == provider:
                    raise HTTPException(409, "남길 로그인 수단으로 다시 인증해 주세요.")
                confirm_identity(session, record, body, verified)
                session.execute(
                    delete(AuthIdentity).where(
                        AuthIdentity.user_id == record.user_id,
                        AuthIdentity.provider == provider,
                    )
                )
                session.execute(
                    update(AuthSession)
                    .where(
                        AuthSession.user_id == record.user_id,
                        AuthSession.provider == provider,
                    )
                    .values(revoked_at=self.clock())
                )
                return self.describe(session, record)

        @router.delete("/account", status_code=204)
        def remove_account(
            body: DeleteAccount,
            request: Request,
            credentials: HTTPAuthorizationCredentials | None = bearer,
        ):
            self.rate_limit(request)
            token = require_token(credentials)
            with self.database.session() as session:
                self.session_for(session, token)
            verified = self.verifier(body.provider, body.token)
            with self.lock, self.database.session.begin() as session:
                record = self.session_for(session, token)
                account = self.locked_account(session, record.user_id)
                confirm_identity(session, record, body, verified)
                from gorumi.product import purge_product_data

                purge_product_data(session, account.id)
                session.execute(
                    delete(RecommendationJob).where(RecommendationJob.owner_id == account.id)
                )
                session.execute(delete(Conversation).where(Conversation.owner_id == account.id))
                session.execute(delete(AuthSession).where(AuthSession.user_id == account.id))
                session.execute(delete(AuthIdentity).where(AuthIdentity.user_id == account.id))
                session.delete(account)
            return Response(status_code=204)
        return router
