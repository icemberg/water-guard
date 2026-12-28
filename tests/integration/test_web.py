"""The HTTP interface: correct answers, separate conversations, and limits."""

import json
import logging
import re
import threading
import time
from collections.abc import Collection, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from tests.fakes import NETWORK
from tests.integration.test_agent import LIMIT, ScriptedModel, TwoPipeSolver
from water_guard.agent import Agent
from water_guard.build import Product
from water_guard.config import Settings
from water_guard.domain.areas import Area, RealPipe
from water_guard.domain.models import Drawing, Link, MapPosition, Network, Place, SolverResult
from water_guard.errors import SolverError
from water_guard.logs import JsonFormatter, logger
from water_guard.study import ClosureStudy
from water_guard.web.app import create_app
from water_guard.web.limits import Conversations, RequestLimit

AREA = Area(
    id="testville", name="Testville", country="Nowhere", source="Test map", licence="none",
    source_url="https://example.com", read_on=date(2026, 12, 27), west=77.5, south=12.9, east=77.6,
    north=13.0, pipes=(RealPipe(points=((77.51, 12.91), (77.52, 12.92)), diameter_mm=300),),
)
STATIC = Path(__file__).parents[2] / "water_guard/web/static"
DRAWING = Drawing(
    network="Tiny",
    links=(Link(name="1", kind="pipe", start="A", end="B", points=((0, 0), (1, 1))),),
    places=(Place(name="A", kind="customer", x=0, y=0), Place(name="B", kind="customer", x=1, y=1)),
)


def make_client(solver: Any = None, drawing: Drawing = DRAWING,
                areas: dict[str, Area] | None = None, **settings: Any) -> TestClient:
    solvers = (solver or TwoPipeSolver("one"), TwoPipeSolver("two"))
    study = ClosureStudy(solvers, 0.1)
    product = Product(new_agent=lambda: Agent(study, NETWORK, None, LIMIT), study=study,
                      solvers=solvers, network=NETWORK, drawing=drawing, default_limit_m=LIMIT,
                      model_name=None, areas=areas or {"testville": AREA})
    app = create_app(product, Settings(web_allowed_hosts=("testserver",), **settings))
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def client() -> Iterator[TestClient]:
    with make_client() as opened:
        yield opened


def ask(client: TestClient, question: str, conversation: str | None = None) -> dict[str, Any]:
    response = client.post("/api/ask", json={"question": question, "conversation": conversation})
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def test_the_answer_and_its_evidence_agree(client: TestClient) -> None:
    for pipe, verdict in (("1", "SAFE"), ("2", "NOT SAFE")):
        body = ask(client, f"Can we close pipe {pipe}?")
        assert body["text"].startswith(f"{verdict}: close pipe {pipe}")
        (closure,) = body["answer"]["closures"]
        evidence = client.get("/api/evidence", params={"pipe": pipe, "limit_m": body["limit_m"]})
        assert evidence.json()["verdict"] == closure["verdict"] == verdict
        assert evidence.json()["reasons"] == closure["reasons"]


def test_conversations_do_not_share_their_memory(client: TestClient) -> None:
    first = ask(client, "Close pipe 1, limit 30 psi")
    second = ask(client, "Close pipe 2", first["conversation"])
    assert "from your earlier question" in second["text"]
    other = ask(client, "Close pipe 2")
    assert other["conversation"] != first["conversation"]
    assert "the default" in other["text"]


def test_yes_with_an_unknown_conversation_approves_nothing(client: TestClient) -> None:
    assert ask(client, "Close pipe 2, limit 1.5 m")["kind"] == "question"
    assert ask(client, "yes", "an-old-or-false-key")["kind"] == "question"


def test_a_solver_fault_is_never_safe() -> None:
    class Broken(TwoPipeSolver):
        def run(self, network: Network, closed_pipes: Collection[str]) -> SolverResult:
            raise SolverError("no result")

    with make_client(Broken("one")) as client:
        assert ask(client, "Close pipe 1")["text"].startswith("CANNOT TELL")
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 503


