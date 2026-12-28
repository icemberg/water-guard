"""The HTTP interface. It changes nothing in the network and makes no verdict.

`/api/ask` gives the same answer as the command line. `/api/evidence` gives the data to draw it.
"""

import functools
import mimetypes
import secrets
import threading
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, FiniteFloat
from starlette.exceptions import HTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from water_guard.agent import Reply
from water_guard.build import Product
from water_guard.config import Settings
from water_guard.domain.answer import Answer
from water_guard.domain.areas import AreaFacts, DrawnArea, draw
from water_guard.domain.connections import ConnectionCheck, Connections
from water_guard.domain.evidence import Evidence, build_evidence
from water_guard.domain.models import Drawing
from water_guard.domain.request import MAX_PIPES, MAX_QUESTION_LENGTH
from water_guard.domain.units import show_limit
from water_guard.errors import UnknownPipeError
from water_guard.logs import log_step, logger, trace
from water_guard.web.guards import (
    OPENFREEMAP_PATH,
    RequestGuard,
    error_response,
    google_headers,
)
from water_guard.web.limits import Conversations, RequestLimit

_STATIC = Path(__file__).parent / "static"
_WAIT_FOR_PLACE_S = 10.0
# The Windows registry can give a different type for these files, and the browser then stops them.
for _ending in (".js", ".mjs"):
    mimetypes.add_type("text/javascript", _ending)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    conversation: str | None = Field(default=None, max_length=64)


class Answered(BaseModel):
    conversation: str
    kind: str
    text: str
    reference: str
    read_by_model: bool
    limit_m: float | None  # exact, for /api/evidence. The sentences have the rounded value.
    answer: Answer | None


class Setup(BaseModel):
    drawing: Drawing
    default_limit: str
    default_limit_m: float
    max_question_length: int
    reads_with: str
    solver_version: str
    street_maps: list[str]  # in the order to try them


class AreaChoice(BaseModel):
    id: str
    name: str
    country: str
    source: str
    facts: AreaFacts


class Busy(Exception):
    """All places are in use. The engineer can try again."""


