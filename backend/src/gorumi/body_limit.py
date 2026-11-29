"""Bound HTTP request bodies before FastAPI reads or parses user input."""

from __future__ import annotations

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int = 64 * 1024) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        lengths = [value for name, value in scope.get("headers", []) if name == b"content-length"]
        if lengths:
            # Reject ambiguous/invalid framing without parsing arbitrarily large integers.
            length = lengths[0]
            if len(lengths) != 1 or not length.isdigit():
                await JSONResponse(
                    {"detail": "잘못된 Content-Length 헤더입니다."}, status_code=400
                )(scope, receive, send)
                return
            normalized = length.lstrip(b"0") or b"0"
            if len(normalized) > len(str(self.max_bytes)) or int(normalized) > self.max_bytes:
                await self.reject(scope, receive, send)
                return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > self.max_bytes:
                await self.reject(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        delivered = False

        async def bounded_receive() -> Message:
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, bounded_receive, send)

    async def reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        await JSONResponse({"detail": "요청 본문이 허용 크기를 초과했습니다."}, status_code=413)(
            scope, receive, send
        )
