"""Business services shared by the REST API and the copilot tools."""
from __future__ import annotations

import calendar
import re
import statistics
from collections import defaultdict
from dataclasses import asdict, is_dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Any, Iterable

from pydantic import BaseModel

from finmate.calc import (
    D, PeriodComparison, PeriodSummary, TxnKind, compare_periods, net_worth,
    plan_goal, summarise,
)
from finmate.store import Goal, Store, Transaction, month_key

# ---------------------------------------------------------------------------
# Months
# ---------------------------------------------------------------------------

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name and name != "May"}
_MONTHS.update({k[:3]: v for k, v in _MONTHS.items()})
_MONTHS["sept"] = 9
_MONTH_WORDS = "|".join(sorted(_MONTHS, key=len, reverse=True))


def validate_month(month: str) -> str:
    if not isinstance(month, str) or not MONTH_RE.match(month):
        raise ValueError(f"month must be in YYYY-MM format, got {month!r}")
    return month


def shift_month(month: str, n: int) -> str:
    y, m = map(int, month.split("-"))
    idx = y * 12 + (m - 1) + n
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def month_label(month: str) -> str:
    y, m = map(int, month.split("-"))
    return f"{calendar.month_name[m]} {y}"


def last_full_month(today: date) -> str:
    return shift_month(month_key(today), -1)


def resolve_months(text: str, today: date) -> list[str]:
    """Months mentioned in free text, in order of appearance, as YYYY-MM.

    A month name without a year means its latest occurrence not after today.
    """
    t = text.lower()
    current = month_key(today)
    found: list[tuple[int, str]] = []
    for m in re.finditer(r"\b(\d{4})-(0[1-9]|1[0-2])\b", t):
        found.append((m.start(), m.group(0)))
    for m in re.finditer(r"\b(this|current|last|previous|past)\s+month\b", t):
        found.append((m.start(), current if m.group(1) in ("this", "current") else shift_month(current, -1)))
    for m in re.finditer(rf"\b({_MONTH_WORDS})\b(?:\s+(\d{{4}}))?", t):
        mo = _MONTHS[m.group(1)]
        year = int(m.group(2)) if m.group(2) else (today.year if mo <= today.month else today.year - 1)
        found.append((m.start(), f"{year:04d}-{mo:02d}"))
    for m in re.finditer(r"\bmay\s+(\d{4})\b", t):  # bare "may" is too ambiguous
        found.append((m.start(), f"{int(m.group(1)):04d}-05"))
    out: list[str] = []
    for _, month in sorted(found):
        if month not in out:
            out.append(month)
    return out


# ---------------------------------------------------------------------------
# Formatting & serialisation
# ---------------------------------------------------------------------------

def inr(value: Any, paise: bool = False) -> str:
    """Indian digit grouping: 12949290 -> ₹1,29,49,290."""
    q = D(value).quantize(Decimal("0.01") if paise else Decimal("1"), rounding=ROUND_HALF_UP)
    sign = "-" if q < 0 else ""
    whole, _, frac = str(abs(q)).partition(".")
    if len(whole) > 3:
        head, groups = whole[:-3], [whole[-3:]]
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups)
    return f"{sign}₹{whole}" + (f".{frac}" if paise else "")


def pct(value: Any) -> str:
    v = D(value)
    return f"{v.quantize(Decimal('1') if v == v.to_integral() else Decimal('0.1'), rounding=ROUND_HALF_UP)}%"


def jsonable(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, (date,)):
        return obj.isoformat()
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    if is_dataclass(obj) and not isinstance(obj, type):
        return jsonable(asdict(obj))
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsonable(v) for v in obj]
    return obj


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------

def month_summary(store: Store, user_id: str, month: str) -> tuple[PeriodSummary, int]:
    txns = store.transactions(user_id, month=validate_month(month))
    return summarise(t.to_engine() for t in txns), len(txns)


def cashflow(store: Store, user_id: str, months: int = 6) -> list[dict]:
    """Monthly income / expenses / invested / savings, oldest first.

    Ends at the current month once it has transactions (e.g. after an import), else the last full month.
    """
    current = month_key(store.today)
    end = current if store.transactions(user_id, month=current) else last_full_month(store.today)
    out = []
    for i in range(months - 1, -1, -1):
        m = shift_month(end, -i)
        s, count = month_summary(store, user_id, m)
        out.append({"month": m, "income": s.income, "expenses": s.expenses, "invested": s.invested,
                    "savings": s.savings, "transaction_count": count})
    return out


def compare_months(store: Store, user_id: str, earlier: str, later: str) -> PeriodComparison:
    a, _ = month_summary(store, user_id, earlier)
    b, _ = month_summary(store, user_id, later)
    return compare_periods(a, b)


