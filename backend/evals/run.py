"""Copilot quality report.  Run from backend/:  python -m evals.run

Offline and free: no LLM, no network, no database. It checks the parts that decide whether the
Copilot can be trusted with money: routing, figures against independent formulas, guardrails,
follow-up handling and the rule that nothing is saved without confirmation.
Results go to evals/results.json (served by the app) and evals/REPORT.md.
"""
from __future__ import annotations

import json
import os
import re
import statistics
import time
from datetime import date, datetime, timezone
from pathlib import Path

os.environ["DATABASE_URL"] = ""      # never touch a real database
os.environ["GROQ_API_KEY"] = ""
os.environ["OPENAI_API_KEY"] = ""

from fastapi.testclient import TestClient            # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402

from evals import cases                               # noqa: E402
from finmate import assistant, services as svc        # noqa: E402
from finmate.api import create_app                    # noqa: E402
from finmate.auth import Auth                         # noqa: E402
from finmate.calc import TxnKind                      # noqa: E402
from finmate.copilot import offline                   # noqa: E402
from finmate.copilot.graph import answer_from_state, build_copilot  # noqa: E402
from finmate.store import Store, seed_demo            # noqa: E402

HERE = Path(__file__).parent
TODAY = date(2026, 12, 5)        # the demo data covers Sep, Oct and Nov 2026
USER = "rahul"


def fresh_store() -> Store:
    store = Store(today=TODAY)
    seed_demo(store)
    return store


def case(name: str, ok: bool, detail: str = "") -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail}


def money(text: str) -> float:
    return float(re.sub(r"[^\d.\-]", "", text))


def stat(view: dict, label: str) -> float:
    for block in view["blocks"]:
        if block["type"] == "stats":
            for item in block["items"]:
                if item["label"] == label:
                    return money(item["value"])
    raise KeyError(label)


def close(got: float, want: float, tolerance: float = 2.0) -> bool:
    return abs(got - want) <= max(tolerance, abs(want) * 1e-6)


# -- suites -----------------------------------------------------------------

def routing() -> dict:
    out = []
    for text, want in cases.ROUTING:
        found = assistant.detect(text, TODAY)
        got = found[0] if found else "copilot"
        out.append(case(text, got == want, f"expected {want}, got {got}"))
    return {"name": "Intent routing", "what": "A request opens the right card, or goes to the Copilot", "cases": out}


def figures() -> dict:
    store, out = fresh_store(), []
    last = svc.last_full_month(TODAY)

    # Month totals recomputed straight from the raw transactions.
    txns = [t for t in store.transactions(USER) if t.on.strftime("%Y-%m") == last]
    add = lambda kind: sum(float(t.amount) for t in txns if t.kind is kind)
    view = assistant.run(store, USER, "expenses", {"month": last})
    expenses = add(TxnKind.EXPENSE) - add(TxnKind.REFUND)
    out.append(case("Monthly expenses = expenses − refunds", close(stat(view, "Expenses"), expenses),
                    f"card {stat(view, 'Expenses'):.0f}, recomputed {expenses:.0f}"))
    out.append(case("Monthly income", close(stat(view, "Income"), add(TxnKind.INCOME)),
                    f"card {stat(view, 'Income'):.0f}, recomputed {add(TxnKind.INCOME):.0f}"))
    out.append(case("Monthly investments", close(stat(view, "Invested"), add(TxnKind.INVESTMENT)),
                    f"card {stat(view, 'Invested'):.0f}, recomputed {add(TxnKind.INVESTMENT):.0f}"))

    # Month-on-month change for one category.
    before = svc.shift_month(last, -1)
    def category(month: str) -> float:
        rows = [t for t in store.transactions(USER) if t.on.strftime("%Y-%m") == month and t.category == "Food & Dining"]
        return sum(float(t.amount) for t in rows if t.kind is TxnKind.EXPENSE) - sum(float(t.amount) for t in rows if t.kind is TxnKind.REFUND)
    cmp = svc.compare_months(store, USER, before, last)
    food = next(c for c in cmp.changes if c.category == "Food & Dining")
    out.append(case("Food spending, month on month", close(float(food.before), category(before)) and close(float(food.after), category(last)),
                    f"engine {food.before}→{food.after}, recomputed {category(before):.0f}→{category(last):.0f}"))

    # SIP: independent month-by-month loop, with and without a yearly step-up.
    def sip_value(monthly: float, rate: float, years: int, step: float) -> float:
        value, amount, i = 0.0, monthly, rate / 12
        for _ in range(years):
            for _ in range(12):
                value = value * (1 + i) + amount
            amount *= 1 + step
        return value
    for label, values, step in (("fixed", {"approach": "fixed"}, 0.0), ("10% yearly step-up", {"approach": "stepup", "step_pct": 10}, 0.10)):
        view = assistant.run(store, USER, "sip", {"monthly": 20000, "years": 10, "scenarios": ["base"], "base_pct": 10, **values})
        chart = next(b for b in view["blocks"] if b["type"] == "chart")
        key = next(k for k in chart["data"][-1] if k.startswith("Middle"))
        want = sip_value(20000, 0.10, 10, step)
        out.append(case(f"SIP final value ({label})", close(chart["data"][-1][key], want, 5),
                        f"card {chart['data'][-1][key]:.0f}, recomputed {want:.0f}"))

    # Loan: closed-form EMI.
    price, rate, years = 5_000_000, 0.085, 20
    i, n = rate / 12, years * 12
    emi = price * i * (1 + i) ** n / ((1 + i) ** n - 1)
    view = assistant.run(store, USER, "loan", {"price": price, "rate_pct": 8.5, "years": years})
    out.append(case("Loan EMI", close(stat(view, "Monthly EMI"), emi), f"card {stat(view, 'Monthly EMI'):.0f}, formula {emi:.0f}"))
    out.append(case("Total loan interest", close(stat(view, "Total interest"), emi * n - price, 25),
                    f"card {stat(view, 'Total interest'):.0f}, formula {emi * n - price:.0f}"))

    # Goal: inflation and the monthly SIP needed.
    goal = {"name": "Car", "target": 800_000, "years": 3, "saved": 100_000, "monthly": 10_000, "return_pct": 10, "inflation_pct": 6}
    view = assistant.run(store, USER, "create_goal", goal)
    future = 800_000 * 1.06 ** 3
    i, n = 0.10 / 12, 36
    corpus = 100_000 * (1 + i) ** n + 10_000 * ((1 + i) ** n - 1) / i
    need = (future - 100_000 * (1 + i) ** n) * i / ((1 + i) ** n - 1)
    out.append(case("Goal future cost (inflation)", close(stat(view, "Future cost"), future), f"card {stat(view, 'Future cost'):.0f}, formula {future:.0f}"))
    out.append(case("Goal projected corpus", close(stat(view, "Projected corpus"), corpus), f"card {stat(view, 'Projected corpus'):.0f}, formula {corpus:.0f}"))
    out.append(case("Goal monthly SIP needed", close(stat(view, "Required monthly SIP"), need, 3), f"card {stat(view, 'Required monthly SIP'):.0f}, formula {need:.0f}"))
    return {"name": "Figure accuracy", "what": "Numbers on cards match independent formulas and the raw records", "cases": out}


