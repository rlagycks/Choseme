"""Exercise the real local HTTP API and save a token-free verification report."""

from __future__ import annotations

import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def local_settings() -> dict[str, str]:
    values = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key] = value
    return {**values, **os.environ}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/local-validation.json")
    args = parser.parse_args()
    token = local_settings().get("GORUMI_LOCAL_TOKEN")
    if not token:
        parser.error("Run python3 scripts/init_local.py first or set GORUMI_LOCAL_TOKEN")

    def call(path, payload=None):
        request = Request(
            args.base_url + path,
            data=json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=15) as response:
                return response.status, json.load(response)
        except HTTPError as exc:
            return exc.code, json.load(exc)

    deadline = time.monotonic() + args.timeout
    while True:
        try:
            code, readiness = call("/health/ready")
            if code == 200:
                break
            if readiness.get("status") == "model_failed":
                raise RuntimeError("Laya initialization failed; inspect docker compose logs api")
        except OSError:
            pass
        if time.monotonic() >= deadline:
            raise TimeoutError("API/model did not become ready")
        time.sleep(2)
    assert readiness["model"]["backend"] == "laya", readiness
    assert readiness["model"]["ready"] is True, readiness

    cases = []

    def submit(label, payload, conversation_id=None):
        path = (
            "/v1/conversations"
            if conversation_id is None
            else f"/v1/conversations/{conversation_id}/requests"
        )
        code, accepted = call(path, payload)
        assert code == 202, (label, code, accepted)
        started = time.monotonic()
        while True:
            code, job = call(f"/v1/requests/{payload['request_id']}")
            assert code == 200, (label, code)
            if job["status"] not in {"queued", "running"}:
                break
            if time.monotonic() - started > 120:
                raise TimeoutError(f"{label}: job did not finish")
            time.sleep(0.2)
        assert job["status"] != "failed", (label, job)
        cases.append(
            {
                "case": label,
                "request_id": job["request_id"],
                "conversation_id": job["conversation_id"],
                "status": job["status"],
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "result": job["result"],
            }
        )
        print(f"{label}: {job['status']} ({cases[-1]['elapsed_seconds']}s)", flush=True)
        return job

    code, catalog = call("/v1/catalog")
    assert code == 200 and catalog["count"] >= 350, catalog
    food_payload = {"request_id": str(uuid4()), "message": "매운 거 빼고 간단한 저녁 추천해 줘"}
    food = submit("food", food_payload)
    assert food["status"] == "succeeded"
    assert food["result"]["recommendation"]["attributes"]["spicy"] is False
    another = submit(
        "another", {"request_id": str(uuid4()), "action": "another"}, food["conversation_id"]
    )
    assert (
        another["result"]["recommendation"]["experience_group"]
        != food["result"]["recommendation"]["experience_group"]
    )
    cheaper = submit(
        "keep_exclusion",
        {"request_id": str(uuid4()), "action": "message", "message": "더 저렴하게"},
        food["conversation_id"],
    )
    assert cheaper["status"] == "succeeded"
    assert cheaper["result"]["recommendation"]["attributes"]["spicy"] is False
    assert cheaper["result"]["recommendation"]["attributes"]["cost_level"] in {"free", "low"}
    leisure = submit(
        "leisure",
        {"request_id": str(uuid4()), "message": "집에서 혼자 30분 안에 할 여가 추천해 줘"},
    )
    assert leisure["status"] == "succeeded"
    assert "집" in leisure["result"]["recommendation"]["tags"]
    assert leisure["result"]["recommendation"]["attributes"]["duration_minutes"] <= 30
    unsupported = submit("unsupported", {"request_id": str(uuid4()), "message": "선물로 뭘 살까?"})
    assert unsupported["status"] == "needs_candidates"
    supplied = submit(
        "supply_candidates",
        {"request_id": str(uuid4()), "action": "message", "message": "책, 머그컵, 꽃"},
        unsupported["conversation_id"],
    )
    assert supplied["status"] == "succeeded"
    assert supplied["result"]["recommendation"]["name"] in {"책", "머그컵", "꽃"}
    explicit = submit(
        "explicit_list", {"request_id": str(uuid4()), "message": "우동, 김밥, 덮밥 중 골라줘"}
    )
    assert explicit["status"] == "succeeded"
    code, replay = call("/v1/conversations", food_payload)
    assert code == 202 and replay["request_id"] == food["request_id"]
    assert replay["result"] == food["result"]
    code, _ = call("/v1/conversations", {**food_payload, "message": "different payload"})
    assert code == 409
    duplicate = {"request_id": str(uuid4()), "action": "another"}
    path = f"/v1/conversations/{explicit['conversation_id']}/requests"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: call(path, duplicate), range(2)))
    assert [code for code, _ in responses] == [202, 202], responses
    # Await the replayed job as well so the report never leaves an unverified accepted task.
    submit("concurrent_replay_result", duplicate, explicit["conversation_id"])
    code, schema = call("/openapi.json")
    assert code == 200
    (ROOT / "docs").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs/openapi.json").write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n")
    report = {
        "checked_at": datetime.now(UTC).isoformat(),
        "base_url": args.base_url,
        "model": readiness["model"],
        "catalog_count": catalog["count"],
        "cases": cases,
        "idempotency": "passed",
        "concurrent_replay": "passed",
        "payload_conflict": "passed",
        "note": "Local functional smoke, not a p95 benchmark or personalization evaluation.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(f"PASS: real Laya HTTP smoke; report: {args.output}", flush=True)


if __name__ == "__main__":
    main()