def category_spending(store: Store, user_id: str, category: str, start: str, end: str) -> dict:
    """Net spend on categories whose name contains `category` (case-insensitive)."""
    validate_month(start), validate_month(end)
    if start > end:
        start, end = end, start
    needle = category.lower()
    per_month: dict[str, Decimal] = {}
    matched: set[str] = set()
    m = start
    while m <= end:
        total = Decimal(0)
        for t in store.transactions(user_id, month=m):
            if needle in t.category.lower() and t.kind in (TxnKind.EXPENSE, TxnKind.REFUND):
                matched.add(t.category)
                total += t.amount if t.kind is TxnKind.EXPENSE else -t.amount
        per_month[m] = total.quantize(Decimal("0.01"))
        m = shift_month(m, 1)
    return {
        "query": category, "matched_categories": sorted(matched),
        "start_month": start, "end_month": end,
        "total": sum(per_month.values(), Decimal("0.00")), "by_month": per_month,
    }


def find_recurring(txns: Iterable[Transaction], tolerance: Decimal = Decimal("0.05")) -> list[dict]:
    """Expenses with the same description in 2+ months and stable amounts."""
    groups: dict[str, list[Transaction]] = defaultdict(list)
    for t in txns:
        if t.kind is TxnKind.EXPENSE:
            key = re.sub(r"[\d\W_]+", " ", t.description.lower()).strip()
            groups[key].append(t)
    out = []
    for items in groups.values():
        months = sorted({month_key(t.on) for t in items})
        if len(months) < 2:
            continue
        amounts = [t.amount for t in items]
        median = Decimal(statistics.median(amounts))
        if median and (max(amounts) - min(amounts)) / median <= tolerance:
            out.append({
                "description": items[0].description, "category": items[0].category,
                "typical_amount": median.quantize(Decimal("0.01")), "months_seen": months,
            })
    return sorted(out, key=lambda r: r["typical_amount"], reverse=True)


def snapshot(store: Store, user_id: str) -> dict:
    assets, liabilities = store.assets(user_id), store.liabilities(user_id)
    last = last_full_month(store.today)
    summary, count = month_summary(store, user_id, last)
    return {
        "net_worth": net_worth([a.value for a in assets], [l.balance for l in liabilities]),
        "total_assets": sum((a.value for a in assets), Decimal(0)),
        "total_liabilities": sum((l.balance for l in liabilities), Decimal(0)),
        "assets": assets, "liabilities": liabilities,
        "last_full_month": last, "last_month_summary": summary,
        "last_month_transaction_count": count,
    }


def goal_plan(goal: Goal, **overrides: Any):
    p = {
        "current_cost": goal.current_cost, "years": goal.years,
        "monthly_investment": goal.monthly_investment, "current_savings": goal.current_savings,
        "annual_return": goal.annual_return, "annual_inflation": goal.annual_inflation,
    }
    p.update({k: v for k, v in overrides.items() if v is not None})
    return plan_goal(
        current_cost=p["current_cost"], years=int(p["years"]),
        monthly_investment=p["monthly_investment"], annual_return=p["annual_return"],
        annual_inflation=p["annual_inflation"], current_savings=p["current_savings"],
    )


def insights(store: Store, user_id: str) -> list[str]:
    """Data-backed observations only: nothing is said that the numbers don't show."""
    later = last_full_month(store.today)
    earlier = shift_month(later, -1)
    if not store.transactions(user_id, month=earlier) or not store.transactions(user_id, month=later):
        return []
    cmp = compare_months(store, user_id, earlier, later)
    notable = [
        c for c in cmp.changes
        if c.pct_change is not None and abs(c.pct_change) >= 10 and abs(c.change) >= 500
    ]
    notable.sort(key=lambda c: abs(c.change), reverse=True)
    lines = []
    for c in notable[:3]:
        verb = "rose" if c.change > 0 else "fell"
        lines.append(
            f"Your spending on {c.category} {verb} {pct(abs(c.pct_change))} "
            f"({inr(c.before)} → {inr(c.after)}) in {month_label(later)} compared with {month_label(earlier)}."
        )
    return lines


def dashboard(store: Store, user_id: str, month: str | None = None) -> dict:
    month = validate_month(month) if month else last_full_month(store.today)
    summary, count = month_summary(store, user_id, month)
    snap = snapshot(store, user_id)
    return {
        "profile": store.profile(user_id),
        "month": month,
        "summary": summary,
        "transaction_count": count,
        "net_worth": snap["net_worth"],
        "investment_value": sum(
            (a.value for a in snap["assets"] if a.category == "Investments"), Decimal(0)),
        "recent_transactions": store.transactions(user_id)[:5],
        "goals": [{"goal": g, "plan": goal_plan(g)} for g in store.goals(user_id)],
        "insights": insights(store, user_id),
    }
