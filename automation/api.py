import json
from contextlib import ExitStack, asynccontextmanager
from secrets import compare_digest
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Response
from fastapi.staticfiles import StaticFiles

from automation.agents import DemoAgents, HermesWriter, OpenClawRouter, Router, Writer
from automation.models import InputEvent, Lead, Record, Review
from automation.service import CaseService
from automation.settings import PACKAGE_DIR, Settings
from automation.storage import Conflict, NotFound, Store


def create_app(settings: Settings | None = None, *, transport: httpx.BaseTransport | None = None):
    config = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(server: FastAPI):
        store = Store(config.database)
        playbook = json.loads((PACKAGE_DIR / "playbook.json").read_text(encoding="utf-8"))
        with ExitStack() as resources:
            demo = DemoAgents()
            router: Router = demo
            writer: Writer = demo
            if config.openclaw and config.hermes:
                client = resources.enter_context(httpx.Client(timeout=15, transport=transport))
                router = OpenClawRouter(client, config.openclaw)
                writer = HermesWriter(client, config.hermes)
            server.state.store = store
            server.state.cases = CaseService(store, router, writer, playbook)
            yield

    server = FastAPI(title="Pitay Sales Automation", version="0.1.0", lifespan=lifespan)

    def require_operator(authorization: str = Header(default="")):
        actual = authorization.encode("utf-8")
        expected = f"Bearer {config.operator_token}".encode("utf-8")
        if config.operator_token and not compare_digest(actual, expected):
            raise HTTPException(401, "Operator authentication required.")

    api = APIRouter(prefix="/api/v1", dependencies=[Depends(require_operator)])

    @server.get("/health")
    def health():
        return {"status": "ok", "mode": "live" if config.openclaw else "demo"}

    @api.post("/events", response_model=Record)
    def intake(event: InputEvent, response: Response):
        try:
            record = server.state.cases.intake(event)
        except Conflict as error:
            raise HTTPException(409, str(error)) from error
        if record.status == "failed":
            response.status_code = 502
        elif record.status == "processing":
            response.status_code = 202
        return record

    @api.get("/cases", response_model=list[Record])
    def cases():
        return server.state.store.cases()

    @api.post("/cases/{event_id}/review", response_model=Record)
    def review(event_id: UUID, review: Review):
        try:
            return server.state.store.review(str(event_id), approve=review.decision == "approve")
        except NotFound as error:
            raise HTTPException(404, "Case not found.") from error
        except Conflict as error:
            raise HTTPException(409, str(error)) from error

    @api.get("/leads", response_model=list[Lead])
    def leads():
        return server.state.store.leads()

    server.include_router(api)
    server.mount("/", StaticFiles(directory=PACKAGE_DIR / "web", html=True), name="web")
    return server


app = create_app()