@pytest.mark.parametrize(("query", "status"), [
    ({"limit_m": "14"}, 200), ({"limit_m": "nan"}, 422), ({"limit_m": "0"}, 422), ({}, 422),
    ({"limit_m": "14", "pipe": "999"}, 404), ({"limit_m": "14", "pipe": ["1"] * 11}, 422),
])
def test_evidence_checks_its_input(client: TestClient, query: Any, status: int) -> None:
    assert client.get("/api/evidence", params=query).status_code == status


@pytest.mark.parametrize(
    "body", [{}, {"question": ""}, {"question": "x" * 2001}, {"question": 5}, []]
)
def test_a_wrong_question_gives_a_short_error(client: TestClient, body: Any) -> None:
    response = client.post("/api/ask", json=body)
    assert response.status_code == 422 and set(response.json()) == {"error"}


def test_an_internal_error_shows_no_detail() -> None:
    solver = TwoPipeSolver("one")
    with make_client(solver) as client:
        solver.fails = MemoryError("a private detail")
        response = client.get("/api/evidence", params={"limit_m": 14})
    assert response.status_code == 500 and "private" not in response.text


def test_ready_only_after_both_solvers_ran(client: TestClient) -> None:
    for _ in range(100):
        if client.get("/health/ready").status_code == 200:
            return
        time.sleep(0.05)
    pytest.fail("never ready")


def test_size_host_and_rate_limits() -> None:
    with make_client(web_requests_per_minute=3) as client:
        assert client.post("/api/ask", content=b"x" * 20_000).status_code == 413
        assert client.post("/api/ask", content=iter([b"{}"])).status_code == 411
        assert client.get("/", headers={"Host": "evil.example"}).status_code == 400
        for _ in range(3):
            ask(client, "Close pipe 1")
        refused = client.post("/api/ask", json={"question": "Close pipe 1"})
        assert refused.status_code == 429 and int(refused.headers["Retry-After"]) > 0
        assert client.get("/health/live").status_code == 200


def test_each_response_has_the_security_headers(client: TestClient) -> None:
    for path in ("/", "/static/main.js", "/api/setup", "/nothing"):
        headers = client.get(path).headers
        assert "script-src 'self'" in headers["Content-Security-Policy"]
        assert headers["X-Content-Type-Options"] == "nosniff"
    assert client.get("/api/setup").headers["Cache-Control"] == "no-store"
    assert client.get("/openapi.json").status_code == 404


def test_the_question_is_not_in_the_log(client: TestClient) -> None:
    lines: list[str] = []

    class Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(JsonFormatter().format(record))

    handler = Keep()
    logger.addHandler(handler)
    logger.setLevel("INFO")
    try:
        ask(client, "Close pipe 1 near the secret bunker")
    finally:
        logger.removeHandler(handler)
    requests = [json.loads(line) for line in lines if '"request"' in line]
    assert requests and requests[-1]["path"] == "/api/ask" and requests[-1]["status"] == 200
    assert "bunker" not in "".join(lines)


