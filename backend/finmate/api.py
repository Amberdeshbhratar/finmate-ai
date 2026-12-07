"""FinMate AI HTTP API.

Run:  uvicorn finmate.api:app --reload
Auth: username/password or Google sign-in (finmate/auth.py).
"""
import json
import logging
import os
import time
from pathlib import Path as FilePath
import secrets
import threading
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Callable, Iterator

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from finmate import assistant
from finmate.auth import Auth, AuthError, open_accounts
from finmate import services as svc
from finmate.calc import TxnKind, goal_projection, plan_goal
from finmate.copilot.graph import _text, answer_from_state, build_copilot, get_llm
from finmate.env import load_env
from finmate.metrics import Metrics
from finmate.imports.graph import build_import_graph, pending_review
from finmate.imports.parser import MAX_BYTES, MAX_ROWS
from finmate.persistence import open_checkpointer
from finmate.store import Store, UnknownUser, seed_demo

log = logging.getLogger(__name__)

# Development-only identities. Replace with Supabase JWT verification.
DEV_TOKENS = {"demo-rahul": "rahul", "demo-priya": "priya"}
_UNSET: Any = object()


class SignupIn(BaseModel):
    name: str = Field(max_length=80)
    username: str = Field(max_length=30)
    password: str = Field(max_length=128)


class LoginIn(BaseModel):
    username: str = Field(max_length=30)
    password: str = Field(max_length=128)


class GoogleIn(BaseModel):
    credential: str = Field(max_length=4096)


class TransactionIn(BaseModel):
    on: date
    description: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=50)
    kind: TxnKind
    amount: Decimal = Field(gt=0, le=Decimal("10000000000"), decimal_places=2)


class GoalPlanIn(BaseModel):
    current_cost: Decimal = Field(gt=0, le=Decimal("1e11"))
    years: int = Field(ge=1, le=60)
    monthly_investment: Decimal = Field(ge=0, le=Decimal("1e9"))
    current_savings: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("1e11"))
    annual_return_pct: Decimal = Field(ge=-50, le=50)
    annual_inflation_pct: Decimal = Field(ge=0, le=30)


class ImportIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=MAX_BYTES)   # the CSV text, read in the browser


class ImportRowDecision(BaseModel):
    row_id: int
    include: bool
    kind: TxnKind | None = None
    category: str | None = Field(default=None, max_length=50)


class ImportCommitIn(BaseModel):
    rows: list[ImportRowDecision] = Field(default_factory=list, max_length=MAX_ROWS)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str = Field(default="default", pattern=r"^[A-Za-z0-9_-]{1,64}$")
    card: "FlowIn | None" = None   # the card on screen, with the user's current selections


class FlowIn(BaseModel):
    flow: str = Field(max_length=30)
    values: dict[str, str | int | float | list[str] | None] = Field(default_factory=dict, max_length=60)


ChatIn.model_rebuild()


class FlowCommitIn(FlowIn):
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{6,64}$")


