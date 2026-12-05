"""FinMate copilot graph.

    START → classify ─┬─ expense        (tool-calling subgraph) ─┐
                      ├─ goal_planning  (tool-calling subgraph) ─┤
                      ├─ general        (education, no data)    ─┼→ finalize → END
                      ├─ advice_request (fixed safe answer)     ─┤
                      └─ unsupported    (fixed answer)          ─┘

`finalize` is the validation step: it records which tools ran and blocks any
answer about the user's money that wasn't backed by a successful tool call.
With an LLM, the subgraphs run a ReAct loop; without one, the deterministic
policy in `offline.py` drives the very same nodes and tools.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel, Field

from finmate import services as svc
from finmate.copilot import offline
from finmate.copilot.tools import EXPENSE_TOOLS, GOAL_TOOLS, build_tools
from finmate.store import Store

Intent = Literal["expense", "goal_planning", "general", "advice_request", "unsupported"]
DATA_INTENTS = ("expense", "goal_planning")
UNGROUNDED_ANSWER = ("I couldn't verify that against your records, so I won't guess. "
                     "Try asking about a specific month, category or goal.")


MODEL_ERROR_ANSWER = "The AI model couldn't complete that request. Please try again or rephrase it."
log = logging.getLogger(__name__)
_NUMERIC = re.compile(r"-?\d+(\.\d+)?")


def _format_money(value, key: str = ""):
    """Pre-format rupee amounts so the model copies them instead of regrouping digits."""
    if isinstance(value, dict):
        return {k: _format_money(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_format_money(v, key) for v in value]
    is_rate = key.endswith(("_pct", "_rate")) or key.startswith("annual_") or key == "pct_change"
    if isinstance(value, str) and not is_rate and _NUMERIC.fullmatch(value):
        return svc.inr(value)
    return value


def _for_model(msg: AnyMessage) -> AnyMessage:
    if not isinstance(msg, ToolMessage) or msg.status == "error":
        return msg
    try:
        data = json.loads(msg.content)
    except (TypeError, ValueError):
        return msg
    return msg.model_copy(update={"content": json.dumps(_format_money(data), ensure_ascii=False)})


def _ask_model(model, messages: list, config: RunnableConfig) -> AIMessage:
    """One retry, then a plain answer: a provider error must not leave a question unanswered in memory."""
    for _ in range(2):
        try:
            return model.invoke(messages, config)
        except Exception:
            log.exception("LLM call failed")
    return AIMessage(MODEL_ERROR_ANSWER)


class IntentDecision(BaseModel):
    """Route the user's latest message."""
    intent: Intent = Field(description=(
        "expense: the user's own income, spending, savings, transactions, budgets or net worth. "
        "goal_planning: house/car/retirement/education goals, SIP amounts, target corpus, what-if "
        "investment amounts or timelines. general: explaining financial concepts, no personal data. "
        "advice_request: asks which specific stock/fund/security to buy or sell, or for personalised "
        "investment recommendations. unsupported: analysis of stock/mutual-fund holdings or portfolio "
        "(not available yet), or anything unrelated to personal finance."))


class CopilotState(MessagesState):
    intent: str | None
    tools_used: list[str]
    grounded: bool | None


ROUTER_PROMPT = "You route messages for FinMate, an Indian personal-finance app. Use the conversation for context on follow-ups."

_RULES = """Today is {today}. The last complete month is {last_month} (use YYYY-MM for months).
Rules:
- Every number about the user must come from a tool result. Never calculate, estimate or invent figures yourself; quote the tool output.
- If the data is missing or a tool returns an error, say so plainly.
- Format money in rupees with Indian grouping (₹1,29,49,290).
- SIPs and other investments are savings, not expenses; transfers between the user's own accounts are ignored.
- Never recommend specific stocks or funds. Never promise returns.
- Be concise: 2-5 sentences, or a short list."""

EXPENSE_PROMPT = "You are FinMate's expense analyst. You answer questions about the user's income, spending and savings using the tools.\n" + _RULES
GOAL_PROMPT = ("You are FinMate's goal planner. Use plan_goal_scenario for projections (it applies overrides to the "
               "saved goal; percentages are numbers like 10 for 10%). State the assumptions used, and that projections "
               "are not guaranteed and exclude taxes, fees and volatility.\n" + _RULES)
GENERAL_PROMPT = ("You are FinMate's finance educator for Indian users. Explain concepts clearly in under 150 words, "
                  "with a small rupee example where it helps. You have no access to the user's data here: don't make "
                  "claims about their finances. Never recommend specific securities or promise returns.")


def _text(msg: AnyMessage) -> str:
    c = msg.content
    if isinstance(c, str):
        return c
    return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in c)


