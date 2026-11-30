"""Explicit, pinned classic Laya loading; no alternative-model fallback."""

from __future__ import annotations

import json
import math
import re
from importlib import import_module
from threading import Lock
from typing import Any


class ModelUnavailable(RuntimeError):
    """The configured model could not load or produce a valid decision."""


class LayaRanker:
    def __init__(self, model_id: str, revision: str, device: str = "cpu") -> None:
        if not re.fullmatch(r"[a-fA-F0-9]{40}", revision):
            raise ValueError("Laya revision must be an immutable 40-character commit SHA")
        self.model_id = model_id
        self.revision = revision
        self.device = device
        self._agent: Any = None
        self._error: str | None = None
        self._version: str | None = None
        self._lock = Lock()

    @property
    def ready(self) -> bool:
        return self._agent is not None

    def info(self) -> dict[str, Any]:
        return {
            "backend": "laya",
            "model_id": self.model_id,
            "revision": self.revision,
            "device": self.device,
            "ready": self.ready,
            "version": self._version,
            "error": self._error,
        }

    def load(self) -> None:
        with self._lock:
            if self.ready:
                return
            try:
                hub = import_module("huggingface_hub")
                snapshot = hub.snapshot_download(repo_id=self.model_id, revision=self.revision)
                laya = import_module("laya")
                # laya==0.4.22 is the classic engine and has no vegaml constructor argument.
                self._agent = laya.Agent(snapshot, device=self.device)
                self._version = getattr(laya, "__version__", "unknown")
                self._error = None
            except Exception as exc:
                self._agent = None
                self._error = type(exc).__name__
                raise ModelUnavailable("Laya checkpoint loading failed") from exc

    def rank(self, question: str, candidates: list[dict], context: dict) -> list[str]:
        if not self.ready:
            raise ModelUnavailable("Laya is not ready")
        if not 1 <= len(candidates) <= 16:
            raise ValueError("Compare between 1 and 16 candidates per Laya request")
        labels = {chr(65 + i): item for i, item in enumerate(candidates)}
        criteria = {label: item["name"] for label, item in labels.items()}
        state = {
            "question": question,
            "current_conditions": context.get("constraints", {}),
            "instruction": "Choose one suitable option from the prefiltered candidates.",
        }
        if context.get("temperament"):
            state["pet_temperament"] = context["temperament"]
        if context.get("has_preferences"):
            tags_items = list(context.get("preferred_tags", {}).items())[:8]
            names_items = list(context.get("preferred_names", {}).items())[:8]
            state["explicit_preference_tags"] = dict(tags_items)
            state["explicit_preference_choices"] = {
                name[:80]: score for name, score in names_items
            }
        questions = {
            "pick": {
                "type": "choice",
                "instructions": "현재 상황과 조건에 맞는 선택 하나를 골라주세요.",
                "criteria": criteria,
            }
        }
        try:
            with self._lock:
                prediction = self._agent.predict(
                    {"body": json.dumps(state, ensure_ascii=False)},
                    questions,
                    lang="ko",
                    max_len=1024,
                    head_max_len=512,
                )
            if prediction.get("usage", {}).get("truncated"):
                raise ModelUnavailable("Laya input was truncated; shorten the request")
            answer = prediction["answers"]["pick"]
            probs = answer.get("probabilities")
            if answer.get("choice") not in labels or not isinstance(probs, dict):
                raise ModelUnavailable("Laya returned an invalid choice")
            if set(probs) != set(labels):
                raise ModelUnavailable("Laya did not score every candidate")
            if any(
                not isinstance(p, (int, float)) or not math.isfinite(p) or p < 0 or p > 1
                for p in probs.values()
            ):
                raise ModelUnavailable("Laya returned invalid probabilities")
            return [labels[key]["id"] for key in sorted(probs, key=probs.get, reverse=True)]
        except ModelUnavailable:
            raise
        except Exception as exc:
            raise ModelUnavailable("Laya inference failed") from exc
