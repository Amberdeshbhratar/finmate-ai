import json

import pytest
from fastapi.testclient import TestClient

from finmate.api import create_app

RAHUL = {"Authorization": "Bearer demo-rahul"}
PRIYA = {"Authorization": "Bearer demo-priya"}


@pytest.fixture
def client(store):
    return TestClient(create_app(store, llm=None))


def test_requires_auth(client):
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/dashboard", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_dashboard(client):
    d = client.get("/api/dashboard", headers=RAHUL).json()
    assert d["month"] == "2026-11"
    assert d["summary"]["income"] == "100000.00" and d["summary"]["expenses"] == "40000.00"
    assert d["summary"]["savings_rate"] == "60.00"
    assert d["net_worth"] == "1000000.00" and d["investment_value"] == "500000"
    assert d["goals"][0]["plan"]["funding_gap"] == "8540881.92"
    assert any("Food & Dining rose 18%" in i for i in d["insights"])


def test_cashflow(client):
    rows = client.get("/api/analytics/cashflow?months=4", headers=RAHUL).json()
    assert [r["month"] for r in rows] == ["2026-08", "2026-09", "2026-10", "2026-11"]
    assert rows[0]["transaction_count"] == 0 and rows[-1]["expenses"] == "40000.00"


def test_bad_month_is_422(client):
    assert client.get("/api/dashboard?month=Nov", headers=RAHUL).status_code == 422


def test_transaction_crud_and_isolation(client):
    body = {"on": "2026-12-03", "description": "Chai", "category": "Food & Dining", "kind": "expense", "amount": "40"}
    created = client.post("/api/transactions", json=body, headers=RAHUL)
    assert created.status_code == 201
    tid = created.json()["id"]
    assert client.delete(f"/api/transactions/{tid}", headers=PRIYA).status_code == 404   # not hers
    assert any(t["id"] == tid for t in client.get("/api/transactions?month=2026-12", headers=RAHUL).json())
    assert client.get("/api/transactions?month=2026-12", headers=PRIYA).json() == []
    assert client.delete(f"/api/transactions/{tid}", headers=RAHUL).status_code == 204


def test_transaction_validation(client):
    bad = {"on": "2026-12-03", "description": "x", "category": "Food", "kind": "expense", "amount": "-5"}
    assert client.post("/api/transactions", json=bad, headers=RAHUL).status_code == 422


def test_goal_plan_endpoint(client):
    r = client.post("/api/goals/plan", headers=RAHUL, json={
        "current_cost": 12000000, "years": 10, "monthly_investment": 50000, "current_savings": 1000000,
        "annual_return_pct": 10, "annual_inflation_pct": 6})
    assert r.json()["projected_corpus"] == "12949290.44"
    proj = r.json()["projection"]
    assert len(proj) == 11 and proj[0]["projected_corpus"] == "1000000.00"
    assert proj[-1] == {"year": 10, "projected_corpus": "12949290.44", "target_cost": "21490172.36"}
    assert client.post("/api/goals/plan", headers=RAHUL, json={
        "current_cost": 1, "years": 0, "monthly_investment": 1,
        "annual_return_pct": 10, "annual_inflation_pct": 6}).status_code == 422


def test_chat_and_history(client):
    r = client.post("/api/copilot/chat", headers=RAHUL, json={"message": "Where am I spending the most?"}).json()
    assert r["mode"] == "offline" and r["grounded"] is True and "Rent" in r["answer"]
    hist = client.get("/api/copilot/history", headers=RAHUL).json()
    assert [h["role"] for h in hist] == ["user", "assistant"]
    assert client.get("/api/copilot/history", headers=PRIYA).json() == []


def _events(raw: str) -> list[tuple[str, dict]]:
    out = []
    for block in raw.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def test_stream_emits_steps_then_answer(client):
    for q in ("Can I buy a house in 10 years?", "What if I invest ₹60,000 monthly?"):
        with client.stream("POST", "/api/copilot/stream", headers=RAHUL, json={"message": q}) as resp:
            events = _events(resp.read().decode())
    names = [e for e, _ in events]
    assert names == ["intent", "tool_call", "tool_result", "answer", "done"]   # no replay of turn 1
    assert events[1][1]["args"]["monthly_investment"] == 60000.0
    assert "₹60,000/month" in events[3][1]["answer"]
