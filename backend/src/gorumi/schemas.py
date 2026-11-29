from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
CandidateName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
CandidateNames = Annotated[list[CandidateName], Field(min_length=1, max_length=10)]
RequestStatus = Literal[
    "queued",
    "running",
    "needs_candidates",
    "needs_clarification",
    "no_candidates",
    "succeeded",
    "failed",
]


class CreateConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    message: Message
    candidates: CandidateNames | None = None


class ContinueConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    action: Literal["message", "another"] = "message"
    message: Message | None = None
    candidates: CandidateNames | None = None
    skip_clarification: bool = False

    @model_validator(mode="after")
    def validate_action(self):
        if self.action == "another" and (
            self.message or self.candidates or self.skip_clarification
        ):
            raise ValueError("another must not include a message, candidates, or skip flag")
        if self.action == "message" and not (
            self.message or self.candidates or self.skip_clarification
        ):
            raise ValueError("message, candidates, or skip_clarification is required")
        return self


class RecommendationResult(BaseModel):
    status: RequestStatus
    reply: str
    recommendation: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class JobResponse(BaseModel):
    request_id: UUID
    conversation_id: UUID
    status: RequestStatus
    result: RecommendationResult | None = None
    error: dict[str, str] | None = None
    created_at: datetime
    updated_at: datetime


class ConversationResponse(BaseModel):
    conversation_id: UUID
    state: dict[str, Any]
    requests: list[JobResponse]
