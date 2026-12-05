import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from finmate import assistant
from finmate.api import create_app
from finmate.calc import loan_emi, loan_schedule, stepup_sip, sip_future_value

AUTH = {"Authorization": "Bearer demo-rahul"}


def test_engine_loan_and_stepup():
    assert loan_emi(1_000_000, "0.12", 12) == Decimal("88848.79")
    assert loan_emi(1200, 0, 12) == Decimal("100.00")
    run = loan_schedule(1_000_000, "0.12", 12)
    assert run["months"] == 12 and run["yearly_balance"][-1] == 0
    assert loan_schedule(1_000_000, "0.12", 120, 5000)["months"] < 120
    assert stepup_sip(1000, "0.12", 3)[-1]["value"] == sip_future_value(1000, "0.12", 36)
    assert stepup_sip(1000, 0, 2, "0.10")[-1]["invested"] == Decimal("25200.00")


@pytest.mark.parametrize("text,flow", [
    ("Add an expense of ₹1,500 for dinner.", "add_transaction"),
    ("I received my salary of ₹80,000.", "add_transaction"),
    ("Add ₹5,000 for shopping.", "add_transaction"),
    ("I paid ₹15,000 for rent.", "add_transaction"),
    ("Show my expenses from last month.", "expenses"),
    ("I want to buy a house worth ₹1.2 crore in 10 years.", "create_goal"),
    ("Help me save ₹2 lakh for a vacation.", "purchase"),
    ("Create a retirement goal.", "create_goal"),
    ("I want to buy a car in three years.", "create_goal"),
    ("Help me build an emergency fund of ₹3 lakh.", "create_goal"),
    ("I am planning a Jaipur trip with a budget of ₹50,000. Help me plan it.", "purchase"),
    ("Can I afford a Goa vacation next month?", "purchase"),
    ("Can I buy a laptop worth ₹1 lakh?", "purchase"),
    ("I want to purchase a car worth ₹12 lakh.", "purchase"),
    ("Analyse my investment portfolio.", "investments"),
    ("What happens if the market falls 20%?", "investments"),
    ("I have ₹20,000 monthly available for investment. Help me explore scenarios.", "sip"),
    ("What if I increase my SIP to ₹30,000?", "sip"),
    ("What happens if I increase my SIP by 10% every year?", "sip"),
    ("Create a monthly budget of ₹40,000.", "budget"),
    ("Set my food budget to ₹5,000.", "budget"),
    ("How should I divide my monthly salary?", "budget"),
    ("Where am I spending the most?", "expenses"),
    ("Find recurring expenses.", "expenses"),
    ("Analyse my overall financial health.", "health"),
    ("Calculate my net worth.", "health"),
    ("Calculate my home loan EMI.", "loan"),
    ("Generate my monthly financial report.", "report"),
    ("Compare my last six months.", "report"),
])
def test_requests_are_recognised(store, text, flow):
    found = assistant.detect(text, store.today)
    assert found and found[0] == flow
    assistant.run(store, "rahul", *found)       # every detected request renders without error


@pytest.mark.parametrize("text", ["Explain XIRR", "Which stock should I buy?", "What is an index fund?"])
def test_other_questions_stay_with_the_copilot(store, text):
    assert assistant.detect(text, store.today) is None


def test_known_details_are_not_asked_again(store):
    _, values = assistant.detect("Add ₹1,500 for dinner yesterday.", store.today)
    assert values == {"kind": "expense", "amount": 1500.0, "category": "Food & Dining",
                      "on": "2026-12-04", "description": "Dinner"}
    _, trip = assistant.detect("I am planning a Jaipur trip with a budget of ₹50,000", store.today)
    assert trip["item"] == "Jaipur" and trip["budget"] == 50000


def test_missing_amount_is_not_invented(store):
    view = assistant.run(store, "rahul", *assistant.detect("Add an expense for dinner", store.today))
    assert not view["ready"] and view["confirm"] is None and "amount" not in view["values"]


def test_nothing_is_saved_until_confirmed_and_only_once(store):
    client = TestClient(create_app(store, None))
    before = len(store.transactions("rahul"))
    stream = client.post("/api/copilot/stream", headers=AUTH, json={"message": "Add ₹1,500 for dinner", "conversation_id": "a"})
    answer = json.loads(stream.text.split("event: answer\ndata: ")[1].split("\n\n")[0])
    assert answer["ui"]["confirm"] and len(store.transactions("rahul")) == before
    body = {"flow": "add_transaction", "values": answer["ui"]["values"], "request_id": answer["ui"]["request_id"]}
    for _ in range(2):
        assert client.post("/api/assistant/commit", headers=AUTH, json=body).status_code == 200
    assert len(store.transactions("rahul")) == before + 1
    history = client.get("/api/copilot/history?conversation_id=a", headers=AUTH).json()
    assert history[1]["ui"]["flow"] == "add_transaction"


def test_goal_and_budget_save_for_the_right_user(store):
    client = TestClient(create_app(store, None))
    goal = {"name": "Car", "target": 1200000, "years": 3, "saved": 100000, "monthly": 20000, "return_pct": 10, "inflation_pct": 6}
    r = client.post("/api/assistant/commit", headers=AUTH, json={"flow": "create_goal", "values": goal, "request_id": "goal-001"})
    assert r.status_code == 200 and store.goals("rahul")[-1].name == "Car"
    assert len(store.goals("priya")) == 0
    r = client.post("/api/assistant/commit", headers=AUTH, json={
        "flow": "budget", "values": {"method": "manual", "cat:Food & Dining": 5000}, "request_id": "budget-001"})
    assert r.status_code == 200 and store.budgets("rahul") == {"Food & Dining": Decimal("5000")}


def test_affordability_uses_cash_not_net_worth(store):
    view = assistant.run(store, "rahul", "purchase", {
        "type": "purchase", "item": "Car", "budget": 1_200_000, "when": "2027-01-01", "saved": 0, "monthly": 0})
    money = next(b for b in view["blocks"] if b["type"] == "table")
    assert money["rows"][0][1] == "₹6,50,000"


def test_bad_values_are_rejected(store):
    client = TestClient(create_app(store, None))
    r = client.post("/api/assistant/run", headers=AUTH, json={"flow": "sip", "values": {
        "monthly": -5, "years": 10, "approach": "fixed", "scenarios": ["base"]}})
    assert r.status_code == 422
    assert client.post("/api/assistant/run", json={"flow": "health"}).status_code == 401
