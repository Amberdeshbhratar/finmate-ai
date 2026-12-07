"""Interactive assistant: understand the request, run a flow, save on confirm."""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from finmate import services as svc
from finmate.assistant import followup
from finmate.assistant.flows import FLOWS, _goal_args
from finmate.calc import TxnKind
from finmate.copilot import offline
from finmate.store import Store

__all__ = ["FLOWS", "detect", "resolve", "context", "run", "commit"]

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_CATEGORY_WORDS = {
    "Food & Dining": r"dinner|lunch|breakfast|food|restaurant|coffee|swiggy|zomato|dining|snacks?",
    "Groceries": r"grocer\w*|vegetables|bigbasket", "Rent": r"rent", "Transport": r"cab|taxi|uber|ola|metro|fuel|petrol|bus|auto",
    "Shopping": r"shopping|clothes|amazon|myntra", "Bills": r"bill|electricity|recharge|internet|broadband|water",
    "Subscriptions": r"netflix|spotify|subscription", "Entertainment": r"movie|concert|game",
    "Health": r"medicine|doctor|hospital|pharmacy|gym", "Travel": r"flight|hotel|trip|train", "Education": r"course|books?|fees",
}


def _amounts(text: str) -> list[float]:
    out = []
    for m in offline._AMT.finditer(text):
        value = float(Decimal(m.group(1).replace(",", "")) * offline._UNITS.get((m.group(2) or "").lower(), 1))
        after = text[m.end():m.end() + 12].lower()
        if re.match(r"\s*(people|persons?|travell?ers|days?)", after):
            continue
        out.append(value)
    return out


def _money(text: str) -> float | None:
    found = [a for a in _amounts(text) if a >= 100]
    return found[0] if found else None


def _years(t: str) -> int | None:
    m = re.search(r"\b(\d{1,2}|" + "|".join(_WORDS) + r")\s*(?:years?|yrs?)\b", t)
    return None if not m else _WORDS.get(m.group(1)) or int(m.group(1))


def _category(t: str) -> str | None:
    return next((c for c, words in _CATEGORY_WORDS.items() if re.search(rf"\b(?:{words})\b", t)), None)


def _txn_values(text: str, today: date) -> dict:
    t = text.lower()
    on, rest = None, text
    if "yesterday" in t:
        on = today - timedelta(days=1)
    elif m := re.search(r"\b(\d{4}-\d{2}-\d{2})\b", t):
        try:
            on, rest = date.fromisoformat(m.group(1)), text.replace(m.group(1), "")
        except ValueError:
            pass
    kind = ("income" if re.search(r"\b(received|salary|earned|income|credited)\b", t) else
            "investment" if re.search(r"\b(sip|invested|investment)\b", t) else
            "refund" if "refund" in t else "expense")
    category = ("Salary" if "salary" in t else "Investments" if kind == "investment" else
                None if kind == "income" else _category(t))
    desc = None
    if m := re.search(r"\b(?:for|on)\s+(?:my\s+|a\s+|the\s+)?([a-z][a-z &]{1,40}?)(?=\s+(?:yesterday|today|on|of)\b|[.,!?]|$)", t):
        desc = m.group(1).strip().capitalize()
    elif "salary" in t:
        desc = "Salary"
    found = _amounts(rest)
    # A date the user didn't give is prefilled with today and shown in the preview to be checked.
    return {"kind": kind, "amount": found[0] if found else None, "category": category,
            "on": (on or today).isoformat(), "description": desc}


