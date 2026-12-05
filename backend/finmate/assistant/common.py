"""Building blocks shared by the interactive flows.

A flow returns a plain dict the UI renders generically: `fields` (questions and
adjustable assumptions) and `blocks` (cards, charts, tables). Every number is
computed here or in the engine; the browser only displays it.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from finmate import services as svc
from finmate.store import Store, month_key

EXPENSE_CATEGORIES = ["Food & Dining", "Groceries", "Rent", "Transport", "Shopping", "Bills",
                      "Subscriptions", "Entertainment", "Health", "Travel", "Education", "Other"]
inr = svc.inr


def field(name: str, label: str, type: str, **extra: Any) -> dict:
    """type: radio | checkbox | select | slider | date | currency | text"""
    return {"name": name, "label": label, "type": type, "required": True, **extra}


def opts(*values: str, **labelled: str) -> list[dict]:
    return [{"value": v, "label": v} for v in values] + [{"value": k, "label": v} for k, v in labelled.items()]


def num(values: dict, name: str, default: float | None = None, lo: float = 0, hi: float = 1e11) -> Decimal | None:
    raw = values.get(name)
    if raw is None or raw == "":
        return None if default is None else Decimal(str(default))
    try:
        d = Decimal(str(raw).replace(",", ""))
    except InvalidOperation:
        raise ValueError(f"{name} must be a number") from None
    if not d.is_finite() or not Decimal(str(lo)) <= d <= Decimal(str(hi)):
        raise ValueError(f"{name} must be between {lo:g} and {hi:g}")
    return d


def stat(label: str, value: str, basis: str = "actual", tone: str | None = None, note: str | None = None) -> dict:
    """basis: actual (from records) | assumption (you supplied) | projection (hypothetical)."""
    return {"label": label, "value": value, "basis": basis, "tone": tone, "note": note}


def stats(*items: dict) -> dict:
    return {"type": "stats", "items": list(items)}


def table(title: str, columns: list[str], rows: list[list[str]]) -> dict:
    return {"type": "table", "title": title, "columns": columns, "rows": rows}


def chart(title: str, kind: str, data: list[dict], series: list[str]) -> dict:
    """kind: line | bar | donut. Rows are {"x": label, <series>: number}."""
    clean = [{k: (float(v) if isinstance(v, Decimal) else v) for k, v in row.items()} for row in data]
    return {"type": "chart", "title": title, "kind": kind, "data": clean, "series": series}


def progress(title: str, items: list[tuple[str, Decimal, Decimal, str]]) -> dict:
    return {"type": "progress", "title": title, "items": [
        {"label": label, "pct": float(min(value / limit * 100, Decimal(999))) if limit else 0, "note": note}
        for label, value, limit, note in items]}


def insights(title: str, items: list[str]) -> dict:
    return {"type": "insights", "title": title, "items": items}


def notice(text: str, tone: str = "info") -> dict:
    return {"type": "notice", "tone": tone, "text": text}


def averages(store: Store, user_id: str) -> dict:
    """Mean of up to the last three full months that have records."""
    last = svc.last_full_month(store.today)
    rows = []
    for i in range(3):
        month = svc.shift_month(last, -i)
        summary, count = svc.month_summary(store, user_id, month)
        if count:
            rows.append((month, summary))
    n = len(rows)
    mean = lambda attr: (sum((getattr(s, attr) for _, s in rows), Decimal(0)) / n).quantize(Decimal("1")) if n else Decimal(0)
    income, expenses, invested = mean("income"), mean("expenses"), mean("invested")
    return {"months": n, "income": income, "expenses": expenses, "invested": invested,
            "surplus": income - expenses - invested}


def cash_available(store: Store, user_id: str) -> Decimal:
    return sum((a.value for a in store.assets(user_id) if a.category == "Cash"), Decimal(0))


def months_between(start: date, end: date) -> int:
    return max(0, (end.year - start.year) * 12 + end.month - start.month)


def months_to_save(gap: Decimal, monthly: Decimal) -> int | None:
    if gap <= 0:
        return 0
    return math.ceil(gap / monthly) if monthly > 0 else None


def this_month(store: Store) -> str:
    return month_key(store.today)
