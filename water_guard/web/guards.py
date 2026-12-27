"""One layer around all requests: size limit, security headers and one log line."""

import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from water_guard.logs import logger

_MAX_BODY_BYTES = 16_384
_HEADERS = {
    # Only our own files. No code in the page itself, so an injected text cannot run.
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                               "img-src 'self'; connect-src 'self'; frame-src 'self'; "
                               "form-action 'none'; base-uri 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
}


OPENFREEMAP_PATH = "/basemap/openfreemap"
_OPENFREEMAP_POLICY = (
    "default-src 'none'; script-src 'self'; worker-src 'self'; style-src 'self'; "
    "img-src 'self' data: blob: https://tiles.openfreemap.org; "
    "connect-src 'self' https://tiles.openfreemap.org; "
    "form-action 'none'; base-uri 'none'; frame-ancestors 'self'"
)


def google_headers(nonce: str) -> dict[str, str]:
    """The rules that Google asks for. They apply only to the frame with the Google map."""
    return {
        "Content-Security-Policy":
            f"default-src 'none'; script-src 'nonce-{nonce}' 'strict-dynamic' https: blob:; "
            "img-src 'self' https://*.googleapis.com https://*.gstatic.com *.google.com "
            "*.googleusercontent.com data:; frame-src *.google.com; "
            "connect-src 'self' https://*.googleapis.com *.google.com https://*.gstatic.com "
            "data: blob:; font-src https://fonts.gstatic.com; "
            f"style-src 'nonce-{nonce}' https://fonts.googleapis.com; worker-src blob:; "
            "form-action 'none'; base-uri 'none'; frame-ancestors 'self'",
        # Google compares this address with the addresses that the key permits.
        "Referrer-Policy": "strict-origin-when-cross-origin",
    }


class RequestGuard:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        start, status = time.perf_counter(), 500

        async def send_with_headers(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                if scope["path"].startswith(OPENFREEMAP_PATH):
                    # Also for the worker file: a worker follows the rules of its own response.
                    headers["Content-Security-Policy"] = _OPENFREEMAP_POLICY
                for name, value in _HEADERS.items():
                    headers.setdefault(name, value)
                headers["Cache-Control"] = (
                    "no-store" if scope["path"].startswith("/api/") else "no-cache"
                )
            await send(message)

        try:
            if problem := _body_problem(scope):
                await problem(scope, receive, send_with_headers)
            else:
                await self._app(scope, receive, send_with_headers)
        finally:
            # The path is safe to log. The question is in the body, and we never log it.
            logger.info("request", extra={"fields": {
                "method": scope["method"], "path": scope["path"], "status": status,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
            }})


def _body_problem(scope: Scope) -> JSONResponse | None:
    if scope["method"] in ("GET", "HEAD"):
        return None
    length = Headers(scope=scope).get("content-length", "")
    if not length.isdecimal():
        return error_response(411, "The request must give its length.")
    if int(length) > _MAX_BODY_BYTES:
        return error_response(413, "The request is too large.")
    return None


def error_response(status: int, message: str, wait_s: float = 0) -> JSONResponse:
    """All errors have the same shape, and never a detail from inside the program."""
    headers = {"Retry-After": str(int(wait_s) + 1)} if wait_s else None
    return JSONResponse({"error": message}, status_code=status, headers=headers)
