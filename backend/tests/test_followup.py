"""Follow-up messages build on the card on screen; plans end with a pie chart."""
import pytest

from finmate import assistant
from finmate.store import Store, seed_demo


@pytest.fixture
def store():
    s = Store()
    seed_demo(s)
    return s


def card(flow, **values):
    return {"flow": flow, "values": values}


def resolve(store, text, current):
    found = assistant.resolve(store, "rahul", text, current)
    return found and found[:2]


SIP = card("sip", monthly=20000, years=10, approach="stepup", step_pct=10, scenarios=["base"])
GOAL = card("create_goal", name="Buy a car", target=800000, years=3, saved=100000, monthly=10000,
            return_pct=10, inflation_pct=6)


def test_selections_are_kept_when_one_thing_changes(store):
    flow, values = resolve(store, "make the monthly 25000", SIP)
    assert flow == "sip" and values["monthly"] == 25000
    assert values["approach"] == "stepup" and values["scenarios"] == ["base"] and values["years"] == 10


@pytest.mark.parametrize("text,name,expected", [
    ("what if it is 15 years", "years", 15),
    ("use the same SIP every month", "approach", "fixed"),
    ("also add optimistic", "scenarios", ["base", "high"]),
])
def test_follow_up_changes(store, text, name, expected):
    assert resolve(store, text, SIP)[1][name] == expected


def test_goal_follow_up(store):
    values = resolve(store, "what if I save 15000 a month", GOAL)[1]
    assert values["monthly"] == 15000 and values["target"] == 800000


def test_typed_answer_fills_the_open_question(store):
    flow, values = resolve(store, "Goa", card("purchase", type="trip", budget=50000))
    assert flow == "purchase" and values["item"] == "Goa" and values["budget"] == 50000


def test_new_requests_and_questions_start_fresh(store):
    assert resolve(store, "Add an expense", SIP)[0] == "add_transaction"
    assert resolve(store, "Create a goal", SIP) == ("create_goal", assistant.detect("Create a goal", store.today)[1])
    assert resolve(store, "Explain XIRR", SIP) is None
    assert resolve(store, "thanks", card("purchase", type="trip")) is None


def test_card_can_become_a_goal(store):
    flow, values = resolve(store, "make this a goal", card("purchase", item="Laptop", budget=100000, saved=20000))
    assert flow == "create_goal" and values["target"] == 100000 and values["name"] == "Laptop"


@pytest.mark.parametrize("flow,values", [
    ("create_goal", GOAL["values"]), ("sip", SIP["values"]),
    ("loan", {"price": 5000000, "rate_pct": 8.5, "years": 20}), ("health", {}), ("plan", {}),
    ("purchase", {"type": "purchase", "item": "Laptop", "budget": 100000, "when": "2027-06-01",
                  "saved": 20000, "monthly": 5000}),
    ("add_transaction", {"kind": "expense", "amount": 500, "category": "Food & Dining",
                         "on": "2026-01-05", "description": "Dinner"}),
])
def test_planning_answers_include_a_pie_chart(store, flow, values):
    blocks = assistant.run(store, "rahul", flow, values)["blocks"]
    assert any(b["type"] == "chart" and b["kind"] == "donut" for b in blocks)


def test_summarise_is_detected(store):
    assert assistant.detect("Summarise my plan", store.today)[0] == "plan"


def test_description_that_mentions_a_category_word(store):
    current = card("add_transaction", kind="expense", amount=500, category="Food & Dining", on="2026-01-05")
    assert resolve(store, "team lunch", current)[1]["description"] == "team lunch"
