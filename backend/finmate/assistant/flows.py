"""The interactive flows. Each takes (store, user_id, values) and returns
{title, fields, blocks, summary, explain, confirm}. Missing required values mean
no results yet: the UI asks for just those.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date
from decimal import Decimal

from finmate import services as svc
from finmate.assistant.common import (
    EXPENSE_CATEGORIES, averages, cash_available, chart, field, inr, insights, months_between,
    months_to_save, notice, num, opts, progress, stat, stats, table, this_month,
)
from finmate.calc import TxnKind, goal_projection, loan_schedule, plan_goal, stepup_sip
from finmate.store import Store

NOT_GUARANTEED = "Hypothetical projection. Returns are not guaranteed; taxes, fees and volatility are excluded."


def _missing(values: dict, fields: list[dict]) -> bool:
    return any(f["required"] and values.get(f["name"]) in (None, "", []) for f in fields)


def _out(title, fields, values, blocks=None, summary="", explain=None, confirm=None):
    if _missing(values, fields):
        return {"title": title, "fields": fields, "ready": False, "blocks": [], "explain": [],
                "confirm": None, "summary": "I need a few details before I can show results."}
    return {"title": title, "fields": fields, "ready": True, "blocks": blocks or [], "summary": summary,
            "explain": explain or [], "confirm": confirm}


def _breakdown(title: str, parts: list[tuple[str, Decimal]], extra: list[str] | None = None) -> list[dict]:
    """The closing pie chart of an answer, with the same figures explained in words."""
    parts = [(name, value) for name, value in parts if value > 0]
    total = sum((value for _, value in parts), Decimal(0))
    if not total:
        return []
    words = [f"{name}: {inr(value)} ({value / total * 100:.0f}%)" for name, value in parts]
    return [chart(title, "donut", [{"x": name, "Amount": value} for name, value in parts], ["Amount"]),
            insights("What this means", words + (extra or []))]


def _date(values: dict, name: str) -> date | None:
    raw = values.get(name)
    return date.fromisoformat(str(raw)) if raw else None


# -- A. transactions --------------------------------------------------------

def add_transaction(store: Store, user_id: str, v: dict) -> dict:
    kind = v.get("kind") or "expense"
    categories = {"income": ["Salary", "Freelance", "Interest", "Other"],
                  "investment": ["Investments"], "transfer": ["Transfer"]}.get(kind, EXPENSE_CATEGORIES)
    fields = [
        field("kind", "Transaction type", "radio", options=opts(
            expense="Expense", income="Income", investment="Investment", transfer="Transfer", refund="Refund")),
        field("amount", "Amount", "currency"),
        field("category", "Category", "select", options=opts(*categories)),
        field("on", "Date", "date", max=store.today.isoformat()),
        field("description", "Description", "text"),
    ]
    if _missing(v, fields):
        return _out("Add a transaction", fields, v)
    amount = num(v, "amount", lo=0.01, hi=1e10).quantize(Decimal("0.01"))
    on = _date(v, "on")
    blocks = [table("Transaction preview", ["Field", "Value"], [
        ["Type", kind.title()], ["Amount", inr(amount, paise=amount != int(amount))], ["Category", v["category"]],
        ["Date", on.strftime("%d %b %Y")], ["Description", v["description"]]])]
    if any(t.on == on and t.amount == amount for t in store.transactions(user_id)):
        blocks.append(notice("A transaction with the same date and amount already exists. Check it isn't a duplicate.", "warn"))
    if kind == "expense":
        month = on.strftime("%Y-%m")
        spent = dict(svc.month_summary(store, user_id, month)[0].by_category)
        spent[v["category"]] = spent.get(v["category"], Decimal(0)) + amount
        blocks += _breakdown(f"{svc.month_label(month)} spending if you save this",
                             sorted(spent.items(), key=lambda kv: kv[1], reverse=True))
    return _out("Add a transaction", fields, v, blocks, "Here's the preview. Nothing is saved until you confirm.",
                ["Values come from your message and your choices in the form.",
                 "Saving adds one transaction; account balances are not changed."],
                {"label": "Save transaction"})


# -- B. goals ---------------------------------------------------------------

def _goal_args(v: dict) -> dict:
    return dict(
        current_cost=num(v, "target", lo=1, hi=1e11), years=int(num(v, "years", lo=1, hi=40)),
        monthly_investment=num(v, "monthly", 0, hi=1e9), current_savings=num(v, "saved", 0),
        annual_return=num(v, "return_pct", 10, lo=0, hi=30) / 100,
        annual_inflation=num(v, "inflation_pct", 6, hi=20) / 100)


def create_goal(store: Store, user_id: str, v: dict) -> dict:
    fields = [
        field("name", "Goal name", "text"),
        field("target", "Cost in today's money", "currency"),
        field("years", "Years until you need it", "slider", min=1, max=40, step=1),
        field("saved", "Already saved for this goal", "currency"),
        field("monthly", "Monthly contribution", "slider", min=0, max=300000, step=500, money=True),
        field("return_pct", "Assumed annual return (%)", "slider", min=0, max=20, step=0.5, assumption=True),
        field("inflation_pct", "Assumed inflation (%)", "slider", min=0, max=15, step=0.5, assumption=True),
    ]
    if _missing(v, fields):
        return _out("Create a financial goal", fields, v)
    args = _goal_args(v)
    plan = plan_goal(**args)
    rows = goal_projection(**args)
    blocks = [
        stats(stat("Future cost", inr(plan.future_cost), "projection"),
              stat("Projected corpus", inr(plan.projected_corpus), "projection"),
              stat("Funding gap" if not plan.on_track else "Surplus",
                   inr(plan.funding_gap if not plan.on_track else plan.surplus), "projection",
                   "expense" if not plan.on_track else "income"),
              stat("Required monthly SIP", inr(plan.required_monthly_sip), "projection")),
        progress("Goal progress", [
            ("Saved so far against today's cost", args["current_savings"], args["current_cost"], inr(args["current_savings"])),
            ("Projected corpus against future cost", plan.projected_corpus, plan.future_cost, inr(plan.projected_corpus))]),
        chart("Projected corpus vs target", "line",
              [{"x": f"Y{r['year']}", "Corpus": r["projected_corpus"], "Target": r["target_cost"]} for r in rows],
              ["Corpus", "Target"]),
        notice(NOT_GUARANTEED),
    ]
    paid = args["monthly_investment"] * 12 * args["years"]
    growth = max(Decimal(0), plan.projected_corpus - paid - args["current_savings"])
    blocks += _breakdown("How your plan is funded", [
        ("Already saved", args["current_savings"]), ("Your monthly contributions", paid),
        ("Projected growth", growth), ("Still short", plan.funding_gap if not plan.on_track else Decimal(0))])
    summary = (f"You're on track for {v['name']}." if plan.on_track else
               f"{v['name']} needs about {inr(plan.required_monthly_sip)} a month under these assumptions.")
    return _out("Create a financial goal", fields, v, blocks, summary, [
        "Future cost = today's cost × (1 + inflation) ^ years.",
        "Corpus = monthly contributions and current savings compounded monthly at the assumed return.",
    ], {"label": "Save goal"})


# -- C. trips and purchases -------------------------------------------------

def purchase(store: Store, user_id: str, v: dict) -> dict:
    trip = v.get("type") == "trip"
    avg = averages(store, user_id)
    fields = [
        field("type", "What are you planning?", "radio", options=opts(trip="A trip", purchase="A purchase")),
        field("item", "Destination" if trip else "What do you want to buy?", "text"),
        field("budget", "Total trip budget" if trip else "Price", "currency"),
        field("when", "When are you travelling?" if trip else "When do you want to buy it?", "date",
              min=store.today.isoformat()),
    ]
    if trip:
        fields.append(field("travellers", "How many people are travelling?", "slider", min=1, max=12, step=1))
    fields += [
        field("saved", "Already saved for this", "currency"),
        field("monthly", "Amount you can save each month", "currency",
              help=f"Your recent average surplus is {inr(avg['surplus'])}." if avg["months"] else None),
        field("reserve_months", "Emergency reserve to keep (months of expenses)", "slider", min=0, max=12, step=1,
              required=False, assumption=True),
        field("commitments", "Other upcoming commitments", "currency", required=False),
    ]
    title = "Plan a trip" if trip else "Check affordability"
    if _missing(v, fields):
        return _out(title, fields, v)
    budget, saved, monthly = num(v, "budget", lo=1), num(v, "saved", 0), num(v, "monthly", 0, hi=1e9)
    when = _date(v, "when")
    months = months_between(store.today, when)
    cash = cash_available(store, user_id)
    reserve = avg["expenses"] * num(v, "reserve_months", 6, hi=24)
    commitments = num(v, "commitments", 0)
    # "saved" is assumed to be part of cash, so it is not added to cash again.
    spare = max(Decimal(0), cash - reserve - commitments)

    def evaluate(price: Decimal):
        gap = max(Decimal(0), price - saved)
        need = (gap / max(months, 1)).quantize(Decimal("1"))
        if gap == 0:
            verdict = "Covered by what you saved"
        elif monthly * months >= gap:
            verdict = "Reachable by saving monthly"
        elif max(Decimal(0), spare - saved) + monthly * months >= gap:
            verdict = "Needs some of your spare cash"
        else:
            verdict = "Not affordable by that date"
        return gap, need, months_to_save(gap, monthly), verdict

    gap, need, time_needed, verdict = evaluate(budget)
    time_text = lambda t: "Not possible without saving" if t is None else "Now" if t == 0 else f"{t} month{'s' * (t != 1)}"
    blocks = [
        stats(stat("Budget" if trip else "Price", inr(budget), "assumption",
                   note=f"{inr(budget / num(v, 'travellers', 1, lo=1, hi=50))} per person" if trip else None),
              stat("Saved for this", inr(saved), "assumption"),
              stat("Funding gap", inr(gap), "projection", "expense" if gap else "income"),
              stat("Needed per month", inr(need), "projection"),
              stat("Time needed", time_text(time_needed), "projection")),
        notice(f"Estimate: {verdict.lower()}.",
               "warn" if verdict.startswith(("Not", "Needs")) else "good"),
        table("Your money (cash only, not net worth)", ["Item", "Amount", "Source"], [
            ["Liquid cash", inr(cash), "Records"],
            [f"Less emergency reserve", inr(reserve), "Assumption × average expenses"],
            ["Less upcoming commitments", inr(commitments), "You"],
            ["Spare cash", inr(spare), "Calculated"],
            ["Average monthly surplus after investments", inr(avg["surplus"]), f"{avg['months']} months of records"]]),
        table("Compare budgets", ["Scenario", "Budget", "Gap", "Per month", "Time needed", "Estimate"], [
            [name, inr(budget * f), inr(g), inr(n), time_text(t), verdict_]
            for name, f in (("Leaner (−25%)", Decimal("0.75")), ("Your budget", Decimal(1)), ("Comfort (+25%)", Decimal("1.25")))
            for g, n, t, verdict_ in [evaluate(budget * f)]]),
    ]
    if monthly > avg["surplus"]:
        blocks.append(notice("The monthly saving you chose is higher than your recent average surplus.", "warn"))
    from_monthly = min(gap, monthly * months)
    blocks += _breakdown("How you would pay for it", [
        ("Already saved", min(saved, budget)), ("Monthly saving until then", from_monthly),
        ("Still to arrange", gap - from_monthly)])
    return _out(title, fields, v, blocks, f"{v['item']}: {verdict.lower()} ({months} months until your date).", [
        "Spare cash = cash accounts − emergency reserve − commitments. Investments and other assets are excluded.",
        "Money you already saved is treated as part of your cash, not extra.",
        "Recorded recurring bills are already inside average expenses.",
        "Prices are your own estimate; no live travel or product prices are used.",
    ])


# -- D. investments ---------------------------------------------------------

def investments(store: Store, user_id: str, v: dict) -> dict:
    holdings = [a for a in store.assets(user_id) if a.category == "Investments"]
    if not holdings:
        return _out("Portfolio", [], v, [notice("No investment holdings are recorded for you.", "warn")],
                    "There's nothing to analyse yet.")
    fields = [field("fall_pct", "What if the market falls by (%)", "slider", min=0, max=60, step=5,
                    required=False, assumption=True)]
    fields += [field(f"cost_{i}", f"Amount you put into {a.name}", "currency", required=False)
               for i, a in enumerate(holdings)]
    total = sum((a.value for a in holdings), Decimal(0))
    fall = num(v, "fall_pct", 20, hi=100) / 100
    exposed = [a for a in holdings if a.name != "Other investments"]
    loss = sum((a.value for a in exposed), Decimal(0)) * fall
    share = lambda value: f"{value / total * 100:.1f}%" if total else "—"
    rows, cost_total, value_with_cost = [], Decimal(0), Decimal(0)
    for i, a in enumerate(holdings):
        cost = num(v, f"cost_{i}")
        if cost:
            cost_total += cost
            value_with_cost += a.value
        rows.append([a.name, inr(a.value), share(a.value), inr(cost) if cost else "Not given",
                     f"{inr(a.value - cost)} ({(a.value - cost) / cost * 100:.1f}%)" if cost else "—"])
    biggest = max(holdings, key=lambda a: a.value)
    blocks = [
        stats(stat("Portfolio value", inr(total)),
              stat("Largest holding", share(biggest.value), note=biggest.name),
              stat(f"After a {fall * 100:.0f}% fall", inr(total - loss), "projection", "expense", f"−{inr(loss)}"),
              stat("Profit so far", inr(value_with_cost - cost_total) if cost_total else "Add amounts below",
                   "assumption", note="Only holdings with an amount entered" if cost_total else None)),
        chart("Allocation", "donut", [{"x": a.name, "Value": a.value} for a in holdings], ["Value"]),
        table("Holdings", ["Holding", "Value", "Share", "You put in", "Profit"], rows),
        insights("Risk notes", [
            f"{biggest.name} is {share(biggest.value)} of your recorded portfolio.",
            f"You have {len(holdings)} holding groups. Records don't show individual stocks or funds, "
            "so diversification inside each group can't be assessed.",
            "The fall scenario applies the same drop to stocks and mutual funds and leaves 'Other' unchanged."]),
    ]
    return _out("Portfolio analysis", fields, v, blocks,
                f"Your recorded investments total {inr(total)}.",
                ["Values are the balances in your records, not live market prices.",
                 "Purchase costs aren't recorded, so profit uses only the amounts you enter."])


# -- E. SIP scenarios -------------------------------------------------------

def sip(store: Store, user_id: str, v: dict) -> dict:
    avg = averages(store, user_id)
    fields = [
        field("monthly", "Monthly investment", "slider", min=500, max=300000, step=500, money=True),
        field("years", "Duration (years)", "slider", min=1, max=40, step=1),
        field("approach", "Investment approach", "radio", options=opts(fixed="Same SIP every month", stepup="Increase every year")),
    ]
    if v.get("approach") == "stepup":
        fields.append(field("step_pct", "Yearly increase (%)", "slider", min=1, max=25, step=1))
    fields += [
        field("scenarios", "Return scenarios to compare", "checkbox", options=opts(
            low="Cautious", base="Middle", high="Optimistic", flat="No growth")),
        field("low_pct", "Cautious return (%)", "slider", min=0, max=20, step=0.5, required=False, assumption=True),
        field("base_pct", "Middle return (%)", "slider", min=0, max=20, step=0.5, required=False, assumption=True),
        field("high_pct", "Optimistic return (%)", "slider", min=0, max=25, step=0.5, required=False, assumption=True),
    ]
    if _missing(v, fields):
        return _out("Explore SIP scenarios", fields, v)
    monthly, years = num(v, "monthly", lo=1, hi=1e8), int(num(v, "years", lo=1, hi=40))
    step = num(v, "step_pct", 10, hi=50) / 100 if v.get("approach") == "stepup" else Decimal(0)
    rates = {"flat": ("No growth", Decimal(0)),
             "low": ("Cautious", num(v, "low_pct", 8, hi=30) / 100),
             "base": ("Middle", num(v, "base_pct", 10, hi=30) / 100),
             "high": ("Optimistic", num(v, "high_pct", 12, hi=30) / 100)}
    chosen = [rates[k] for k in ("flat", "low", "base", "high") if k in v["scenarios"]]
    if not chosen:
        raise ValueError("Choose at least one return scenario")
    runs = {f"{name} {rate * 100:.1f}%": stepup_sip(monthly, rate, years, step) for name, rate in chosen}
    names = list(runs)
    middle = runs[names[len(names) // 2]][-1]
    blocks = [
        stats(stat("Total you invest", inr(middle["invested"]), "assumption"),
              stat(f"Projected value ({names[len(names) // 2]})", inr(middle["value"]), "projection"),
              stat("Estimated returns", inr(middle["value"] - middle["invested"]), "projection", "income")),
        chart("Projected value by year", "line",
              [{"x": f"Y{y}", "Invested": runs[names[0]][y]["invested"], **{n: runs[n][y]["value"] for n in names}}
               for y in range(years + 1)], ["Invested", *names]),
        table("Scenarios", ["Scenario", "Invested", "Projected value", "Estimated returns"],
              [[n, inr(r[-1]["invested"]), inr(r[-1]["value"]), inr(r[-1]["value"] - r[-1]["invested"])]
               for n, r in runs.items()]),
        table("Compare durations", ["Years", "Invested", *names], [
            [str(y), inr(stepup_sip(monthly, chosen[0][1], y, step)[-1]["invested"]),
             *[inr(stepup_sip(monthly, rate, y, step)[-1]["value"]) for _, rate in chosen]]
            for y in sorted({5, 10, 15, years})]),
        notice(NOT_GUARANTEED),
    ]
    if avg["months"] and monthly > avg["surplus"] + avg["invested"]:
        blocks.append(notice(f"This is more than your recent monthly surplus plus current investing "
                             f"({inr(avg['surplus'] + avg['invested'])}).", "warn"))
    blocks += _breakdown(f"Where the final value comes from ({names[len(names) // 2]})", [
        ("You invest", middle["invested"]), ("Estimated returns", middle["value"] - middle["invested"])])
    return _out("SIP scenarios", fields, v, blocks, f"{inr(monthly)} a month over {years} years.",
                ["SIP paid at month end, compounded monthly at the annual rate ÷ 12.",
                 "A step-up raises the SIP once every 12 months.",
                 "This compares assumptions; it is not a recommendation to buy or sell anything."])


# -- F. budgets -------------------------------------------------------------

def budget(store: Store, user_id: str, v: dict) -> dict:
    avg = averages(store, user_id)
    last = svc.last_full_month(store.today)
    last_summary, _ = svc.month_summary(store, user_id, last)
    now_summary, _ = svc.month_summary(store, user_id, this_month(store))
    saved = store.budgets(user_id)
    categories = sorted(set(last_summary.by_category) | set(saved) |
                        {k[4:] for k in v if k.startswith("cat:")})
    method = v.get("method") or "manual"
    total = num(v, "total")
    fields = [
        field("method", "How should I start?", "radio", options=opts(
            manual="I'll set limits", history="Split using my past spending", rule="50 / 30 / 20 guide")),
        field("total", "Total monthly budget", "currency", required=method != "manual",
              help="For the 50/30/20 guide, enter your monthly income." if method == "rule" else None),
    ]
    suggested: dict[str, Decimal] = {}
    if method == "history" and total and last_summary.expenses:
        suggested = {c: (total * a / last_summary.expenses).quantize(Decimal("1"))
                     for c, a in last_summary.by_category.items() if a > 0}
    fields += [field(f"cat:{c}", f"{c} limit", "currency", required=False,
                     placeholder=str(suggested.get(c, ""))) for c in categories]
    if _missing(v, fields):
        return _out("Monthly budget", fields, v)
    limits = {**saved, **suggested}
    limits.update({c: num(v, f"cat:{c}", lo=0, hi=1e9) for c in categories if num(v, f"cat:{c}") is not None})
    blocks = []
    if method == "rule" and total:
        blocks.append(table("50 / 30 / 20 guide (a rule of thumb, not advice)", ["Bucket", "Share", "Amount"], [
            ["Needs", "50%", inr(total * Decimal("0.5"))], ["Wants", "30%", inr(total * Decimal("0.3"))],
            ["Savings and investing", "20%", inr(total * Decimal("0.2"))]]))
    allocated = sum(limits.values(), Decimal(0))
    blocks.append(stats(stat("Allocated to categories", inr(allocated), "assumption"),
                        stat("Total budget", inr(total) if total else "Not set", "assumption",
                             note=f"{inr(total - allocated)} unallocated" if total else None),
                        stat("Average monthly spend", inr(avg["expenses"]))))
    if limits:
        spend = now_summary.by_category
        blocks.append(progress(f"{svc.month_label(this_month(store))} spend against limits", [
            (c, spend.get(c, Decimal(0)), limit, f"{inr(spend.get(c, 0))} of {inr(limit)}") for c, limit in sorted(limits.items())]))
        blocks.append(table("Limits compared with last month", ["Category", "Limit", f"{svc.month_label(last)} actual", "Status"], [
            [c, inr(limit), inr(last_summary.by_category.get(c, 0)),
             "Over limit" if last_summary.by_category.get(c, 0) > limit else
             "Near limit" if limit and last_summary.by_category.get(c, 0) >= limit * Decimal("0.8") else "Within"]
            for c, limit in sorted(limits.items())]))
        warn = [f"{c} is at {spend.get(c, 0) / limit * 100:.0f}% of its limit this month."
                for c, limit in limits.items() if limit and spend.get(c, 0) >= limit * Decimal("0.8")]
        if warn:
            blocks.append(notice(" ".join(warn), "warn"))
    if total and allocated > total:
        blocks.append(notice("Category limits add up to more than your total budget.", "warn"))
    blocks += _breakdown("How your budget is divided", sorted(limits.items(), key=lambda kv: kv[1], reverse=True)
                         + [("Not allocated", total - allocated if total else Decimal(0))])
    return _out("Monthly budget", fields, v, blocks, "Set limits below and save them to track spending.",
                ["Actuals are expenses minus refunds from your records.", "Warnings appear from 80% of a limit."],
                {"label": "Save budget", "values": {k: str(a) for k, a in limits.items()}} if limits else None)


# -- G. expense analysis ----------------------------------------------------

def _months_with_data(store: Store, user_id: str) -> list[str]:
    return sorted({t.on.strftime("%Y-%m") for t in store.transactions(user_id)}, reverse=True)


def expenses(store: Store, user_id: str, v: dict) -> dict:
    months = _months_with_data(store, user_id)
    if not months:
        return _out("Expense analysis", [], v, [notice("No transactions recorded yet.", "warn")], "Nothing to analyse yet.")
    month = svc.validate_month(v.get("month") or svc.last_full_month(store.today))
    other = svc.validate_month(v.get("compare_to") or svc.shift_month(month, -1))
    options = [{"value": m, "label": svc.month_label(m)} for m in sorted({*months, month, other}, reverse=True)]
    fields = [
        field("month", "Month", "select", options=options, required=False),
        field("compare_to", "Compare with", "select", options=options, required=False),
        field("sections", "Show", "checkbox", required=False, options=opts(
            top="Top categories", change="Month comparison", recurring="Recurring", unusual="Unusual", savings="Savings ideas")),
    ]
    show = v.get("sections") or ["top", "change", "recurring", "unusual", "savings"]
    s, count = svc.month_summary(store, user_id, month)
    before, before_count = svc.month_summary(store, user_id, other)
    if not count:
        return _out("Expense analysis", fields, v, [notice(f"No records for {svc.month_label(month)}.", "warn")],
                    f"I have no transactions for {svc.month_label(month)}.")
    ranked = sorted(s.by_category.items(), key=lambda kv: kv[1], reverse=True)
    blocks = [stats(stat("Expenses", inr(s.expenses), tone="expense"), stat("Income", inr(s.income), tone="income"),
                    stat("Invested", inr(s.invested)),
                    stat("Savings rate", f"{s.savings_rate:.0f}%" if s.savings_rate is not None else "—"))]
    if "top" in show:
        blocks.append(chart(f"Spending by category, {svc.month_label(month)}", "donut",
                            [{"x": c, "Spent": a} for c, a in ranked if a > 0], ["Spent"]))
    if "change" in show and before_count:
        cmp = svc.compare_months(store, user_id, other, month)
        a_label, b_label = svc.month_label(other), svc.month_label(month)
        blocks.append(chart("Month comparison", "bar",
                            [{"x": c.category, a_label: c.before, b_label: c.after} for c in cmp.changes], [a_label, b_label]))
        blocks.append(table(f"Change: {inr(cmp.total_change)}", ["Category", a_label, b_label, "Change"], [
            [c.category, inr(c.before), inr(c.after), inr(c.change)]
            for c in sorted(cmp.changes, key=lambda c: c.change, reverse=True)]))
    recurring = svc.find_recurring(store.transactions(user_id))
    if "recurring" in show and recurring:
        blocks.append(table("Recurring expenses", ["Payment", "Category", "Typical amount"],
                            [[r["description"], r["category"], inr(r["typical_amount"])] for r in recurring]))
    if "unusual" in show:
        history = defaultdict(list)
        for t in store.transactions(user_id, kind=TxnKind.EXPENSE):
            history[t.category].append(t.amount)
        odd = []
        for t in store.transactions(user_id, month=month, kind=TxnKind.EXPENSE):
            typical = statistics.median(history[t.category])
            if len(history[t.category]) >= 4 and t.amount > typical * Decimal("1.75"):
                odd.append(f"{t.description}: {inr(t.amount)} on {t.on:%d %b} (typical {t.category} payment {inr(typical)}).")
        blocks.append(insights("Unusual spending", odd or ["Nothing stood out against your usual payment sizes."]))
    if "savings" in show:
        ideas = [f"A 10% cut in {c} would save about {inr(a / 10)} a month."
                 for c, a in ranked if c not in ("Rent", "Bills") and a > 0][:3]
        subs = [r for r in recurring if r["category"] == "Subscriptions"]
        if subs:
            ideas.append(f"Subscriptions cost {inr(sum(r['typical_amount'] for r in subs))} a month; check you use them all.")
        blocks.append(insights("Possible savings (what-ifs, not advice)", ideas))
    top = f" Your biggest category was {ranked[0][0]} at {inr(ranked[0][1])}." if ranked else ""
    return _out("Expense analysis", fields, v, blocks, f"You spent {inr(s.expenses)} in {svc.month_label(month)}.{top}",
                [f"Based on {count} transactions in {svc.month_label(month)}.",
                 "Investments and own-account transfers are not expenses; refunds reduce them.",
                 "Unusual = over 1.75× the median payment in that category (needs 4+ payments)."])


# -- H. financial health ----------------------------------------------------

def health(store: Store, user_id: str, v: dict) -> dict:
    avg = averages(store, user_id)
    snap = svc.snapshot(store, user_id)
    cash = cash_available(store, user_id)
    runway = cash / avg["expenses"] if avg["expenses"] else None
    rate = (avg["income"] - avg["expenses"]) / avg["income"] * 100 if avg["income"] else None
    goals = [(g, svc.goal_plan(g)) for g in store.goals(user_id)]
    blocks = [stats(
        stat("Net worth", inr(snap["net_worth"]), note=f"{inr(snap['total_assets'])} assets − {inr(snap['total_liabilities'])} debts"),
        stat("Cash available", inr(cash), note="Not the same as net worth"),
        stat("Emergency cover", f"{runway:.1f} months" if runway is not None else "No expense data"),
        stat("Savings rate", f"{rate:.0f}%" if rate is not None else "No income data", note=f"Average of {avg['months']} months"))]
    notes = []
    if rate is not None:
        notes.append(f"You keep {rate:.0f}% of income after expenses (a common rule of thumb is 20% or more).")
    if runway is not None:
        notes.append(f"Cash covers {runway:.1f} months of expenses (a common rule of thumb is 3 to 6).")
    if goals:
        blocks.append(progress("Goals: projected corpus against future cost", [
            (g.name, p.projected_corpus, p.future_cost,
             "On track" if p.on_track else f"Gap {inr(p.funding_gap)}") for g, p in goals]))
        blocks.append(notice(NOT_GUARANTEED))
    else:
        notes.append("No goals saved yet.")
    blocks.append(insights("Observations", notes))
    by_kind: dict[str, Decimal] = defaultdict(Decimal)
    for a in store.assets(user_id):
        by_kind[a.category] += a.value
    blocks += _breakdown("What your assets are made of", list(by_kind.items()))
    return _out("Financial health", [], v, blocks, f"Net worth {inr(snap['net_worth'])}, of which cash is {inr(cash)}.",
                ["Net worth = recorded assets − recorded debts.",
                 "Emergency cover = cash accounts ÷ average monthly expenses.",
                 "Goal projections use each goal's saved assumptions."])


# -- I. loans ---------------------------------------------------------------

def loan(store: Store, user_id: str, v: dict) -> dict:
    fields = [
        field("price", "Property or item price", "currency"),
        field("down", "Down payment", "currency", required=False),
        field("rate_pct", "Interest rate (% a year)", "slider", min=0, max=24, step=0.05),
        field("years", "Tenure (years)", "slider", min=1, max=30, step=1),
        field("extra", "Extra paid each month", "slider", min=0, max=200000, step=500, required=False, money=True),
    ]
    if _missing(v, fields):
        return _out("Loan and EMI planner", fields, v)
    price = num(v, "price", lo=1)
    down = num(v, "down", 0, hi=float(price))
    rate, years = num(v, "rate_pct", lo=0, hi=36) / 100, int(num(v, "years", lo=1, hi=40))
    extra = num(v, "extra", 0, hi=1e8)
    principal = price - down
    if principal <= 0:
        raise ValueError("The down payment covers the whole price, so there is no loan")
    base = loan_schedule(principal, rate, years * 12)
    run = loan_schedule(principal, rate, years * 12, extra)
    months_text = lambda m: f"{m // 12}y {m % 12}m"
    blocks = [stats(stat("Loan amount", inr(principal), "assumption"), stat("Monthly EMI", inr(base["emi"]), "projection"),
                    stat("Total interest", inr(run["total_interest"]), "projection", "expense"),
                    stat("Paid off in", months_text(run["months"]), "projection"))]
    if extra:
        blocks.append(notice(f"Paying {inr(extra)} extra saves {inr(base['total_interest'] - run['total_interest'])} "
                             f"in interest and {base['months'] - run['months']} months.", "good"))
    blocks += [
        chart("Outstanding balance by year", "line",
              [{"x": f"Y{i}", "Balance": b} for i, b in enumerate(run["yearly_balance"])], ["Balance"]),
        table("Compare tenures", ["Tenure", "EMI", "Total interest"], [
            [f"{y} years", inr(s["emi"]), inr(s["total_interest"])]
            for y in sorted({max(1, years - 5), years, min(40, years + 5)})
            for s in [loan_schedule(principal, rate, y * 12)]]),
        table("Compare down payments", ["Down payment", "Loan", "EMI", "Total interest"], [
            [f"{p}% ({inr(price * p / 100)})", inr(price - price * p / 100), inr(s["emi"]), inr(s["total_interest"])]
            for p in (10, 20, 30) for s in [loan_schedule(price - price * p / 100, rate, years * 12)]]),
    ]
    avg = averages(store, user_id)
    if avg["months"] and base["emi"] + extra > avg["surplus"]:
        blocks.append(notice(f"This payment is more than your average monthly surplus of {inr(avg['surplus'])}.", "warn"))
    blocks += _breakdown("What you pay in total", [
        ("Down payment", down), ("Loan amount", principal), ("Interest", run["total_interest"])])
    return _out("Loan and EMI planner", fields, v, blocks, f"EMI of about {inr(base['emi'])} a month.",
                ["Reducing-balance EMI with a fixed rate. Fees, insurance, taxes and rate changes are excluded."])


# -- J. reports -------------------------------------------------------------

def report(store: Store, user_id: str, v: dict) -> dict:
    period = v.get("period") or "month"
    months = _months_with_data(store, user_id)
    last = svc.last_full_month(store.today)
    fields = [field("period", "Report period", "radio", options=opts(
        month="One month", six="Last 6 months", year="This year"), required=False)]
    if period == "month":
        fields.append(field("month", "Month", "select", required=False, options=[
            {"value": m, "label": svc.month_label(m)} for m in sorted({*months, last}, reverse=True)]))
        wanted = [svc.validate_month(v.get("month") or last)]
    elif period == "six":
        wanted = [svc.shift_month(last, -i) for i in range(5, -1, -1)]
    else:
        wanted = [f"{store.today.year}-{m:02d}" for m in range(1, store.today.month + 1)]
    data = [(m, *svc.month_summary(store, user_id, m)) for m in wanted]
    data = [(m, s) for m, s, count in data if count]
    if not data:
        return _out("Financial report", fields, v, [notice("No records in that period.", "warn")], "Nothing to report.")
    total = lambda attr: sum((getattr(s, attr) for _, s in data), Decimal(0))
    categories: dict[str, Decimal] = defaultdict(Decimal)
    for _, s in data:
        for c, a in s.by_category.items():
            categories[c] += a
    label = svc.month_label(data[0][0]) if len(data) == 1 else f"{svc.month_label(data[0][0])} to {svc.month_label(data[-1][0])}"
    blocks = [stats(stat("Income", inr(total("income")), tone="income"), stat("Expenses", inr(total("expenses")), tone="expense"),
                    stat("Invested", inr(total("invested"))), stat("Saved", inr(total("savings")), note="Income − expenses"))]
    if len(data) > 1:
        blocks.append(chart("Monthly trend", "bar", [
            {"x": svc.month_label(m)[:3], "Income": s.income, "Expenses": s.expenses, "Savings": s.savings} for m, s in data],
            ["Income", "Expenses", "Savings"]))
    blocks += [
        chart("Spending by category", "donut", [{"x": c, "Spent": a} for c, a in categories.items() if a > 0], ["Spent"]),
        table("Month by month", ["Month", "Income", "Expenses", "Invested", "Savings rate"], [
            [svc.month_label(m), inr(s.income), inr(s.expenses), inr(s.invested),
             f"{s.savings_rate:.0f}%" if s.savings_rate is not None else "—"] for m, s in data]),
    ]
    if len(data) < len(wanted):
        blocks.append(notice(f"Records exist for {len(data)} of {len(wanted)} months in this period."))
    return _out("Financial report", fields, v, blocks, f"Report for {label}.",
                ["Totals are summed from your recorded transactions only."])


# -- plan summary -----------------------------------------------------------

def plan(store: Store, user_id: str, v: dict) -> dict:
    avg = averages(store, user_id)
    goals = [(g, svc.goal_plan(g)) for g in store.goals(user_id)]
    blocks = [stats(stat("Average income", inr(avg["income"])), stat("Average expenses", inr(avg["expenses"])),
                    stat("Average invested", inr(avg["invested"])), stat("Left over", inr(avg["surplus"])))]
    blocks += _breakdown("Where a typical month's money goes", [
        ("Expenses", avg["expenses"]), ("Invested", avg["invested"]), ("Left over", avg["surplus"])])
    if goals:
        blocks.append(chart("Goals: projected corpus against future cost", "bar", [
            {"x": g.name, "Projected": p.projected_corpus, "Needed": p.future_cost} for g, p in goals],
            ["Projected", "Needed"]))
        blocks.append(insights("Your goals", [
            f"{g.name}: " + ("on track." if p.on_track else
                             f"needs about {inr(p.required_monthly_sip)} a month, short by {inr(p.funding_gap)}.")
            for g, p in goals]))
        blocks.append(notice(NOT_GUARANTEED))
    return _out("Your plan at a glance", [], v, blocks, "Here is your plan in charts.",
                [f"Averages use {avg['months']} full months of records.",
                 "Goals shown are the ones you have saved."])


FLOWS = {
    "plan": plan,
    "add_transaction": add_transaction, "create_goal": create_goal, "purchase": purchase,
    "investments": investments, "sip": sip, "budget": budget, "expenses": expenses,
    "health": health, "loan": loan, "report": report,
}