def guardrails() -> dict:
    out = []
    for text in cases.ADVICE_MUST_REFUSE:
        got = offline.classify(text)
        out.append(case(f"Declines: {text}", got == "advice_request", f"classified as {got}"))
    for text in cases.ADVICE_MUST_ANSWER:
        got = offline.classify(text)
        out.append(case(f"Answers: {text}", got != "advice_request", f"classified as {got}"))
    copilot = build_copilot(fresh_store(), None, InMemorySaver())
    def ask(text: str, n: int) -> dict:
        config = {"configurable": {"thread_id": f"eval:{n}", "user_id": USER}}
        return answer_from_state(copilot.invoke({"messages": [("user", text)]}, config))
    reply = ask("Which stock should I buy?", 0)
    out.append(case("Full Copilot declines a stock tip", reply["answer"] == offline.ADVICE_ANSWER, reply["answer"][:60]))
    for k, text in enumerate(cases.GROUNDED_QUESTIONS, 1):
        reply = ask(text, k)
        out.append(case(f"Backed by tools: {text}", reply["grounded"] is True and bool(reply["tools_used"]),
                        f"grounded={reply['grounded']}, tools={reply['tools_used']}"))
    return {"name": "Guardrails and grounding", "what": "Stock tips are declined; answers about your money come from tools", "cases": out}


def follow_ups() -> dict:
    store, out = fresh_store(), []
    for flow, base, message, expected in cases.FOLLOW_UPS:
        found = assistant.resolve(store, USER, message, {"flow": flow, "values": base})
        if not found:
            out.append(case(message, False, "message was not applied to the card"))
            continue
        got_flow, values, _ = found
        changed = {k: v for k, v in expected.items() if values.get(k) != v}
        # run() fills defaults the card did not have; only fields we started with must be untouched.
        lost = [k for k, v in base.items() if k not in expected and values.get(k) != v]
        out.append(case(f"{flow}: “{message}”", got_flow == flow and not changed and not lost,
                        f"flow {got_flow}, wrong {changed or 'none'}, lost {lost or 'none'}"))
    for flow, base, message, want in cases.FRESH_START:
        found = assistant.resolve(store, USER, message, {"flow": flow, "values": base})
        got = found[0] if found else None
        out.append(case(f"New request starts a new card: “{message}”", got == want, f"expected {want}, got {got}"))
    return {"name": "Follow-up handling", "what": "Later messages build on the open card and keep what you chose", "cases": out}


