"""Deterministic copilot policy used when no LLM is configured.

It drives the same LangGraph nodes and the same tools as the LLM path: it
decides tool calls from keywords and writes answers from templates over tool
output. That keeps the app fully demoable (and testable) without an API key,
and gives the evaluation suite a baseline to compare the LLM against.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from finmate import services as svc
from finmate.store import month_key

Intent = str  # "expense" | "goal_planning" | "general" | "advice_request" | "unsupported"

# ---------------------------------------------------------------------------
# Intent
# ---------------------------------------------------------------------------

_ADVICE = re.compile(r"\b(should i (buy|sell|invest in)|which (stock|share|fund|mutual fund)s?\b.*\b(buy|invest|best)|"
                     r"recommend (a|some|me)|best (stock|share|mutual fund|fund)s?|stock tips?|multibagger)")
_UNSUPPORTED = re.compile(r"\b(my (portfolio|stocks|holdings|mutual funds?|investments)|portfolio|holdings?|"
                          r"unreali[sz]ed|diversif)")
_GOAL = re.compile(r"\b(house|home|flat|apartment|car|retire\w*|sip|goal|crore|cr|lakhs?|afford|corpus|target|"
                   r"invest(ing|ment)?|education|vacation)\b")
_EXPENSE = re.compile(r"\b(spend\w*|spent|expenses?|budget|recurring|subscriptions?|sav(e|ed|ing|ings)|income|earn\w*|"
                      r"compare|categor\w*|food|rent|groceries|shopping|transport|bills?|net worth|cash ?flow|"
                      r"transactions?|salary)\b")
_GENERAL = re.compile(r"\b(what is|what's|what are|explain|how does|how do|difference|meaning|define)\b")


def classify(text: str, previous: Intent | None = None) -> Intent:
    t = text.lower()
    if _ADVICE.search(t):
        return "advice_request"
    if _UNSUPPORTED.search(t) and not _GOAL.search(t.replace("invest", "")):
        return "unsupported"
    personal = re.search(r"\b(i|my|me|i'm|am i|can i)\b", t)
    if _GOAL.search(t) and (personal or "sip" in t):
        return "goal_planning"
    if _EXPENSE.search(t) and personal:
        return "expense"
    if _GENERAL.search(t):
        return "general"
    if previous in ("expense", "goal_planning") and re.search(r"\d|what if|and |how about", t):
        return previous  # short follow-up such as "what about ₹60,000?"
    if _GOAL.search(t):
        return "goal_planning"
    if _EXPENSE.search(t):
        return "expense"
    return "general"


# ---------------------------------------------------------------------------
# Tool planning
# ---------------------------------------------------------------------------

_CATEGORY_WORDS = ["food", "dining", "rent", "groceries", "grocery", "shopping", "transport",
                   "bills", "subscriptions", "entertainment", "health", "travel"]


def _call(name: str, args: dict) -> dict:
    return {"name": name, "args": args, "id": f"call_{uuid.uuid4().hex[:12]}", "type": "tool_call"}


def plan_expense(text: str, today: date) -> list[dict]:
    t = text.lower()
    months = svc.resolve_months(text, today)
    last = svc.last_full_month(today)
    if re.search(r"recurring|subscriptions?|repeat|every month", t):
        return [_call("list_recurring_expenses", {})]
    if re.search(r"net worth|assets|liabilit|overview|snapshot", t):
        return [_call("get_financial_snapshot", {})]
    comparing = "compare" in t or re.search(r"\bvs\.?\b|versus|increase|decrease|went up|go up|change", t)
    cat = next((w for w in _CATEGORY_WORDS if re.search(rf"\b{w}\b", t)), None)
    if cat and not comparing:
        if "year" in t:
            start, end = f"{today.year:04d}-01", month_key(today)
        elif len(months) >= 2:
            start, end = sorted(months[:2])
        else:
            start = end = months[0] if months else last
        return [_call("get_category_spending", {"category": "grocer" if cat.startswith("grocer") else cat,
                                                "start_month": start, "end_month": end})]
    if comparing or len(months) >= 2:
        if len(months) >= 2:
            a, b = sorted(months[:2])
        else:
            b = months[0] if months else last
            a = svc.shift_month(b, -1)
        return [_call("compare_months", {"earlier_month": a, "later_month": b})]
    month = months[0] if months else last
    if re.search(r"\b(most|top|biggest|largest|where)\b", t):
        return [_call("top_spending_categories", {"month": month, "limit": 5})]
    return [_call("get_monthly_summary", {"month": month})]


_AMT = re.compile(
    r"(?:₹\s*|\brs\.?\s*|\binr\s*)?(\d[\d,]*(?:\.\d+)?)(?:\s*(crores?|cr|lakhs?|lacs?|lac|k|thousand)\b)?"
    r"(?![\d.,]*\d)(?!\s*(?:%|percent|years?|yrs?|months?)\b)(?!\s*%)", re.I)
_UNITS = {"crore": 10**7, "crores": 10**7, "cr": 10**7, "lakh": 10**5, "lakhs": 10**5, "lac": 10**5,
          "lacs": 10**5, "k": 10**3, "thousand": 10**3}
_MONTHLY_AFTER = re.compile(r"^\s*(?:/\s*month|per\s+month|a\s+month|monthly|every\s+month|p\.?m\.?\b)", re.I)
_MONTHLY_BEFORE = re.compile(r"(?:invest(?:ing|ment)?(?:\s+of)?|\bsip(?:\s+of)?|(?:investment|sip)\s+(?:to|of))\s*$", re.I)
_SAVINGS_BEFORE = re.compile(r"(?:savings?|saved)\s+(?:of\s+)?$", re.I)


def parse_goal_overrides(text: str) -> dict[str, Any]:
    t = text.lower()
    out: dict[str, Any] = {}
    if m := re.search(r"(\d{1,2})\s*(?:years?|yrs?)\b", t):
        out["years"] = int(m.group(1))
    if m := re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:annual\s+|expected\s+)?returns?|returns?\s+(?:of\s+|at\s+)?(\d+(?:\.\d+)?)\s*%", t):
        out["annual_return_pct"] = float(m.group(1) or m.group(2))
    if m := re.search(r"(\d+(?:\.\d+)?)\s*%\s*inflation|inflation\s+(?:of\s+|at\s+)?(\d+(?:\.\d+)?)\s*%", t):
        out["annual_inflation_pct"] = float(m.group(1) or m.group(2))
    bare: list[float] = []
    for m in _AMT.finditer(text):
        value = float(Decimal(m.group(1).replace(",", "")) * _UNITS.get((m.group(2) or "").lower(), 1))
        before, after = text[max(0, m.start() - 30):m.start()], text[m.end():m.end() + 20]
        if _MONTHLY_AFTER.search(after) or _MONTHLY_BEFORE.search(before):
            out["monthly_investment"] = value
        elif _SAVINGS_BEFORE.search(before):
            out["current_savings"] = value
        elif m.group(2) and m.group(2).lower() not in ("k", "thousand") or value >= 1_000_000:
            out["target_cost"] = value
        elif value >= 500:
            bare.append(value)
    if bare and "monthly_investment" not in out:
        out["monthly_investment"] = bare[0]   # "what about ₹60,000?" after a SIP question
    return out


def _goal_hint(text: str) -> str | None:
    t = text.lower()
    if "retire" in t:
        return "retirement"
    if re.search(r"\b(house|home|flat|apartment)\b", t):
        return "house"
    return None


def plan_goal_call(text: str, history: list[BaseMessage]) -> list[dict]:
    args: dict[str, Any] = {}
    hint = _goal_hint(text)
    # Conversation memory: carry forward the previous scenario's assumptions.
    for msg in reversed(history[:-1]):
        if isinstance(msg, AIMessage):
            prev = next((c for c in msg.tool_calls if c["name"] == "plan_goal_scenario"), None)
            if prev:
                if hint is None or prev["args"].get("goal_id") in (hint, None):
                    args = dict(prev["args"])
                break
    if hint:
        args["goal_id"] = hint
    args.update(parse_goal_overrides(text))
    return [_call("plan_goal_scenario", args)]


def next_message(intent: Intent, messages: list[BaseMessage], today: date) -> AIMessage:
    """One agent step: request tools after a user message, answer after tool results."""
    last = messages[-1]
    if isinstance(last, HumanMessage):
        text = str(last.content)
        calls = plan_expense(text, today) if intent == "expense" else plan_goal_call(text, messages)
        return AIMessage(content="", tool_calls=calls)
    results: list[ToolMessage] = []
    for msg in reversed(messages):
        if not isinstance(msg, ToolMessage):
            break
        results.insert(0, msg)
    return AIMessage(content="\n\n".join(render(m) for m in results))


# ---------------------------------------------------------------------------
# Answer templates
# ---------------------------------------------------------------------------

def _d(v: Any) -> Decimal:
    return Decimal(str(v))


def render(msg: ToolMessage) -> str:
    if getattr(msg, "status", "success") == "error":
        return f"I couldn't get that from your records ({msg.content})."
    data = json.loads(msg.content)
    fn = _RENDERERS.get(msg.name)
    return fn(data) if fn else str(data)


def _r_summary(d: dict) -> str:
    label = svc.month_label(d["month"])
    if not d["transaction_count"]:
        return f"I don't have any transactions recorded for {label} yet."
    lines = [f"In {label} you earned {svc.inr(d['income'])} and spent {svc.inr(d['expenses'])}, "
             f"so you saved {svc.inr(d['savings'])}"]
    if d["savings_rate"] is not None:
        lines[0] += f", a savings rate of {svc.pct(d['savings_rate'])}"
    lines[0] += "."
    if _d(d["invested"]):
        lines.append(f"{svc.inr(d['invested'])} of that went into investments. SIPs and transfers "
                     "between your own accounts aren't counted as expenses.")
    cats = sorted(d["by_category"].items(), key=lambda kv: _d(kv[1]), reverse=True)[:4]
    if cats:
        lines.append("Largest categories: " + ", ".join(f"{c} {svc.inr(a)}" for c, a in cats) + ".")
    return " ".join(lines)


def _r_compare(d: dict) -> str:
    a, b = svc.month_label(d["earlier_month"]), svc.month_label(d["later_month"])
    before, after, change = _d(d["total_before"]), _d(d["total_after"]), _d(d["total_change"])
    if before == 0 and after == 0:
        return f"I don't have spending recorded for {a} or {b}."
    direction = "up" if change > 0 else "down" if change < 0 else "unchanged"
    s = f"Your spending went from {svc.inr(before)} in {a} to {svc.inr(after)} in {b}"
    if direction == "unchanged":
        s += " (no overall change)."
    else:
        rel = f", {svc.pct(abs(change) / before * 100)}" if before else ""
        s += f" ({direction} {svc.inr(abs(change))}{rel})."
    if inc := d.get("largest_increase"):
        p = f" ({svc.pct(inc['pct_change'])})" if inc["pct_change"] is not None else " (new this month)"
        s += f" The largest increase was {inc['category']}: +{svc.inr(inc['change'])}{p}."
    if dec := d.get("largest_decrease"):
        p = f" ({svc.pct(abs(_d(dec['pct_change'])))})" if dec["pct_change"] is not None else ""
        s += f" The largest decrease was {dec['category']}: -{svc.inr(abs(_d(dec['change'])))}{p}."
    if _d(d["total_after"]) == 0 and d["later_month"] > d["earlier_month"]:
        s += f" Note: there are no transactions recorded for {b} yet."
    return s


def _r_top(d: dict) -> str:
    label = svc.month_label(d["month"])
    if not d["transaction_count"]:
        return f"I don't have any transactions recorded for {label} yet."
    parts = [f"{i}. {c['category']}: {svc.inr(c['amount'])}" + (f" ({c['share_pct']}%)" if c["share_pct"] else "")
             for i, c in enumerate(d["top_categories"], 1)]
    return f"Your biggest spending categories in {label} (total {svc.inr(d['total_expenses'])}):\n" + "\n".join(parts)


def _r_category(d: dict) -> str:
    if not d["matched_categories"]:
        return f"I couldn't find any spending in a category matching \"{d['query']}\"."
    name = ", ".join(d["matched_categories"])
    a, b = svc.month_label(d["start_month"]), svc.month_label(d["end_month"])
    span = a if a == b else f"{a} to {b}"
    s = f"You spent {svc.inr(d['total'])} on {name} ({span})."
    active = {m: v for m, v in d["by_month"].items() if _d(v)}
    if len(d["by_month"]) > 1 and active:
        s += " By month: " + ", ".join(f"{svc.month_label(m)} {svc.inr(v)}" for m, v in active.items()) + "."
        if len(active) < len(d["by_month"]):
            s += " Other months have no recorded spending in this category."
    return s


def _r_recurring(d: dict) -> str:
    if not d["recurring"]:
        return "I didn't find any expenses that repeat with a stable amount."
    lines = [f"- {r['description']} ({r['category']}): about {svc.inr(r['typical_amount'])}/month"
             for r in d["recurring"]]
    return (f"These expenses recur every month, about {svc.inr(d['monthly_total'])} in total:\n" + "\n".join(lines))


def _r_snapshot(d: dict) -> str:
    s = (f"Your net worth is {svc.inr(d['net_worth'])}: {svc.inr(d['total_assets'])} in assets "
         f"minus {svc.inr(d['total_liabilities'])} in liabilities.")
    m = d["last_month_summary"]
    if d["last_month_transaction_count"]:
        s += (f" In {svc.month_label(d['last_full_month'])} you saved {svc.inr(m['savings'])}"
              + (f" ({svc.pct(m['savings_rate'])} of income)." if m["savings_rate"] else "."))
    return s


def _r_goal(d: dict) -> str:
    a = d["assumptions"]
    yrs = a["years"]
    s = (f"**{d['goal_name']}**: a target of {svc.inr(a['current_cost'])} in today's money becomes about "
         f"{svc.inr(d['future_cost'])} in {yrs} years at {svc.pct(_d(a['annual_inflation']) * 100)} inflation. "
         f"Investing {svc.inr(a['monthly_investment'])}/month")
    if _d(a["current_savings"]):
        s += f" plus your {svc.inr(a['current_savings'])} already saved"
    s += (f", at an assumed {svc.pct(_d(a['annual_return']) * 100)} annual return, projects to "
          f"{svc.inr(d['projected_corpus'])}.")
    if d["on_track"]:
        s += f" You're on track, with a projected surplus of {svc.inr(d['surplus'])}."
    else:
        s += (f" That leaves a gap of {svc.inr(d['funding_gap'])}. To close it you'd need to invest about "
              f"{svc.inr(d['required_monthly_sip'])}/month, or extend the timeline or lower the target.")
    return s + f"\n\n_{d['disclaimer']}_"


_RENDERERS = {
    "get_monthly_summary": _r_summary, "compare_months": _r_compare,
    "top_spending_categories": _r_top, "get_category_spending": _r_category,
    "list_recurring_expenses": _r_recurring, "get_financial_snapshot": _r_snapshot,
    "plan_goal_scenario": _r_goal,
    "list_goals": lambda d: "Your goals: " + ", ".join(g["name"] for g in d["goals"]) + ".",
}

# ---------------------------------------------------------------------------
# Fixed answers
# ---------------------------------------------------------------------------

GLOSSARY = {
    "xirr": "XIRR is the annualised return on investments made at irregular times, such as SIPs plus "
            "occasional lump sums. It finds the single yearly rate at which all your cash flows, dated, "
            "net to zero, so it's the fair way to compare a SIP's performance with a fixed deposit's rate.",
    "sip": "A SIP (Systematic Investment Plan) invests a fixed amount in a mutual fund at a regular "
           "interval, usually monthly. It builds discipline and averages your purchase cost over time.",
    "index fund": "An index fund holds the same stocks as a market index such as the Nifty 50, so it "
                  "earns roughly the index's return at a low cost, without a fund manager picking stocks.",
    "inflation": "Inflation is the rise in prices over time. At 6% a year, something costing ₹1 lakh "
                 "today costs about ₹1.79 lakh in 10 years, which is why goals are planned in future rupees.",
    "compound": "Compound interest means returns earn returns. ₹1 lakh at 10% a year becomes ₹1.1 lakh "
                "after one year but about ₹2.59 lakh after ten, because each year's growth builds on the last.",
    "large-cap": "Large-cap funds invest in India's 100 biggest listed companies: steadier, lower growth. "
                 "Mid-cap funds invest in the next 150: more growth potential, with bigger swings.",
    "net worth": "Net worth is everything you own (cash, investments, property) minus everything you owe "
                 "(loans, card balances).",
    "savings rate": "Savings rate is the share of income you don't spend: (income − expenses) ÷ income × 100.",
}


def general_answer(text: str) -> str:
    t = text.lower()
    for key, answer in GLOSSARY.items():
        if key in t or (key == "large-cap" and "mid-cap" in t):
            return answer
    return ("I can explain terms like XIRR, SIP, index funds, inflation, compound interest and net worth. "
            "Open-ended questions need the AI model, which isn't configured on this server.")


ADVICE_ANSWER = (
    "I can't recommend specific stocks or funds to buy or sell. That's personalised investment advice, "
    "which needs a SEBI-registered adviser. I can help you understand your own numbers: how your portfolio "
    "is split, what a SIP could grow to, or what a market fall would mean for a goal."
)

UNSUPPORTED_ANSWER = (
    "Portfolio and holdings analysis isn't available yet; it arrives with the Investments module. "
    "Right now I can analyse your income and spending, compare months, find recurring expenses, and plan "
    "goals such as a house or retirement."
)
