"""FinMate AI deterministic financial calculation engine.

The LLM never does arithmetic. Every number shown to a user comes from a
function in this module, and the AI layer only explains the results.

Conventions (kept explicit so the copilot can state its assumptions):
  * Money is ``Decimal``; results are rounded to paise with ROUND_HALF_UP.
  * Rates are annual decimals (0.10 == 10%).
  * Investment growth compounds monthly at ``annual_rate / 12`` (the
    nominal convention most Indian SIP calculators use).
  * Inflation compounds annually.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Iterable, Literal, Sequence

PAISE = Decimal("0.01")
Number = Decimal | int | float | str


def D(value: Number) -> Decimal:
    """Convert to Decimal without float noise (floats go through str)."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        return Decimal(str(value))
    return Decimal(value)


def money(value: Number) -> Decimal:
    return D(value).quantize(PAISE, rounding=ROUND_HALF_UP)


def _check_non_negative(**kwargs: Number) -> None:
    for name, v in kwargs.items():
        if D(v) < 0:
            raise ValueError(f"{name} must be non-negative, got {v}")


# --------------------------------------------------------------------------
# Core metrics
# --------------------------------------------------------------------------

def net_worth(assets: Iterable[Number], liabilities: Iterable[Number]) -> Decimal:
    return money(sum((D(a) for a in assets), Decimal(0)) - sum((D(l) for l in liabilities), Decimal(0)))