def detect(text: str, today: date) -> tuple[str, dict] | None:
    """Keyword rules. Returns None when the LLM copilot should answer instead."""
    t = text.lower().strip()
    has = lambda pattern: re.search(pattern, t) is not None
    if offline._ADVICE.search(t) or (has(r"^(what is|what's|what are|explain|define|how does)\b") and not has(r"\bmy\b")):
        return None
    money, years = _money(text), _years(t)

    if has(r"summari[sz]e (my |the |this )?(plan|planning)|plan summary|(explain|show) my (plan|planning)"):
        return "plan", {}
    if has(r"\breport\b|annual (financial )?summary|(last|past) (six|6) months|savings? trends?"):
        period = "six" if has(r"six|\b6\b|trend") else "year" if has(r"annual|year") else "month"
        return "report", {"period": period}
    if has(r"\bemi\b|\bloan\b|down ?payment|loan tenure|how much interest"):
        rate = re.search(r"(\d+(?:\.\d+)?)\s*%", t)
        return "loan", {"price": money, "years": years, "rate_pct": float(rate.group(1)) if rate else None}
    if has(r"portfolio|holdings?|diversif|market (falls?|crash|drops?)|profit|allocation|my investments"):
        fall = re.search(r"(\d{1,2})\s*%", t)
        return "investments", {"fall_pct": int(fall.group(1)) if fall else 20}
    if has(r"\bsip\b|available for invest|return scenarios?|compare investments|invest(ing)? .*(monthly|every month|a month)") \
            and not has(r"target|corpus of|goal|retire|house") \
            and not (has(r"^what if i invest") and "sip" not in t and years is None):   # a follow-up about the last goal
        step = re.search(r"(\d{1,2})\s*%\s*(?:every|each|per|a)\s*year|by\s+(\d{1,2})\s*%", t)
        return "sip", {"monthly": money, "years": years, "approach": "stepup" if step or "step" in t else "fixed",
                       "step_pct": int(step.group(1) or step.group(2)) if step else 10,
                       "scenarios": ["low", "base", "high"], "low_pct": 8, "base_pct": 10, "high_pct": 12}

    trip = has(r"\btrip\b|\btravel|vacation|holiday")
    # "Can I buy a house in 10 years?" with no price is about the saved goal: the copilot answers it.
    if has(r"^can i\b") and money is None and has(r"house|home|flat|retire"):
        return None
    long_goal = has(r"retire|emergency fund|\bgoal\b|house|home|flat|education") or (years or 0) >= 2
    if long_goal and not trip and (has(r"\b(buy|save|saving|build|create|plan|goal|want|retire)") ):
        name = ("Retirement" if "retire" in t else "Emergency fund" if "emergency" in t else
                "Buy a house" if has(r"house|home|flat") else "Buy a car" if has(r"\bcar\b") else
                "Education" if "education" in t else None)
        emergency = name == "Emergency fund"
        return "create_goal", {"name": name, "target": money, "years": years or (1 if emergency else None),
                               "return_pct": 6 if emergency else 10, "inflation_pct": 0 if emergency else 6}
    if trip or has(r"\bafford\b|\bpurchase\b|\bbuy(ing)? (a|an|the|new)\b"):
        place = re.search(r"\b(?:a|to)\s+([A-Z][a-z]+)\s+(?:trip|vacation|holiday)|trip to ([A-Z][a-z]+)", text)
        thing = re.search(r"\b(?:buy|purchase)\s+(?:a|an|the)?\s*(?:new\s+)?([a-z]+)", t)
        item = next((g for g in place.groups() if g), None) if place else None
        when = svc.shift_month(f"{today:%Y-%m}", 1) + "-01" if "next month" in t else None
        return "purchase", {"type": "trip" if trip else "purchase",
                            "item": item or (None if trip else thing.group(1).capitalize() if thing else None),
                            "budget": money, "when": when, "reserve_months": 6}

    if has(r"\bbudget\b|divide my (monthly )?(salary|income)"):
        values: dict = {"method": "rule" if has(r"divide|50.?30") else "manual"}
        category = _category(t)
        if category and money:
            values[f"cat:{category}"] = money
        elif money:
            values.update(total=money, method="rule" if values["method"] == "rule" else "history")
        return "budget", values
    if has(r"^(please )?(add|record|log)\b|\bi (just )?(paid|spent|received|got|earned)\b") and not has(r"how much|\bgoal\b"):
        return "add_transaction", _txn_values(text, today)
    if has(r"financial health|saving enough|emergency (savings|fund)|net worth|on track"):
        return "health", {}
    if has(r"spend|spent|spending|expenses?|recurring|subscriptions|unusual|savings? opportunit|compare .*months?|reduce"):
        months = svc.resolve_months(text, today)
        values = {}
        if len(months) >= 2:
            values = {"compare_to": min(months[:2]), "month": max(months[:2])}
        elif months:
            values = {"month": months[0]}
        # A question about one category stays with the copilot, which can total it precisely.
        if _category(t) and not has(r"most|compare|recurring"):
            return None
        return "expenses", values
    return None


