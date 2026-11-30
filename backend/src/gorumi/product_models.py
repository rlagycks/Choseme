"""Account-owned product state; growth receipts survive individual record erasure."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from gorumi.database import Base, utcnow


class Pet(Base):
    __tablename__ = "pets"
    owner_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    temperament: Mapped[str] = mapped_column(String(16))
    creation_fingerprint: Mapped[str] = mapped_column(String(64), default="")
    initial_answers: Mapped[dict] = mapped_column(JSON, default=dict)
    age_confirmed: Mapped[bool] = mapped_column(Boolean, default=True)
    shared_training_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GrowthEvent(Base):
    __tablename__ = "growth_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    source: Mapped[str] = mapped_column(String(16))
    source_id: Mapped[str] = mapped_column(String(80))
    component: Mapped[str] = mapped_column(String(24))
    awarded: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    decided: Mapped[bool] = mapped_column(Boolean, default=False)
    awarded_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        UniqueConstraint("owner_id", "source", "source_id", "component", name="uq_growth_source"),
        Index("ix_growth_owner_day", "owner_id", "awarded_date"),
    )


class DailyQuestion(Base):
    __tablename__ = "daily_questions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    provided_date: Mapped[str] = mapped_column(String(10))
    slot: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict] = mapped_column(JSON)
    pet_answer: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    rating: Mapped[str | None] = mapped_column(String(16), nullable=True)
    answer: Mapped[str | None] = mapped_column(String(500), nullable=True)
    rating_ever: Mapped[bool] = mapped_column(Boolean, default=False)
    answer_ever: Mapped[bool] = mapped_column(Boolean, default=False)
    learning_included: Mapped[bool] = mapped_column(Boolean, default=True)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        UniqueConstraint("owner_id", "provided_date", "slot", name="uq_daily_owner_day_slot"),
    )


class ConversationFeedback(Base):
    __tablename__ = "conversation_feedback"
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True
    )
    owner_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    ratings: Mapped[dict] = mapped_column(JSON, default=dict)
    actual_choice: Mapped[str | None] = mapped_column(String(500), nullable=True)
    learning_included: Mapped[bool] = mapped_column(Boolean, default=True)


class PreferenceCorrection(Base):
    __tablename__ = "preference_corrections"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    taste_key: Mapped[str] = mapped_column(String(512))
    label: Mapped[str] = mapped_column(String(540))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        UniqueConstraint("owner_id", "taste_key", name="uq_correction_owner_key"),
    )