def test_many_engineers_at_the_same_time_get_their_own_answer(client: TestClient) -> None:
    wrong: list[str] = []

    def engineer(number: int) -> None:
        pipe, verdict = ("1", "SAFE") if number % 2 else ("2", "NOT SAFE")
        text = ask(client, f"Can we close pipe {pipe}?")["text"]
        if not text.startswith(f"{verdict}: close pipe {pipe}"):
            wrong.append(text)

    threads = [threading.Thread(target=engineer, args=(i,)) for i in range(40)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert wrong == []


def test_old_conversations_end_and_the_number_is_limited() -> None:
    now = [0.0]
    study = ClosureStudy([TwoPipeSolver("one")], 0.1)
    store = Conversations(lambda: Agent(study, NETWORK, ScriptedModel(), LIMIT), max_open=2,
                          max_idle_s=60, clock=lambda: now[0])
    first, conversation = store.get(None)
    assert store.get(first)[1] is conversation
    now[0] = 61
    assert store.get(first)[0] != first
    a, b, c = (store.get(None)[0] for _ in range(3))
    assert store.get(c)[0] == c and store.get(b)[0] == b and store.get(a)[0] != a


def test_the_request_limit_opens_again() -> None:
    now = [0.0]
    limit = RequestLimit(2, clock=lambda: now[0])
    assert [limit.seconds_to_wait("x") for _ in range(3)] == [0, 0, 60]
    assert limit.seconds_to_wait("y") == 0
    now[0] = 60
    assert limit.seconds_to_wait("x") == 0


def test_the_page_has_no_unsafe_html_and_makes_no_decision() -> None:
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"\son\w+=|style=|<script(?![^>]*src=)|https?://", page)
    scripts = "".join(p.read_text(encoding="utf-8") for p in STATIC.rglob("*.js"))
    unsafe = r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\("
    assert not re.search(unsafe, scripts)
    # The browser compares no pressure with the limit. The server sends the marks.
    assert not re.search(r"[<>]=?\s*(?:\w+\.)*limit", scripts, re.IGNORECASE)


POSITIONED = DRAWING.model_copy(update={"position": MapPosition(note="not real")})


@pytest.mark.parametrize(("settings", "drawing", "maps"), [
    ({}, POSITIONED, ["openfreemap"]),
    ({"google_maps_api_key": "a-Key_1"}, POSITIONED, ["google", "openfreemap"]),
    ({"google_maps_api_key": "a-Key_1", "street_maps": False}, POSITIONED, []),
    ({"google_maps_api_key": "a-Key_1"}, DRAWING, []),  # no position: no street map
])
def test_the_screen_offers_only_possible_street_maps(
    settings: Any, drawing: Drawing, maps: list[str]
) -> None:
    with make_client(drawing=drawing, **settings) as client:
        assert client.get("/api/setup").json()["street_maps"] == maps
        google = "google_maps_api_key" in settings and settings.get("street_maps", True)
        assert client.get("/basemap/google").status_code == (200 if google else 404)
        is_on = settings.get("street_maps", True)
        assert client.get("/basemap/openfreemap/").status_code == (200 if is_on else 404)


def test_each_map_frame_has_its_own_rules_and_the_page_stays_strict() -> None:
    with make_client(google_maps_api_key="a-Key_1") as client:
        page = client.get("/").headers["Content-Security-Policy"]
        assert "google" not in page and "openfreemap.org" not in page and "unsafe" not in page
        google = client.get("/basemap/google")
        policy = google.headers["Content-Security-Policy"]
        assert "frame-ancestors 'self'" in policy and "unsafe" not in policy
        assert google.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        nonce = policy.split("nonce-")[1].split("'")[0]
        assert google.text.count(f'nonce="{nonce}"') == 2 and 'data-key="a-Key_1"' in google.text
        assert client.get("/basemap/google").headers["Content-Security-Policy"] != policy
        worker = client.get("/basemap/openfreemap/vendor/maplibre-gl-worker.mjs")
        assert worker.headers["Content-Type"].startswith("text/javascript")
        assert "https://tiles.openfreemap.org" in worker.headers["Content-Security-Policy"]


def test_a_key_cannot_put_code_into_the_page() -> None:
    with pytest.raises(ValueError, match="google_maps_api_key"):
        Settings(google_maps_api_key='"><script>')


def test_a_real_area_has_pipes_and_never_a_verdict(client: TestClient) -> None:
    (choice,) = client.get("/api/areas").json()
    assert (choice["id"], choice["facts"]["pipes"]) == ("testville", 1)
    area = client.get("/api/areas/testville")
    assert area.json()["pipes"][0]["diameter_mm"] == 300
    assert "no verdict" in area.json()["note"]
    assert "SAFE" not in area.text
    assert client.get("/api/areas/nothing").status_code == 404


def test_the_connection_check_is_only_for_areas_with_all_pipes() -> None:
    street = RealPipe(points=((77.52, 12.92), (77.53, 12.93)), up_to_mm=300)
    end = RealPipe(points=((77.53, 12.93), (77.54, 12.93)), up_to_mm=300)
    main = RealPipe(points=((77.51, 12.91), (77.52, 12.92)), over_mm=300)
    full = AREA.model_copy(update={"id": "full", "pipes": (main, street, end), "example_pipe": 1})
    with make_client(areas={"testville": AREA, "full": full}) as client:
        check = client.get("/api/areas/full/pipes/1/connections")
        assert (check.json()["result"], check.json()["lost"]) == ("others lose their link", [2])
        assert "safe" not in check.text.lower()
        for wrong in ("full/pipes/3", "full/pipes/-1", "testville/pipes/0", "nothing/pipes/0"):
            assert client.get(f"/api/areas/{wrong}/connections").status_code == 404