def resolve(store: Store, user_id: str, text: str, card: dict | None) -> tuple[str, dict, list[str]] | None:
    """Like detect, but reads the message against the card the user is working on.

    Returns (flow, values, what_changed).
    """
    found = detect(text, store.today)
    flow = (card or {}).get("flow")
    if flow not in FLOWS or offline._ADVICE.search(text.lower()):
        return None if found is None else (*found, [])
    current = {k: v for k, v in (card.get("values") or {}).items() if v is not None}
    to_goal = re.search(r"\b(?:make|save|turn|set)\b.*\b(?:this|it|that)\b.*\bgoal\b", text.lower())
    if to_goal and flow in ("purchase", "sip", "loan"):
        carried = {"name": current.get("item"), "target": current.get("budget") or current.get("price"),
                   "saved": current.get("saved"), "monthly": current.get("monthly"), "years": current.get("years"),
                   "return_pct": 10, "inflation_pct": 6}
        return "create_goal", {k: v for k, v in carried.items() if v not in (None, "")}, []
    if (found is None or found[0] != "plan") and not (found and followup.is_new_request(text)):
        fields = run(store, user_id, flow, current)["fields"]
        changed = followup.changes(flow, text, current, fields, store.today)
        if changed:
            labels = {f["name"]: f for f in fields}
            return flow, {**current, **changed}, [_describe(labels.get(k), k, v) for k, v in changed.items()]
    if found is None:
        return None
    if followup.refers_back(text):
        for name in ("monthly", "saved", "years"):
            if found[1].get(name) is None and current.get(name) not in (None, ""):
                found[1][name] = current[name]
    return (*found, [])


def _describe(field: dict | None, name: str, value) -> str:
    label = field["label"] if field else name
    options = {o["value"]: o["label"] for o in (field or {}).get("options", [])}
    if isinstance(value, list):
        shown = ", ".join(options.get(v, v) for v in value) or "none"
    elif value in options:
        shown = options[value]
    elif field and (field["type"] == "currency" or field.get("money")):
        shown = svc.inr(Decimal(str(value)))
    else:
        shown = f"{value:g}" if isinstance(value, float) else str(value)
    return f"{label}: {shown}"


def context(view: dict) -> str:
    """The card in words, kept in conversation memory so later answers can refer to it."""
    chosen = [_describe(f, f["name"], view["values"][f["name"]]) for f in view["fields"]
              if view["values"].get(f["name"]) not in (None, "", [])]
    results = [f"{s['label']}: {s['value']}" for b in view["blocks"] if b["type"] == "stats" for s in b["items"]]
    lines = [view["summary"], f"[{view['title']}]"]
    if chosen:
        lines.append("Selections: " + "; ".join(chosen))
    if results:
        lines.append("Results: " + "; ".join(results))
    return "\n".join(lines)


def run(store: Store, user_id: str, flow: str, values: dict) -> dict:
    if flow not in FLOWS:
        raise ValueError(f"Unknown request type {flow!r}")
    values = {k: v for k, v in values.items() if v is not None}
    result = FLOWS[flow](store, user_id, values)
    return {"flow": flow, "values": values, **result}


def commit(store: Store, user_id: str, flow: str, values: dict) -> str:
    """Save what the user confirmed. Everything is recomputed and validated here."""
    view = run(store, user_id, flow, values)
    if not view["ready"] or not view["confirm"]:
        raise ValueError("There is nothing complete to save yet")
    values = view["values"]
    if flow == "add_transaction":
        on = date.fromisoformat(values["on"])
        if on > store.today:
            raise ValueError("The date can't be in the future")
        txn = store.add_transaction(
            user_id, on=on, description=str(values["description"]), category=str(values["category"]),
            kind=TxnKind(values["kind"]), amount=Decimal(str(values["amount"])).quantize(Decimal("0.01")),
            source="assistant")
        return f"Saved: {svc.inr(txn.amount)} {txn.kind.value} on {txn.on:%d %b %Y}."
    if flow == "create_goal":
        goal = store.add_goal(user_id, name=str(values["name"])[:80], **_goal_args(values))
        return f"Saved goal “{goal.name}”. It now appears on your Goals page."
    if flow == "budget":
        limits = {k[:50]: Decimal(v) for k, v in view["confirm"]["values"].items()}
        store.set_budgets(user_id, limits)
        return f"Saved monthly limits for {len(limits)} categories."
    raise ValueError("This request type doesn't save anything")