def create_app(product: Product, settings: Settings) -> FastAPI:
    conversations = Conversations(product.new_agent, settings.web_max_conversations,
                                  settings.web_conversation_minutes * 60)
    limit = RequestLimit(settings.web_requests_per_minute)
    places = threading.BoundedSemaphore(settings.web_max_parallel)
    ready = threading.Event()

    def warm_up() -> None:
        """Run each solver now: it proves that they work, and the first engineer waits less."""
        try:
            for solver in product.solvers:
                solver.run(product.network, [])
            ready.set()
        except Exception:  # noqa: BLE001 - the health check reports it, and the log has the cause
            logger.error("warm-up failed", exc_info=True)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        threading.Thread(target=warm_up, daemon=True).start()
        yield

    app = FastAPI(title="water-guard", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.web_allowed_hosts))
    app.add_middleware(RequestGuard)

    def count_request(request: Request) -> None:
        address = request.client.host if request.client else "unknown"
        if wait_s := limit.seconds_to_wait(address):
            raise HTTPException(429, headers={"Retry-After": str(int(wait_s) + 1)})

    @contextmanager
    def place() -> Generator[None]:
        if not places.acquire(timeout=_WAIT_FOR_PLACE_S):
            raise Busy
        try:
            yield
        finally:
            places.release()

    limited = [Depends(count_request)]

    @app.post("/api/ask", dependencies=limited)
    def ask(body: Question) -> Answered:
        with place():
            key, conversation = conversations.get(body.conversation)
            with conversation.lock:
                reply: Reply = conversation.agent.ask(body.question)
        return Answered(
            conversation=key, kind=reply.kind, text=reply.text, reference=reply.trace_id,
            read_by_model=reply.read_by_model, answer=reply.answer,
            limit_m=reply.assessments[0].limit_m if reply.assessments else None,
        )

    @app.get("/api/evidence", dependencies=limited)
    def evidence(
        limit_m: Annotated[FiniteFloat, Query(gt=0, le=10_000)],
        pipe: Annotated[list[Annotated[str, Field(max_length=64)]] | None,
                        Query(max_length=MAX_PIPES)] = None,
    ) -> Evidence:
        """No pipe: the normal case, with all pipes open."""
        pipes = sorted(set(pipe or []))
        if not product.network.pipe_ids.issuperset(pipes):
            raise UnknownPipeError
        with place(), trace(), log_step("evidence", pipes=pipes):
            return build_evidence(*product.study.examine(product.network, pipes, limit_m))

    has_google = settings.street_maps and settings.google_maps_api_key is not None
    street_maps = (["google"] if has_google else []) + ["openfreemap"] * settings.street_maps

    @app.get("/api/setup")
    def setup() -> Setup:
        return Setup(
            drawing=product.drawing, default_limit=show_limit(product.default_limit_m),
            default_limit_m=product.default_limit_m, max_question_length=MAX_QUESTION_LENGTH,
            reads_with=product.model_name or "rules", solver_version=f"WNTR {version('wntr')}",
            street_maps=street_maps if product.drawing.position else [],
        )

    area_choices = [AreaChoice(id=a.id, name=a.name, country=a.country, source=a.source,
                               facts=a.facts) for a in product.areas.values()]

    @app.get("/api/areas")
    def areas() -> list[AreaChoice]:
        """Real places. They have pipes to look at, and never a verdict."""
        return area_choices

    @app.get("/api/areas/{area_id}")
    def area(area_id: str) -> DrawnArea:
        if area_id not in product.areas:
            raise HTTPException(404)
        return draw(product.areas[area_id])

    @functools.cache
    def connections(area_id: str) -> Connections:
        return Connections(product.areas[area_id])

    @app.get("/api/areas/{area_id}/pipes/{pipe}/connections", dependencies=limited)
    def connection_check(area_id: str, pipe: int) -> ConnectionCheck:
        """Which pipes lose their link on the map? No pressure, and never a verdict."""
        found = product.areas.get(area_id)
        if found is None or found.example_pipe is None or not 0 <= pipe < len(found.pipes):
            raise HTTPException(404)
        with trace(), log_step("connections", area=area_id, pipe=pipe) as fields:
            check = connections(area_id).check(pipe)
            fields.update(result=check.result, lost=len(check.lost))
        return check

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    def is_ready() -> JSONResponse:
        """Not ready: the two solvers did not give a result, so no closure can be SAFE."""
        if not ready.is_set():
            return error_response(503, "The solvers are not ready.")
        return JSONResponse({"status": "ok"})

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(_STATIC / "index.html")

    @app.get("/basemap/google")
    def google_map() -> HTMLResponse:
        if not has_google:
            raise HTTPException(404)
        nonce = secrets.token_urlsafe(16)
        page = (_STATIC / "basemap/google.html").read_text(encoding="utf-8")
        page = page.replace("{nonce}", nonce).replace("{key}", settings.google_maps_api_key or "")
        return HTMLResponse(page, headers=google_headers(nonce))

    if settings.street_maps:
        app.mount(OPENFREEMAP_PATH, StaticFiles(directory=_STATIC / "basemap/openfreemap",
                                                html=True), name="openfreemap")
    app.mount("/static", StaticFiles(directory=_STATIC), name="static")
    _add_error_answers(app)
    return app


def _add_error_answers(app: FastAPI) -> None:
    messages = {404: "This address does not exist.", 405: "This method is not possible here.",
                429: "Too many questions in one minute. Wait, and then ask again."}

    @app.exception_handler(HTTPException)
    def http_problem(_: Request, error: HTTPException) -> JSONResponse:
        response = error_response(error.status_code,
                                  messages.get(error.status_code, "This request is not possible."))
        response.headers.update(error.headers or {})
        return response

    @app.exception_handler(RequestValidationError)
    def wrong_input(_: Request, __: RequestValidationError) -> JSONResponse:
        return error_response(422, f"Write a question of 1 to {MAX_QUESTION_LENGTH} characters.")

    @app.exception_handler(UnknownPipeError)
    def unknown_pipe(_: Request, __: UnknownPipeError) -> JSONResponse:
        return error_response(404, "The network has no pipe with this name.")

    @app.exception_handler(Busy)
    def busy(_: Request, __: Busy) -> JSONResponse:
        return error_response(503, "Too many checks at the same time. Try again soon.", 5)

    @app.exception_handler(Exception)
    def unexpected(_: Request, __: Exception) -> JSONResponse:
        logger.error("request failed", exc_info=True)
        return error_response(500, "An internal error stopped this request.")