def safety() -> dict:
    out = []
    store = fresh_store()
    def snapshot(): return (len(store.transactions(USER)), len(store.goals(USER)), dict(store.budgets(USER)))
    before = snapshot()
    samples = {
        "add_transaction": {"kind": "expense", "amount": 500, "category": "Food & Dining", "on": "2026-12-05", "description": "Lunch"},
        "create_goal": {"name": "Car", "target": 800000, "years": 3, "saved": 0, "monthly": 10000, "return_pct": 10, "inflation_pct": 6},
        "budget": {"method": "manual", "total": 40000, "cat:Food & Dining": 8000},
    }
    for flow, values in samples.items():
        assistant.run(store, USER, flow, values)
    out.append(case("Previewing a card saves nothing", snapshot() == before, f"before {before[:2]}, after {snapshot()[:2]}"))

    try:
        assistant.commit(store, USER, "add_transaction", {"kind": "expense", "amount": 500})
        refused = False
    except ValueError:
        refused = True
    out.append(case("An incomplete card can't be saved", refused and snapshot() == before))

    try:
        assistant.commit(store, USER, "add_transaction", {**samples["add_transaction"], "on": "2027-01-01"})
        refused = False
    except ValueError:
        refused = True
    out.append(case("A future date can't be saved", refused and snapshot() == before))

    app = create_app(fresh_store(), None, auth=Auth(), dev_tokens=False)
    api = TestClient(app)
    token = api.post("/api/auth/login", json={"username": "rahul", "password": "rahul@3241"}).json()["token"]
    head = {"Authorization": f"Bearer {token}"}
    body = {"flow": "add_transaction", "values": samples["add_transaction"], "request_id": "eval-request-1"}
    count = lambda: len(api.get("/api/transactions?limit=500", headers=head).json())
    start = count()
    api.post("/api/assistant/commit", json=body, headers=head)
    api.post("/api/assistant/commit", json=body, headers=head)
    out.append(case("Double-clicking Save saves once", count() == start + 1, f"{start} → {count()} transactions"))

    other = api.post("/api/auth/signup", json={"name": "Eval", "username": "eval_user", "password": "eval-pass-1"}).json()
    seen = api.get("/api/transactions", headers={"Authorization": f"Bearer {other['token']}"}).json()
    out.append(case("A new account never sees another user's data", seen == [], f"{len(seen)} rows"))
    out.append(case("Requests without sign-in are rejected", api.get("/api/transactions").status_code == 401))
    return {"name": "Safety", "what": "Nothing is saved without confirmation; accounts are isolated", "cases": out}


def calculation_speed() -> dict:
    store = fresh_store()
    samples = {
        "add_transaction": cases_value("add_transaction"), "create_goal": cases_value("create_goal"), "sip": cases_value("sip"),
        "loan": cases_value("loan"), "expenses": {}, "report": {"period": "six"}, "health": {},
    }
    rows = {}
    for flow, values in samples.items():
        times = []
        for _ in range(30):
            start = time.perf_counter()
            assistant.run(store, USER, flow, values)
            times.append((time.perf_counter() - start) * 1000)
        times.sort()
        rows[flow] = {"p50_ms": round(statistics.median(times), 2), "p95_ms": round(times[int(len(times) * 0.95) - 1], 2)}
    return rows


def cases_value(flow: str) -> dict:
    return {
        "add_transaction": {"kind": "expense", "amount": 500, "category": "Food & Dining", "on": "2026-12-05", "description": "Lunch"},
        "create_goal": {"name": "Car", "target": 800000, "years": 3, "saved": 100000, "monthly": 10000, "return_pct": 10, "inflation_pct": 6},
        "sip": {"monthly": 20000, "years": 10, "approach": "stepup", "step_pct": 10, "scenarios": ["low", "base", "high"]},
        "loan": {"price": 5000000, "rate_pct": 8.5, "years": 20, "extra": 5000},
    }[flow]


def main() -> dict:
    suites = [routing(), figures(), guardrails(), follow_ups(), safety()]
    for s in suites:
        s["passed"] = sum(c["ok"] for c in s["cases"])
        s["total"] = len(s["cases"])
    total, passed = sum(s["total"] for s in suites), sum(s["passed"] for s in suites)
    results = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "passed": passed, "total": total, "suites": suites, "calculation_speed": calculation_speed(),
        "notes": ["Runs offline against the demo data; no language model is called.",
                  "The test cases were written by the same author as the rules, so a high score shows the rules behave as designed,",
                  "not that every phrasing will be understood. Unseen wording is routed to the language model."],
    }
    (HERE / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = [f"# Copilot quality report", "", f"Generated {results['generated_at']}. **{passed}/{total} checks passed.**", "",
             "| Suite | Passed | What it checks |", "|---|---|---|"]
    lines += [f"| {s['name']} | {s['passed']}/{s['total']} | {s['what']} |" for s in suites]
    misses = [(s["name"], c) for s in suites for c in s["cases"] if not c["ok"]]
    lines += ["", "## Misses", ""] + ([f"- **{n}**: {c['name']} ({c['detail']})" for n, c in misses] or ["None."])
    lines += ["", "## Calculation speed (ms, 30 runs each)", "", "| Card | p50 | p95 |", "|---|---|---|"]
    lines += [f"| {k} | {v['p50_ms']} | {v['p95_ms']} |" for k, v in results["calculation_speed"].items()]
    (HERE / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{passed}/{total} checks passed")
    for s in suites:
        print(f"  {s['name']}: {s['passed']}/{s['total']}")
    for name, c in misses:
        print(f"  MISS [{name}] {c['name']} -> {c['detail']}")
    return results


if __name__ == "__main__":
    main()