def savings_rate(income: Number, expenses: Number) -> Decimal | None:
    """Percentage of income saved, or None when there is no income to divide by."""
    income, expenses = D(income), D(expenses)
    if income <= 0:
        return None
    return ((income - expenses) / income * 100).quantize(PAISE, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------
# Growth and planning
# --------------------------------------------------------------------------

def monthly_rate(annual_rate: Number) -> Decimal:
    return D(annual_rate) / 12


def sip_future_value(
    monthly_amount: Number,
    annual_rate: Number,
    months: int,
    timing: Literal["end", "begin"] = "end",
) -> Decimal:
    """FV = P * ((1+r)^n - 1) / r, times (1+r) for start-of-month SIPs."""
    _check_non_negative(monthly_amount=monthly_amount, months=months)
    p, r = D(monthly_amount), monthly_rate(annual_rate)
    if r == 0:
        fv = p * months
    else:
        fv = p * (((1 + r) ** months - 1) / r)
        if timing == "begin":
            fv *= 1 + r
    return money(fv)


def lumpsum_future_value(principal: Number, annual_rate: Number, months: int) -> Decimal:
    _check_non_negative(principal=principal, months=months)
    return money(D(principal) * (1 + monthly_rate(annual_rate)) ** months)


def inflate(current_cost: Number, annual_inflation: Number, years: Number) -> Decimal:
    """Future cost = C * (1 + i)^t, compounded annually."""
    _check_non_negative(current_cost=current_cost, years=years)
    return money(D(current_cost) * (1 + D(annual_inflation)) ** D(years))


def required_monthly_sip(
    target: Number,
    annual_rate: Number,
    months: int,
    current_savings: Number = 0,
    timing: Literal["end", "begin"] = "end",
) -> Decimal:
    """Monthly SIP needed so SIP corpus + grown current savings reaches target."""
    if months <= 0:
        raise ValueError("months must be positive")
    remaining = D(target) - lumpsum_future_value(current_savings, annual_rate, months)
    if remaining <= 0:
        return money(0)
    r = monthly_rate(annual_rate)
    if r == 0:
        return money(remaining / months)
    factor = ((1 + r) ** months - 1) / r
    if timing == "begin":
        factor *= 1 + r
    # Round up to the next paisa so the plan never falls short by rounding.
    sip = remaining / factor
    rounded = money(sip)
    return rounded if rounded >= sip else rounded + PAISE


@dataclass(frozen=True)
class GoalAssumptions:
    current_cost: Decimal
    years: int
    monthly_investment: Decimal
    current_savings: Decimal
    annual_return: Decimal
    annual_inflation: Decimal
    sip_timing: str = "end"


@dataclass(frozen=True)
class GoalPlan:
    assumptions: GoalAssumptions
    future_cost: Decimal
    sip_corpus: Decimal
    savings_corpus: Decimal
    projected_corpus: Decimal
    funding_gap: Decimal          # 0 when on track
    surplus: Decimal              # 0 when short
    required_monthly_sip: Decimal
    on_track: bool
    disclaimer: str = field(
        default="Projection based on stated assumptions. Returns are not guaranteed; "
        "taxes, fees and market volatility are excluded."
    )


def plan_goal(
    current_cost: Number,
    years: int,
    monthly_investment: Number,
    annual_return: Number,
    annual_inflation: Number,
    current_savings: Number = 0,
    sip_timing: Literal["end", "begin"] = "end",
) -> GoalPlan:
    if years <= 0:
        raise ValueError("years must be positive")
    months = years * 12
    future_cost = inflate(current_cost, annual_inflation, years)
    sip_corpus = sip_future_value(monthly_investment, annual_return, months, sip_timing)
    savings_corpus = lumpsum_future_value(current_savings, annual_return, months)
    projected = sip_corpus + savings_corpus
    diff = future_cost - projected
    return GoalPlan(
        assumptions=GoalAssumptions(
            D(current_cost), years, D(monthly_investment), D(current_savings),
            D(annual_return), D(annual_inflation), sip_timing,
        ),
        future_cost=future_cost,
        sip_corpus=sip_corpus,
        savings_corpus=savings_corpus,
        projected_corpus=projected,
        funding_gap=max(diff, Decimal("0.00")),
        surplus=max(-diff, Decimal("0.00")),
        required_monthly_sip=required_monthly_sip(
            future_cost, annual_return, months, current_savings, sip_timing
        ),
        on_track=diff <= 0,
    )


def goal_projection(
    current_cost: Number,
    years: int,
    monthly_investment: Number,
    annual_return: Number,
    annual_inflation: Number,
    current_savings: Number = 0,
    sip_timing: Literal["end", "begin"] = "end",
) -> list[dict]:
    """Year-by-year projected corpus against the inflating target, for charts."""
    return [
        {
            "year": y,
            "projected_corpus": sip_future_value(monthly_investment, annual_return, 12 * y, sip_timing)
            + lumpsum_future_value(current_savings, annual_return, 12 * y),
            "target_cost": inflate(current_cost, annual_inflation, y),
        }
        for y in range(years + 1)
    ]


# --------------------------------------------------------------------------
# XIRR
# --------------------------------------------------------------------------

def xirr(cashflows: Sequence[tuple[date, Number]], tol: float = 1e-10) -> Decimal:
    """Annualised IRR for irregular cashflows (investments negative, value positive).

    Solved by bisection: slower than Newton but cannot diverge, which matters
    more than speed for a number we show to users.
    """
    if len(cashflows) < 2:
        raise ValueError("need at least two cashflows")
    amounts = [float(D(a)) for _, a in cashflows]
    if not (any(a < 0 for a in amounts) and any(a > 0 for a in amounts)):
        raise ValueError("cashflows need at least one negative and one positive amount")
    t0 = min(d for d, _ in cashflows)
    years = [(d - t0).days / 365.0 for d, _ in cashflows]

    def npv(rate: float) -> float:
        return sum(a / (1 + rate) ** t for a, t in zip(amounts, years))

    lo, hi = -0.9999, 10.0
    f_lo, f_hi = npv(lo), npv(hi)
    while f_lo * f_hi > 0 and hi < 1e6:
        hi *= 2
        f_hi = npv(hi)
    if f_lo * f_hi > 0:
        raise ValueError("XIRR did not converge for these cashflows")
    for _ in range(300):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < tol or (hi - lo) < tol:
            break
        if f_lo * f_mid < 0:
            hi = mid
        else:
            lo, f_lo = mid, f_mid
    return Decimal(str(mid)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------
# Transaction accounting
# --------------------------------------------------------------------------

class TxnKind(str, Enum):
    INCOME = "income"
    EXPENSE = "expense"
    INVESTMENT = "investment"   # SIPs, stock buys: savings, not consumption
    TRANSFER = "transfer"       # between own accounts: ignored
    REFUND = "refund"           # reduces expenses, is not income


@dataclass(frozen=True)
class Txn:
    on: date
    amount: Decimal            # always positive; kind carries the direction
    kind: TxnKind
    category: str = "Uncategorised"


@dataclass(frozen=True)
class PeriodSummary:
    income: Decimal
    expenses: Decimal
    invested: Decimal
    savings: Decimal           # income - expenses (investments are part of savings)
    savings_rate: Decimal | None
    by_category: dict[str, Decimal]


def summarise(txns: Iterable[Txn]) -> PeriodSummary:
    income = expenses = invested = Decimal(0)
    by_cat: dict[str, Decimal] = {}
    for t in txns:
        amt = D(t.amount)
        if amt < 0:
            raise ValueError("Txn.amount must be positive; use kind for direction")
        if t.kind is TxnKind.INCOME:
            income += amt
        elif t.kind is TxnKind.EXPENSE:
            expenses += amt
            by_cat[t.category] = by_cat.get(t.category, Decimal(0)) + amt
        elif t.kind is TxnKind.REFUND:
            expenses -= amt
            by_cat[t.category] = by_cat.get(t.category, Decimal(0)) - amt
        elif t.kind is TxnKind.INVESTMENT:
            invested += amt
        # TRANSFER: deliberately not counted
    return PeriodSummary(
        income=money(income),
        expenses=money(expenses),
        invested=money(invested),
        savings=money(income - expenses),
        savings_rate=savings_rate(income, expenses),
        by_category={k: money(v) for k, v in sorted(by_cat.items())},
    )


@dataclass(frozen=True)
class CategoryChange:
    category: str
    before: Decimal
    after: Decimal
    change: Decimal
    pct_change: Decimal | None  # None when the category was new


@dataclass(frozen=True)
class PeriodComparison:
    total_before: Decimal
    total_after: Decimal
    total_change: Decimal
    changes: list[CategoryChange]
    largest_increase: CategoryChange | None
    largest_decrease: CategoryChange | None


def compare_periods(before: PeriodSummary, after: PeriodSummary) -> PeriodComparison:
    cats = sorted(set(before.by_category) | set(after.by_category))
    changes = []
    for c in cats:
        b, a = before.by_category.get(c, Decimal("0.00")), after.by_category.get(c, Decimal("0.00"))
        pct = None if b == 0 else ((a - b) / b * 100).quantize(PAISE, rounding=ROUND_HALF_UP)
        changes.append(CategoryChange(c, b, a, money(a - b), pct))
    ups = [c for c in changes if c.change > 0]
    downs = [c for c in changes if c.change < 0]
    return PeriodComparison(
        total_before=before.expenses,
        total_after=after.expenses,
        total_change=money(after.expenses - before.expenses),
        changes=changes,
        largest_increase=max(ups, key=lambda c: c.change, default=None),
        largest_decrease=min(downs, key=lambda c: c.change, default=None),
    )


# --------------------------------------------------------------------------
# Loans and step-up SIPs
# --------------------------------------------------------------------------

def loan_emi(principal: Number, annual_rate: Number, months: int) -> Decimal:
    """Reducing-balance EMI = P r (1+r)^n / ((1+r)^n - 1)."""
    _check_non_negative(principal=principal, annual_rate=annual_rate)
    if months <= 0:
        raise ValueError("months must be positive")
    p, r = D(principal), monthly_rate(annual_rate)
    if r == 0:
        return money(p / months)
    g = (1 + r) ** months
    return money(p * r * g / (g - 1))


def loan_schedule(principal: Number, annual_rate: Number, months: int, extra_monthly: Number = 0) -> dict:
    """Pay EMI plus any extra until cleared. Returns totals and the year-end balances."""
    _check_non_negative(extra_monthly=extra_monthly)
    emi = loan_emi(principal, annual_rate, months)
    r, balance = monthly_rate(annual_rate), D(principal)
    interest_total, n, balances = Decimal(0), 0, [money(balance)]
    while balance > 0 and n < months:
        n += 1
        interest = money(balance * r)
        pay = balance + interest if n == months else min(balance + interest, emi + D(extra_monthly))
        balance += interest - pay
        interest_total += interest
        if n % 12 == 0 or balance <= 0:
            balances.append(money(max(balance, Decimal(0))))
    return {"emi": emi, "months": n, "total_interest": money(interest_total),
            "total_paid": money(D(principal) + interest_total), "yearly_balance": balances}


def stepup_sip(monthly: Number, annual_rate: Number, years: int, step_up: Number = 0) -> list[dict]:
    """Year-end invested and value for an end-of-month SIP raised by `step_up` once a year."""
    _check_non_negative(monthly=monthly, years=years, step_up=step_up)
    amount, r = D(monthly), monthly_rate(annual_rate)
    value = invested = Decimal(0)
    rows = [{"year": 0, "invested": money(0), "value": money(0)}]
    for year in range(1, years + 1):
        for _ in range(12):
            value = value * (1 + r) + amount
            invested += amount
        rows.append({"year": year, "invested": money(invested), "value": money(value)})
        amount *= 1 + D(step_up)
    return rows