def _turn(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Messages since the latest user message."""
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return messages[i + 1:]
    return messages


def build_tool_agent(name: str, intent: str, llm: BaseChatModel | None, tools: list, prompt: str, store: Store):
    """A ReAct-style subgraph: agent ⇄ tools until the agent answers."""
    model = llm.bind_tools(tools) if llm else None

    def agent(state: MessagesState, config: RunnableConfig):
        if model is None:
            return {"messages": [offline.next_message(intent, state["messages"], store.today)]}
        system = SystemMessage(prompt.format(today=store.today.isoformat(),
                                             last_month=svc.last_full_month(store.today)))
        return {"messages": [_ask_model(model, [system, *map(_for_model, state["messages"])], config)]}

    g = StateGraph(MessagesState)
    g.add_node("agent", agent)
    # Tool errors go back to the model as messages so it can correct itself (retry & recovery).
    g.add_node("tools", ToolNode(tools, handle_tool_errors=True))
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    g.add_edge("tools", "agent")
    return g.compile(name=name)


def build_copilot(store: Store, llm: BaseChatModel | None = None,
                  checkpointer: BaseCheckpointSaver | None = None):
    tools = build_tools(store)
    expense_agent = build_tool_agent("expense_agent", "expense", llm, [tools[n] for n in EXPENSE_TOOLS],
                                     EXPENSE_PROMPT, store)
    goal_agent = build_tool_agent("goal_agent", "goal_planning", llm, [tools[n] for n in GOAL_TOOLS],
                                  GOAL_PROMPT, store)
    router = llm.with_structured_output(IntentDecision, method="function_calling") if llm else None

    def classify(state: CopilotState, config: RunnableConfig):
        text = _text(state["messages"][-1])
        if router is None or offline.classify(text) == "advice_request":
            # Stock-tip requests are caught by rule, never left to the model.
            intent = offline.classify(text, state.get("intent"))
        else:
            recent = [m for m in state["messages"] if isinstance(m, HumanMessage) or
                      (isinstance(m, AIMessage) and not m.tool_calls)][-6:]
            try:
                intent = router.invoke([SystemMessage(ROUTER_PROMPT), *recent], config).intent
            except Exception:
                log.exception("Router failed; using keyword rules")
                intent = offline.classify(text, state.get("intent"))
        return {"intent": intent, "tools_used": [], "grounded": None}

    def general(state: CopilotState, config: RunnableConfig):
        if llm is None:
            return {"messages": [AIMessage(offline.general_answer(_text(state["messages"][-1])))]}
        convo = [m for m in state["messages"] if isinstance(m, HumanMessage) or
                 (isinstance(m, AIMessage) and not m.tool_calls)][-6:]
        return {"messages": [_ask_model(llm, [SystemMessage(GENERAL_PROMPT), *convo], config)]}

    def advice(state: CopilotState):
        return {"messages": [AIMessage(offline.ADVICE_ANSWER)]}

    def unsupported(state: CopilotState):
        return {"messages": [AIMessage(offline.UNSUPPORTED_ANSWER)]}

    def finalize(state: CopilotState):
        turn = _turn(state["messages"])
        used = [c["name"] for m in turn if isinstance(m, AIMessage) for c in m.tool_calls]
        errors = [m for m in turn if isinstance(m, ToolMessage) and m.status == "error"]
        final = next((m for m in reversed(turn) if isinstance(m, AIMessage) and not m.tool_calls), None)
        update: dict = {"tools_used": used}
        if state.get("intent") not in DATA_INTENTS:
            update["grounded"] = None          # no claims about the user's data
            return update
        ok_results = len([m for m in turn if isinstance(m, ToolMessage)]) - len(errors)
        grounded = bool(used) and ok_results > 0
        update["grounded"] = grounded
        if final is not None:
            text = _text(final)
            if text == MODEL_ERROR_ANSWER:
                pass
            elif not grounded:
                text = UNGROUNDED_ANSWER
            elif state["intent"] == "goal_planning" and "not guaranteed" not in text.lower():
                text += "\n\n_Projections are based on assumptions and are not guaranteed._"
            if text != _text(final):
                update["messages"] = [AIMessage(content=text, id=final.id)]  # replaces in place
        return update

    g = StateGraph(CopilotState)
    g.add_node("classify", classify)
    g.add_node("expense", expense_agent)
    g.add_node("goal_planning", goal_agent)
    g.add_node("general", general)
    g.add_node("advice_request", advice)
    g.add_node("unsupported", unsupported)
    g.add_node("finalize", finalize)
    g.add_edge(START, "classify")
    g.add_conditional_edges("classify", lambda s: s["intent"],
                            ["expense", "goal_planning", "general", "advice_request", "unsupported"])
    for n in ("expense", "goal_planning", "general", "advice_request", "unsupported"):
        g.add_edge(n, "finalize")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)


GROQ_BASE_URL = "https://api.groq.com/openai/v1"


def get_llm() -> BaseChatModel | None:
    """Groq if GROQ_API_KEY is set, else OpenAI if OPENAI_API_KEY is set, else None (offline mode)."""
    groq_key, openai_key = os.getenv("GROQ_API_KEY"), os.getenv("OPENAI_API_KEY")
    if not (groq_key or openai_key):
        return None
    from langchain_openai import ChatOpenAI
    provider: dict = (
        # gpt-oss spends some of max_tokens on reasoning, so it gets more headroom.
        {"api_key": groq_key, "base_url": GROQ_BASE_URL, "model": "openai/gpt-oss-120b", "max_tokens": 2000}
        if groq_key else {"model": "gpt-4.1-mini", "max_tokens": 800}
    )
    provider["model"] = os.getenv("FINMATE_MODEL") or provider["model"]
    provider["max_tokens"] = int(os.getenv("FINMATE_MAX_TOKENS") or provider["max_tokens"])
    return ChatOpenAI(temperature=0, timeout=30, max_retries=2, **provider)


def answer_from_state(values: dict) -> dict:
    final = next((m for m in reversed(values["messages"]) if isinstance(m, AIMessage) and not m.tool_calls), None)
    return {
        "answer": _text(final) if final else "",
        "intent": values.get("intent"),
        "tools_used": values.get("tools_used", []),
        "grounded": values.get("grounded"),
    }
