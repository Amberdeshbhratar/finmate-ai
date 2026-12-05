"""Copilot tools: the only way the AI can see numbers.

The user id is read from the run config that the API sets after
authentication. It is not a tool argument, so the model cannot ask for
another user's data. Every tool returns JSON produced by the deterministic
engine; the model is told to quote, not compute.
"""
from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool

from finmate import services as svc
from finmate.store import Store


def user_id_from(config: RunnableConfig | None) -> str:
    uid = ((config or {}).get("configurable") or {}).get("user_id")
    if not uid:
        raise PermissionError("No authenticated user in context.")
    return uid


def _out(obj: Any) -> str:
    return json.dumps(svc.jsonable(obj), ensure_ascii=False)


def _pct_to_decimal(name: str, value: float | None, lo: float, hi: float) -> Decimal | None:
    if value is None:
        return None
    if not lo <= value <= hi:
        raise ValueError(f"{name} must be between {lo} and {hi} (percent), got {value}")
    return Decimal(str(value)) / 100


def _number(name: str, value: float | str | None) -> float | None:
    if value is None or (isinstance(value, str) and value.strip().lower() in ("", "null", "none")):
        return None
    try:
        return float(str(value).replace(",", "").replace("₹", "").replace("%", "").strip())
    except ValueError:
        raise ValueError(f"{name} must be a plain number, got {value!r}") from None


def build_tools(store: Store) -> dict[str, BaseTool]:

    @tool
    def get_monthly_summary(month: str, config: RunnableConfig) -> str:
        """Income, expenses, amount invested, savings, savings rate and spending by
        category for one month (YYYY-MM). Investments (SIPs) and transfers between the
        user's own accounts are NOT counted as expenses; refunds reduce expenses."""
        uid = user_id_from(config)
        summary, count = svc.month_summary(store, uid, month)
        return _out({"month": month, "transaction_count": count, **svc.jsonable(summary)})

    @tool
    def compare_months(earlier_month: str, later_month: str, config: RunnableConfig) -> str:
        """Compare spending between two months (YYYY-MM): totals, per-category change
        in rupees and percent, largest increase and largest decrease."""
        uid = user_id_from(config)
        svc.validate_month(earlier_month), svc.validate_month(later_month)
        cmp = svc.compare_months(store, uid, earlier_month, later_month)
        return _out({"earlier_month": earlier_month, "later_month": later_month, **svc.jsonable(cmp)})

    @tool
    def top_spending_categories(month: str, config: RunnableConfig, limit: int = 5) -> str:
        """The categories with the highest net spending in a month (YYYY-MM)."""
        uid = user_id_from(config)
        summary, count = svc.month_summary(store, uid, month)
        top = sorted(summary.by_category.items(), key=lambda kv: kv[1], reverse=True)[: max(1, min(limit, 20))]
        return _out({
            "month": month, "transaction_count": count, "total_expenses": summary.expenses,
            "top_categories": [
                {"category": c, "amount": a,
                 "share_pct": (a / summary.expenses * 100).quantize(Decimal("0.1")) if summary.expenses else None}
                for c, a in top
            ],
        })

    @tool
    def get_category_spending(category: str, start_month: str, end_month: str, config: RunnableConfig) -> str:
        """Net spending on a category (case-insensitive partial match, e.g. 'food'
        matches 'Food & Dining') for each month from start_month to end_month (YYYY-MM)."""
        return _out(svc.category_spending(store, user_id_from(config), category, start_month, end_month))

    @tool
    def list_recurring_expenses(config: RunnableConfig) -> str:
        """Expenses that repeat across months with a stable amount (rent, bills,
        subscriptions), with the typical monthly amount and their monthly total."""
        items = svc.find_recurring(store.transactions(user_id_from(config)))
        return _out({"recurring": items, "monthly_total": sum((i["typical_amount"] for i in items), Decimal(0))})

    @tool
    def get_financial_snapshot(config: RunnableConfig) -> str:
        """Net worth, assets, liabilities and the last full month's income/expense summary."""
        return _out(svc.snapshot(store, user_id_from(config)))

    @tool
    def list_goals(config: RunnableConfig) -> str:
        """The user's saved financial goals and their stored assumptions."""
        return _out({"goals": store.goals(user_id_from(config))})

    @tool
    def plan_goal_scenario(
        config: RunnableConfig,
        goal_id: str | None = None,
        target_cost: float | str | None = None,
        years: int | str | None = None,
        monthly_investment: float | str | None = None,
        annual_return_pct: float | str | None = None,
        annual_inflation_pct: float | str | None = None,
        current_savings: float | str | None = None,
    ) -> str:
        """Project a financial goal. Starts from the saved goal (goal_id such as 'house'
        or 'retirement'; defaults to the first goal) and applies any overrides given.
        target_cost is in today's money and is inflated to the target year.
        Percentages are numbers: 10 means 10%. Returns the future cost, projected
        corpus, funding gap or surplus, and the monthly SIP required to close the gap."""
        uid = user_id_from(config)
        # Some models send numbers as text ("60000"), so accept both.
        target_cost, monthly_investment, current_savings = (
            _number("target_cost", target_cost), _number("monthly_investment", monthly_investment),
            _number("current_savings", current_savings))
        annual_return_pct = _number("annual_return_pct", annual_return_pct)
        annual_inflation_pct = _number("annual_inflation_pct", annual_inflation_pct)
        years = None if _number("years", years) is None else int(_number("years", years))
        goal = store.find_goal(uid, goal_id)
        if goal is None:
            raise ValueError(f"No saved goal matches {goal_id!r}. Call list_goals to see the user's goals.")
        if years is not None and not 1 <= years <= 60:
            raise ValueError("years must be between 1 and 60")
        for name, v in (("target_cost", target_cost), ("monthly_investment", monthly_investment),
                        ("current_savings", current_savings)):
            if v is not None and v < 0:
                raise ValueError(f"{name} must be non-negative")
        overrides = {
            "current_cost": None if target_cost is None else Decimal(str(target_cost)),
            "years": years,
            "monthly_investment": None if monthly_investment is None else Decimal(str(monthly_investment)),
            "annual_return": _pct_to_decimal("annual_return_pct", annual_return_pct, -50, 50),
            "annual_inflation": _pct_to_decimal("annual_inflation_pct", annual_inflation_pct, 0, 30),
            "current_savings": None if current_savings is None else Decimal(str(current_savings)),
        }
        plan = svc.goal_plan(goal, **overrides)
        return _out({
            "goal_id": goal.id, "goal_name": goal.name,
            "overrides_applied": {k: v for k, v in overrides.items() if v is not None},
            **svc.jsonable(plan),
        })

    tools = [get_monthly_summary, compare_months, top_spending_categories, get_category_spending,
             list_recurring_expenses, get_financial_snapshot, list_goals, plan_goal_scenario]
    return {t.name: t for t in tools}


EXPENSE_TOOLS = ["get_monthly_summary", "compare_months", "top_spending_categories",
                 "get_category_spending", "list_recurring_expenses", "get_financial_snapshot"]
GOAL_TOOLS = ["list_goals", "plan_goal_scenario", "get_financial_snapshot", "get_monthly_summary"]
