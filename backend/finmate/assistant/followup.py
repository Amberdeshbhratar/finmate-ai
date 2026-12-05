"""Follow-ups: apply the next message to the card the user is working on.

The browser sends the latest card's flow and current selections (radio buttons,
sliders, fields) with each message, so "make it 20,000" or "increase every year"
changes that card instead of starting from nothing.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from decimal import Decimal

from finmate import services as svc
from finmate.copilot import offline

# flow -> money field -> words that point at it
_MONEY = {
    "add_transaction": {"amount": r"amount"},
    "create_goal": {"monthly": r"monthly|a month|per month|every month|sip|contribut\w*", "saved": r"saved|already|have",
                    "target": r"target|cost|price|corpus|worth"},
    "purchase": {"monthly": r"monthly|a month|per month|every month|can save", "saved": r"saved|already|have",
                 "budget": r"budget|price|cost|worth", "commitments": r"commit\w*"},
    "sip": {"monthly": r"monthly|sip|invest\w*|a month"},
    "budget": {"total": r"total|budget|salary|income"},
    "loan": {"down": r"down ?payment|down", "extra": r"extra|prepay\w*|additional", "price": r"price|cost|loan|worth"},
}
_PRIMARY = {"add_transaction": "amount", "create_goal": "target", "purchase": "budget", "sip": "monthly",
            "budget": "total", "loan": "price"}
_PERCENT = {
    "create_goal": {"inflation_pct": r"inflation", "return_pct": r"return|interest|growth|"},
    "sip": {"step_pct": r"step|increas\w*|every year|yearly", "high_pct": r"optimistic", "low_pct": r"cautious",
            "base_pct": r"return|middle|"},
    "loan": {"rate_pct": r""},
    "investments": {"fall_pct": r""},
}
_OPTION_WORDS = {
    ("sip", "approach"): {"stepup": r"step.?up|increas\w* (?:it )?(?:every|each) year|yearly increase",
                          "fixed": r"same (?:sip|amount)|fixed"},
    ("sip", "scenarios"): {"low": r"cautious", "base": r"middle", "high": r"optimistic", "flat": r"no growth"},
    ("budget", "method"): {"rule": r"50\s*/\s*30\s*/\s*20|50 30 20", "history": r"past spending|history",
                           "manual": r"manual|i'?ll set"},
    ("report", "period"): {"six": r"(?:six|6) months", "year": r"this year|annual|yearly", "month": r"one month|monthly"},
}

_QUESTION = re.compile(r"^(?:how(?! about)|what(?! if| about)|why|when|which|who|is|are|do|does|did|explain|define|tell me)\b")
_NEW = re.compile(r"^(?:please )?(?:add (?:a|an|₹|rs|\d)|record|log|create|plan|analy[sz]e|generate|calculate|show|build|"
                  r"i want|i am planning|i'?m planning|can i|summari[sz]e)")
_REFERS = re.compile(r"\b(?:it|this|that|instead|same|these)\b")


def _money_changes(flow: str, t: str, fields: list[dict], values: dict) -> dict:
    keywords = _MONEY.get(flow)
    if not keywords:
        return {}
    out: dict = {}
    for m in offline._AMT.finditer(t):
        if re.match(r"\s*(?:people|persons?|travell?ers|days?)", t[m.end():]):
            continue
        amount = float(Decimal(m.group(1).replace(",", "")) * offline._UNITS.get((m.group(2) or "").lower(), 1))
        before, after = t[max(0, m.start() - 30):m.start()], t[m.end():m.end() + 20]
        best: tuple[int, str] | None = None
        for name, words in keywords.items():
            distances = [len(before) - k.end() for k in re.finditer(words, before)]
            distances += [k.start() for k in re.finditer(words, after)]
            if distances and (best is None or min(distances) < best[0]):
                best = (min(distances), name)
        name = best[1] if best else None
        if flow == "budget":                      # "food 8000" sets that category's limit
            for f in fields:
                if f["name"].startswith("cat:"):
                    category = f["name"][4:].lower()
                    if re.search(rf"\b(?:{re.escape(category.split(' ')[0])})\b", before + after):
                        name = f["name"]
        if name is None:
            missing = next((f["name"] for f in fields if f["required"] and values.get(f["name"]) in (None, "")
                            and (f["type"] == "currency" or f.get("money"))), None)
            name = missing or _PRIMARY[flow]
        out[name] = amount
    return out


def changes(flow: str, text: str, values: dict, fields: list[dict], today: date) -> dict:
    """What this message changes in the card. Empty means it isn't about the card."""
    t = text.lower().strip()
    if _QUESTION.search(t):
        return {}
    names = {f["name"] for f in fields}
    out: dict = {}

    iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", t)
    date_field = "on" if "on" in names else "when" if "when" in names else None
    if date_field:
        if iso:
            out[date_field] = iso.group(1)
        elif "yesterday" in t:
            out[date_field] = (today - timedelta(days=1)).isoformat()
        elif re.search(r"\btoday\b", t):
            out[date_field] = today.isoformat()
        elif "next month" in t:
            out[date_field] = svc.shift_month(f"{today:%Y-%m}", 1) + "-01"
        elif m := re.search(r"\b(?:in|after)\s+(\d{1,2})\s+months?\b", t):
            month = svc.shift_month(f"{today:%Y-%m}", int(m.group(1)))
            last_day = calendar.monthrange(int(month[:4]), int(month[5:]))[1]
            out[date_field] = f"{month}-{min(today.day, last_day):02d}"
    rest = t.replace(iso.group(1), " ") if iso else t

    if "years" in names and (m := re.search(r"\b(\d{1,2})\s*(?:years?|yrs?)\b", rest)):
        out["years"] = int(m.group(1))
    if "travellers" in names and (m := re.search(r"\b(\d{1,2})\s*(?:people|persons?|travell?ers)\b", rest)):
        out["travellers"] = int(m.group(1))

    for m in re.finditer(r"(\d{1,2}(?:\.\d+)?)\s*(?:%|percent)", rest):
        around = rest[max(0, m.start() - 30):m.end() + 15]
        for name, words in _PERCENT.get(flow, {}).items():
            if re.search(words, around):
                out[name] = float(m.group(1))
                if name == "step_pct":
                    out["approach"] = "stepup"
                break

    for f in fields:
        if f["type"] not in ("radio", "select", "checkbox"):
            continue
        words = _OPTION_WORDS.get((flow, f["name"])) or {
            o["value"]: rf"\b(?:{re.escape(o['label'].lower())}|{re.escape(str(o['value']).lower())})\b"
            for o in f.get("options", [])}
        hits = [value for value, pattern in words.items() if re.search(pattern, t)]
        # With the category chosen and the description still open, "team lunch" is the description.
        describing = values.get("category") and "description" in names and not values.get("description")
        if f["name"] == "category" and not hits and not describing:
            from finmate.assistant import _category   # avoid an import cycle at module load
            guess = _category(t)
            if guess and any(o["value"] == guess for o in f.get("options", [])):
                hits = [guess]
        if not hits:
            continue
        if f["type"] == "checkbox":
            current = list(values.get(f["name"]) or [])
            if re.search(r"\b(?:remove|without|drop|hide)\b", t):
                out[f["name"]] = [v for v in current if v not in hits]
            elif re.search(r"\b(?:add|also|include)\b", t):
                out[f["name"]] = current + [v for v in hits if v not in current]
            else:
                out[f["name"]] = hits
        else:
            out[f["name"]] = hits[0]

    # Percentages, years and head counts are not rupee amounts.
    money_text = re.sub(r"50\s*/\s*30\s*/\s*20|\b(?:in|after)\s+\d+\s+months?\b", " ", rest)
    slider = next((f for f in fields if f["required"] and values.get(f["name"]) in (None, "", [])
                   and f["type"] == "slider" and not f.get("money")), None)
    bare = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", money_text)
    if slider and bare:
        out[slider["name"]] = float(bare.group(1))
    else:
        out.update(_money_changes(flow, money_text, fields, values))

    # A short plain reply answers the first text question still open ("Goa", "new phone").
    if not out and len(t) <= 40 and "?" not in t and not _NEW.search(t):
        open_text = next((f["name"] for f in fields if f["type"] == "text" and f["required"]
                          and values.get(f["name"]) in (None, "")), None)
        if open_text and not re.fullmatch(r"(?:ok|okay|yes|no|thanks?|thank you|hi|hello)[.! ]*", t):
            out[open_text] = text.strip()
    return out


def is_new_request(text: str) -> bool:
    t = text.lower().strip()
    return _NEW.search(t) is not None and _REFERS.search(t) is None


def refers_back(text: str) -> bool:
    return _REFERS.search(text.lower()) is not None