def create_app(store: Store | None = None, llm: BaseChatModel | None = _UNSET,
               checkpointer: BaseCheckpointSaver | None = None,
               on_shutdown: Callable[[], None] | None = None,
               auth: Auth | None = None, dev_tokens: bool = True) -> FastAPI:
    # dev_tokens lets tests skip signing in; the served app turns it off.
    if os.getenv("FINMATE_ENV") == "production" and (dev_tokens or not os.getenv("FINMATE_SECRET")):
        raise RuntimeError("Production needs dev tokens off and FINMATE_SECRET set.")
    auth = auth or Auth()
    if store is None:
        store = Store()
        seed_demo(store)
    if llm is _UNSET:
        llm = get_llm()
    # Thread ids are namespaced ("user:..." and "import:user:..."), so both graphs can share one saver.
    if checkpointer is None:
        checkpointer = InMemorySaver()
    copilot = build_copilot(store, llm, checkpointer)
    importer = build_import_graph(store, checkpointer)
    mode = "llm" if llm is not None else "offline"

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        if on_shutdown:
            on_shutdown()

    app = FastAPI(title="FinMate AI API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip().rstrip("/") for o in
                       os.getenv("FINMATE_CORS_ORIGINS", "http://localhost:3000").split(",")],
        allow_methods=["*"], allow_headers=["*"],
    )
    app.state.store, app.state.copilot = store, copilot
    metrics = Metrics()

    @app.middleware("http")
    async def time_requests(request, call_next):
        # For streamed answers this is the time to the first byte; Copilot totals are recorded separately.
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            if request.method != "OPTIONS" and route is not None:
                metrics.request(route.path, status, (time.perf_counter() - start) * 1000)

    def ensure_user(user_id: str, name: str) -> None:
        # Financial records are in memory, so a returning account starts empty after a restart.
        try:
            store.profile(user_id)
        except UnknownUser:
            store.add_user(user_id, name)

    def signed_in(action: Callable[[], dict], status: int) -> dict:
        try:
            session = action()
        except AuthError as e:
            raise HTTPException(status, str(e))
        ensure_user(session["user_id"], session["name"])
        return session

    @app.get("/api/auth/config")
    def auth_config():
        return {"google_client_id": auth.google_client_id}

    @app.post("/api/auth/signup", status_code=201)
    def signup(body: SignupIn):
        return signed_in(lambda: auth.signup(body.name, body.username, body.password), 422)

    @app.post("/api/auth/login")
    def login(body: LoginIn):
        return signed_in(lambda: auth.login(body.username, body.password), 401)

    @app.post("/api/auth/google")
    def google_login(body: GoogleIn):
        return signed_in(lambda: auth.google(body.credential), 401)

    def current_user(authorization: Annotated[str | None, Header()] = None) -> str:
        token = (authorization or "").removeprefix("Bearer ").strip()
        user_id = DEV_TOKENS.get(token) if dev_tokens else None
        if not user_id and (claims := auth.read(token)):
            user_id = claims["uid"]
            ensure_user(user_id, claims["name"])
        if not user_id:
            raise HTTPException(401, "Please sign in again", headers={"WWW-Authenticate": "Bearer"})
        try:
            store.profile(user_id)
        except UnknownUser:
            raise HTTPException(401, "Unknown user") from None
        return user_id

    User = Annotated[str, Depends(current_user)]

    def run_config(user_id: str, conversation_id: str) -> dict:
        # The thread is namespaced by user, so one user can't resume another's conversation.
        return {"configurable": {"thread_id": f"{user_id}:{conversation_id}", "user_id": user_id},
                "recursion_limit": 25}

    def bad_month(e: ValueError):
        return HTTPException(422, str(e))

    # -- basics ---------------------------------------------------------
    @app.get("/api/health")
    def health():
        memory = "memory" if isinstance(checkpointer, InMemorySaver) else "postgres"
        return {"status": "ok", "copilot_mode": mode, "checkpointer": memory}

    @app.get("/api/me")
    def me(user_id: User):
        return store.profile(user_id)

    @app.get("/api/dashboard")
    def dashboard(user_id: User, month: str | None = None):
        try:
            return svc.jsonable(svc.dashboard(store, user_id, month))
        except ValueError as e:
            raise bad_month(e)

    # -- transactions -------------------------------------------------
    @app.get("/api/transactions")
    def list_transactions(user_id: User, month: str | None = None, category: str | None = None,
                          kind: TxnKind | None = None, limit: int = Query(100, ge=1, le=500)):
        if month:
            try:
                svc.validate_month(month)
            except ValueError as e:
                raise bad_month(e)
        return svc.jsonable(store.transactions(user_id, month, category, kind)[:limit])

    @app.post("/api/transactions", status_code=201)
    def create_transaction(user_id: User, body: TransactionIn):
        return svc.jsonable(store.add_transaction(user_id, **body.model_dump()))

    @app.delete("/api/transactions/{txn_id}", status_code=204)
    def delete_transaction(user_id: User, txn_id: int):
        if not store.delete_transaction(user_id, txn_id):
            raise HTTPException(404, "Transaction not found")

    # -- statement import (human-in-the-loop) -------------------------
    def import_config(user_id: str, import_id: str) -> dict:
        return {"configurable": {"thread_id": f"import:{user_id}:{import_id}"}}

    def import_view(user_id: str, import_id: str) -> dict:
        snap = importer.get_state(import_config(user_id, import_id))
        if not snap.values:
            raise HTTPException(404, "Import not found")      # also for another user's import id
        review = pending_review(snap)
        if review is not None:
            return {"import_id": import_id, "status": "pending_review", **svc.jsonable(review)}
        return {"import_id": import_id, "status": snap.values.get("result", {}).get("status", "done"),
                "result": snap.values.get("result")}

    @app.post("/api/imports", status_code=201)
    def start_import(user_id: User, body: ImportIn):
        import_id = secrets.token_hex(6)
        config = import_config(user_id, import_id)
        importer.invoke({"user_id": user_id, "filename": body.filename, "content": body.content}, config)
        error = importer.get_state(config).values.get("error")
        if error:
            raise HTTPException(422, error)
        return import_view(user_id, import_id)

    @app.get("/api/imports/{import_id}")
    def get_import(user_id: User, import_id: str = Path(pattern=r"^[0-9a-f]{12}$")):
        return import_view(user_id, import_id)

    def resume(user_id: str, import_id: str, decision: dict) -> dict:
        config = import_config(user_id, import_id)
        snap = importer.get_state(config)
        if not snap.values:
            raise HTTPException(404, "Import not found")
        if pending_review(snap) is None:
            raise HTTPException(409, "This import has already been completed or cancelled")
        values = importer.invoke(Command(resume=decision), config)
        return {"import_id": import_id, **values["result"]}

    @app.post("/api/imports/{import_id}/commit")
    def commit_import(user_id: User, body: ImportCommitIn, import_id: str = Path(pattern=r"^[0-9a-f]{12}$")):
        return resume(user_id, import_id, {"action": "commit", "rows": [r.model_dump(mode="json") for r in body.rows]})

    @app.post("/api/imports/{import_id}/cancel")
    def cancel_import(user_id: User, import_id: str = Path(pattern=r"^[0-9a-f]{12}$")):
        return resume(user_id, import_id, {"action": "cancel"})

    # -- analytics & goals -------------------------------------------
    @app.get("/api/analytics/compare")
    def compare(user_id: User, earlier: str, later: str):
        try:
            svc.validate_month(earlier), svc.validate_month(later)
        except ValueError as e:
            raise bad_month(e)
        return svc.jsonable(svc.compare_months(store, user_id, earlier, later))

    @app.get("/api/analytics/cashflow")
    def cashflow(user_id: User, months: int = Query(6, ge=1, le=24)):
        return svc.jsonable(svc.cashflow(store, user_id, months))

    @app.get("/api/analytics/recurring")
    def recurring(user_id: User):
        return svc.jsonable(svc.find_recurring(store.transactions(user_id)))

    @app.get("/api/goals")
    def goals(user_id: User):
        return svc.jsonable([{"goal": g, "plan": svc.goal_plan(g)} for g in store.goals(user_id)])

    @app.post("/api/goals/plan")
    def goal_scenario(user_id: User, body: GoalPlanIn):
        args = dict(
            current_cost=body.current_cost, years=body.years,
            monthly_investment=body.monthly_investment, current_savings=body.current_savings,
            annual_return=body.annual_return_pct / 100, annual_inflation=body.annual_inflation_pct / 100,
        )
        return svc.jsonable({**svc.jsonable(plan_goal(**args)), "projection": goal_projection(**args)})

    # -- interactive assistant ----------------------------------------
    saved: dict[tuple[str, str], str] = {}   # confirmed cards, so a repeat click can't save twice
    save_lock = threading.Lock()

    @app.post("/api/assistant/run")
    def run_flow(user_id: User, body: FlowIn):
        try:
            return assistant.run(store, user_id, body.flow, body.values)
        except (ValueError, KeyError, ArithmeticError) as e:
            raise HTTPException(422, str(e) or "Check the values and try again")

    @app.post("/api/assistant/commit")
    def commit_flow(user_id: User, body: FlowCommitIn):
        with save_lock:
            key = (user_id, body.request_id)
            if key not in saved:
                try:
                    saved[key] = assistant.commit(store, user_id, body.flow, body.values)
                except (ValueError, KeyError, ArithmeticError) as e:
                    raise HTTPException(422, str(e) or "Check the values and try again")
            return {"message": saved[key]}

    def flow_events(user_id: str, body: ChatIn, config: dict, sse) -> Iterator[str] | None:
        """Answer with an interactive card when the request matches a flow."""
        card = body.card.model_dump() if body.card else None
        try:
            found = assistant.resolve(store, user_id, body.message, card)
        except (ValueError, KeyError, ArithmeticError):
            card, found = None, assistant.resolve(store, user_id, body.message, None)
        if found is None:
            if card and card["flow"] in assistant.FLOWS:
                # A general question: let the model see what is selected on screen now.
                try:
                    view = assistant.run(store, user_id, card["flow"], card["values"])
                    copilot.update_state(config, {"messages": [AIMessage(
                        assistant.context(view), additional_kwargs={"hidden": True})]}, as_node="finalize")
                except Exception:
                    log.exception("Couldn't keep the card context")
            return None
        flow, values, changed = found

        def events():
            try:
                yield sse("intent", {"intent": flow})
                yield sse("tool_call", {"name": flow, "args": {}})
                view = assistant.run(store, user_id, flow, values)
                view["request_id"] = secrets.token_hex(8)
                if changed:
                    view["summary"] = f"Updated {'; '.join(changed)}. {view['summary']}"
                if flow == "plan" and card and card["flow"] != "plan" and card["flow"] in assistant.FLOWS:
                    last = assistant.run(store, user_id, card["flow"], card["values"])
                    charts = [b for b in last["blocks"] if b["type"] == "chart"]
                    if charts:
                        view["blocks"] = view["blocks"] + charts[-1:]
                yield sse("tool_result", {"name": flow, "status": "success"})
                copilot.update_state(config, {
                    "messages": [HumanMessage(body.message),
                                 AIMessage(assistant.context(view), additional_kwargs={"ui": view})],
                    "intent": flow, "tools_used": [flow], "grounded": None}, as_node="finalize")
                yield sse("answer", {"answer": view["summary"], "ui": view, "intent": flow, "tools_used": [flow],
                                     "grounded": None, "mode": mode, "conversation_id": body.conversation_id})
            except Exception:
                log.exception("Assistant flow failed")
                yield sse("error", {"message": "I couldn't work that out. Check the amounts and dates and try again."})
            yield sse("done", {})

        return events()

    # -- metrics --------------------------------------------------------
    @app.get("/api/metrics")
    def live_metrics(user_id: User):
        return metrics.snapshot()

    @app.get("/api/metrics/quality")
    def quality_report(user_id: User):
        path = FilePath(__file__).resolve().parents[1] / "evals" / "results.json"
        if not path.is_file():
            raise HTTPException(404, "No quality report has been generated yet")
        return json.loads(path.read_text(encoding="utf-8"))

    # -- copilot ------------------------------------------------------
    @app.post("/api/copilot/chat")
    def chat(user_id: User, body: ChatIn):
        values = copilot.invoke({"messages": [HumanMessage(body.message)]},
                                run_config(user_id, body.conversation_id))
        return {**answer_from_state(values), "mode": mode, "conversation_id": body.conversation_id}

    @app.post("/api/copilot/stream")
    def stream(user_id: User, body: ChatIn):
        config = run_config(user_id, body.conversation_id)

        def sse(event: str, data: Any) -> str:
            return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        def events() -> Iterator[str]:
            try:
                for ns, kind, chunk in copilot.stream(
                    {"messages": [HumanMessage(body.message)]}, config,
                    stream_mode=["updates", "messages"], subgraphs=True,
                ):
                    if kind == "messages":
                        msg, meta = chunk
                        if (isinstance(msg, AIMessageChunk) and msg.content
                                and meta.get("langgraph_node") in ("agent", "general")):
                            yield sse("token", {"text": _text(msg)})
                        continue
                    for node, update in chunk.items():
                        if not ns:
                            if node == "classify":
                                yield sse("intent", {"intent": update["intent"]})
                            continue  # parent updates repeat history; tool events come from subgraphs
                        for m in (update or {}).get("messages", []) if isinstance(update, dict) else []:
                            if isinstance(m, AIMessage) and m.tool_calls:
                                for c in m.tool_calls:
                                    yield sse("tool_call", {"name": c["name"], "args": c["args"]})
                            elif isinstance(m, ToolMessage):
                                yield sse("tool_result", {"name": m.name, "status": m.status})
                state = copilot.get_state(config)
                yield sse("answer", {**answer_from_state(state.values), "mode": mode,
                                     "conversation_id": body.conversation_id})
            except Exception:  # never leak internals to the client
                yield sse("error", {"message": "The copilot hit an error. Please try again."})
            yield sse("done", {})

        cards = flow_events(user_id, body, config, sse)

        def timed(source: Iterator[str], kind: str) -> Iterator[str]:
            start, first, intent, failed = time.perf_counter(), None, None, False
            try:
                for chunk in source:
                    if first is None:
                        first = (time.perf_counter() - start) * 1000
                    if chunk.startswith("event: intent"):
                        intent = json.loads(chunk.split("data: ", 1)[1]).get("intent")
                    failed = failed or chunk.startswith("event: error")
                    yield chunk
            finally:
                metrics.copilot(kind, intent, first, (time.perf_counter() - start) * 1000, failed)

        return StreamingResponse(timed(cards, "card") if cards is not None else timed(events(), "model"),
                                 media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/copilot/history")
    def history(user_id: User, conversation_id: str = Query("default", pattern=r"^[A-Za-z0-9_-]{1,64}$")):
        state = copilot.get_state(run_config(user_id, conversation_id))
        msgs = state.values.get("messages", []) if state.values else []
        return [{"role": "user" if isinstance(m, HumanMessage) else "assistant",
                 "content": m.additional_kwargs.get("ui", {}).get("summary") or _text(m),
                 **({"ui": m.additional_kwargs["ui"]} if "ui" in m.additional_kwargs else {})}
                for m in msgs
                if isinstance(m, HumanMessage)
                or (isinstance(m, AIMessage) and not m.tool_calls and not m.additional_kwargs.get("hidden"))]

    return app


load_env()
_checkpointer, _close_checkpointer = open_checkpointer()
_auth = Auth(open_accounts(), os.getenv("FINMATE_SECRET"), os.getenv("GOOGLE_CLIENT_ID"))
app = create_app(checkpointer=_checkpointer, on_shutdown=_close_checkpointer, auth=_auth, dev_tokens=False)
