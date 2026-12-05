from __future__ import annotations

import hashlib
import json
from contextlib import asynccontextmanager
from importlib.resources import files
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from gorumi.accounts import Account
from gorumi.auth import AuthService
from gorumi.body_limit import BodyLimitMiddleware
from gorumi.config import Settings
from gorumi.database import CatalogCandidate, Conversation, Database, RecommendationJob
from gorumi.pii import mask_pii
from gorumi.product import create_product_router
from gorumi.schemas import (
    ContinueConversation,
    ConversationResponse,
    CreateConversation,
    JobResponse,
)
from gorumi.worker import RecommendationWorker


def job_response(job: RecommendationJob) -> JobResponse:
    return JobResponse(
        request_id=job.id,
        conversation_id=job.conversation_id,
        status=job.status,
        result=job.result,
        error=job.error,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def create_app(
    settings=None,
    database=None,
    ranker=None,
    recommender=None,
    identity_verifier=None,
    clock=None,
) -> FastAPI:
    settings = settings or Settings()
    owns_database = database is None
    database = database or Database(settings.database_url)
    if ranker is None:
        from gorumi.laya_client import LayaRanker

        ranker = LayaRanker(
            model_id=settings.model_id,
            revision=settings.model_revision,
            device=settings.model_device,
        )

    @asynccontextmanager
    async def lifespan(app):
        nonlocal recommender
        source = json.loads(files("gorumi").joinpath("data/catalog.json").read_text())
        with database.session.begin() as session:
            if settings.enable_dev_auth and session.get(Account, settings.local_user_id) is None:
                session.add(Account(id=settings.local_user_id))
            for candidate in source["candidates"]:
                record = session.get(CatalogCandidate, candidate["id"])
                if record is None:
                    record = CatalogCandidate(id=candidate["id"])
                    session.add(record)
                record.domain = candidate["domain"]
                record.version = source["version"]
                record.data = candidate
            # Only the active content version is queried; past records need not be destroyed.
        with database.session() as session:
            catalog = list(
                session.scalars(
                    select(CatalogCandidate.data).where(
                        CatalogCandidate.version == source["version"]
                    )
                )
            )
        if recommender is None:
            from gorumi.recommendation import RecommendationEngine

            recommender = RecommendationEngine(catalog=catalog, ranker=ranker)
        app.state.catalog_version = source["version"]
        app.state.catalog = catalog
        worker = RecommendationWorker(database, ranker, recommender, settings.worker_interval)
        app.state.worker = worker
        worker.start()
        try:
            yield
        finally:
            worker.stop()
            if owns_database:
                database.engine.dispose()

    app = FastAPI(
        title="Gorumi Local Backend",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
        description="Kotlin 네이티브 앱용 로컬 API. 규칙 + 단일 Laya, PostgreSQL 작업 저장.",
    )
    app.add_middleware(BodyLimitMiddleware)
    app.state.database = database
    app.state.ranker = ranker
    auth = AuthService(database, settings, identity_verifier, clock)
    owner = auth.owner
    app.include_router(auth.router())
    app.include_router(create_product_router(database, owner, ranker, settings, clock=clock))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Pydantic's default error includes submitted input, which may be an OAuth token.
        return JSONResponse(status_code=422, content={"detail": [
            {key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()
        ]})

    def ensure_ready():
        if not ranker.ready:
            raise HTTPException(
                503, "Laya 모델이 아직 준비되지 않았습니다.", headers={"Retry-After": "5"}
            )

    def submit(payload: dict, owner_id: str, conversation_id: str | None):
        # Serialize acceptance on SQLite; PostgreSQL row locks handle per-conversation concurrency.
        with database.write_lock():
            return submit_transaction(payload, owner_id, conversation_id)

    def submit_transaction(payload: dict, owner_id: str, conversation_id: str | None):
        request_id = payload.pop("request_id")
        if isinstance(payload.get("message"), str):
            payload["message"] = mask_pii(payload["message"])
        if isinstance(payload.get("candidates"), list):
            payload["candidates"] = [
                mask_pii(item) if isinstance(item, str) else item
                for item in payload["candidates"]
            ]
        fingerprint = hashlib.sha256(
            json.dumps(
                {"conversation_id": conversation_id, "payload": payload},
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        try:
            with database.session.begin() as session:
                existing = session.get(RecommendationJob, request_id)
                if existing is not None:
                    if existing.owner_id != owner_id or existing.fingerprint != fingerprint:
                        raise HTTPException(409, "같은 요청 ID를 다른 내용으로 사용할 수 없습니다.")
                    return job_response(existing)
                ensure_ready()
                if conversation_id is None:
                    conversation = Conversation(id=str(uuid4()), owner_id=owner_id, state={})
                    session.add(conversation)
                    session.flush()
                else:
                    conversation = session.scalar(
                        select(Conversation)
                        .where(
                            Conversation.id == conversation_id,
                            Conversation.owner_id == owner_id,
                        )
                        .with_for_update()
                    )
                    if conversation is None:
                        raise HTTPException(404, "대화를 찾을 수 없습니다.")
                    if conversation.active_request_id:
                        if conversation.active_request_id == request_id:
                            existing = session.scalar(
                                select(RecommendationJob)
                                .where(RecommendationJob.id == request_id)
                                .execution_options(populate_existing=True)
                            )
                            if (
                                existing is not None
                                and existing.owner_id == owner_id
                                and existing.fingerprint == fingerprint
                            ):
                                return job_response(existing)
                        raise HTTPException(
                            409, "진행 중인 요청이 있습니다. 기존 요청 상태를 확인해 주세요."
                        )
                job = RecommendationJob(
                    id=request_id,
                    owner_id=owner_id,
                    conversation_id=conversation.id,
                    fingerprint=fingerprint,
                    payload=payload,
                    status="queued",
                )
                session.add(job)
                conversation.active_request_id = request_id
                session.flush()
                response = job_response(job)
            worker = getattr(app.state, "worker", None)
            if worker is not None:
                worker.wake()
            return response
        except IntegrityError:
            # Another identical request may have committed while this transaction waited.
            with database.session() as session:
                existing = session.get(RecommendationJob, request_id)
                if (
                    existing
                    and existing.owner_id == owner_id
                    and existing.fingerprint == fingerprint
                ):
                    return job_response(existing)
            raise HTTPException(
                409, "요청 충돌이 발생했습니다. 기존 요청 상태를 확인해 주세요."
            ) from None

    @app.get("/health/live", tags=["health"])
    def live():
        return {"status": "alive"}

    @app.get("/health/ready", tags=["health"])
    def ready():
        try:
            with database.session() as session:
                session.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse(status_code=503, content={"status": "database_unavailable"})
        if not ranker.ready:
            failed = getattr(getattr(app.state, "worker", None), "load_failed", False)
            return JSONResponse(
                status_code=503, content={"status": "model_failed" if failed else "model_loading"}
            )
        return {
            "status": "ready",
            "model": ranker.info(),
            "catalog_version": app.state.catalog_version,
        }

    @app.get("/v1/catalog", tags=["catalog"])
    def catalog(domain: Literal["food", "leisure"] | None = None, owner_id: str = Depends(owner)):
        entries = [x for x in app.state.catalog if domain is None or x["domain"] == domain]
        return {"version": app.state.catalog_version, "count": len(entries), "candidates": entries}

    @app.post(
        "/v1/conversations", status_code=202, response_model=JobResponse, tags=["recommendations"]
    )
    def create_conversation(body: CreateConversation, owner_id: str = Depends(owner)):
        payload = body.model_dump(mode="json")
        payload.update(action="message", skip_clarification=False)
        return submit(payload, owner_id, None)

    @app.post(
        "/v1/conversations/{conversation_id}/requests",
        status_code=202,
        response_model=JobResponse,
        tags=["recommendations"],
    )
    def continue_conversation(
        conversation_id: UUID, body: ContinueConversation, owner_id: str = Depends(owner)
    ):
        return submit(body.model_dump(mode="json"), owner_id, str(conversation_id))

    @app.get("/v1/requests/{request_id}", response_model=JobResponse, tags=["recommendations"])
    def get_request(request_id: UUID, owner_id: str = Depends(owner)):
        with database.session() as session:
            job = session.scalar(
                select(RecommendationJob).where(
                    RecommendationJob.id == str(request_id),
                    RecommendationJob.owner_id == owner_id,
                )
            )
            if job is None:
                raise HTTPException(404, "요청을 찾을 수 없습니다.")
            return job_response(job)

    @app.get(
        "/v1/conversations/{conversation_id}",
        response_model=ConversationResponse,
        tags=["recommendations"],
    )
    def get_conversation(conversation_id: UUID, owner_id: str = Depends(owner)):
        with database.session() as session:
            conversation = session.scalar(
                select(Conversation).where(
                    Conversation.id == str(conversation_id),
                    Conversation.owner_id == owner_id,
                )
            )
            if conversation is None:
                raise HTTPException(404, "대화를 찾을 수 없습니다.")
            jobs = session.scalars(
                select(RecommendationJob)
                .where(
                    RecommendationJob.conversation_id == conversation.id,
                )
                .order_by(RecommendationJob.created_at)
            ).all()
            return ConversationResponse(
                conversation_id=conversation.id,
                state=conversation.state,
                requests=[job_response(j) for j in jobs],
            )

    return app
