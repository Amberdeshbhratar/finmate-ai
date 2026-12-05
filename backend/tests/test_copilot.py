import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from conftest import TODAY, ScriptedLLM, tool_call
from finmate import services as svc
from finmate.copilot import offline
from finmate.copilot.graph import UNGROUNDED_ANSWER, answer_from_state, build_copilot


def cfg(user="rahul", thread="t"):
    return {"configurable": {"thread_id": f"{user}:{thread}", "user_id": user}}


def ask(graph, text, user="rahul", thread="t"):
    return answer_from_state(graph.invoke({"messages": [("user", text)]}, cfg(user, thread)))


# --- services --------------------------------------------------------------

def test_inr_indian_grouping():
    assert svc.inr(12949290) == "₹1,29,49,290"
    assert svc.inr(999) == "₹999"
    assert svc.inr(-150000) == "-₹1,50,000"
    assert svc.inr("1234.5", paise=True) == "₹1,234.50"


@pytest.mark.parametrize("text,expected", [
    ("compare november and december", ["2026-11", "2026-12"]),
    ("how much last month", ["2026-11"]),
    ("spending in march", ["2026-03"]),
    ("what about 2025-07 vs this month", ["2025-07", "2026-12"]),
    ("may I see my spending", []),
])
def test_resolve_months(text, expected):
    assert svc.resolve_months(text, TODAY) == expected


def test_recurring_finds_bills_not_variable_spend(store):
    names = {r["description"] for r in svc.find_recurring(store.transactions("rahul"))}
    assert {"House rent", "Netflix", "Spotify", "Electricity bill"} <= names
    assert "Swiggy" not in names and "Groceries - BigBasket" not in names


def test_insight_only_states_what_data_shows(store):
    lines = svc.insights(store, "rahul")
    assert any("Food & Dining rose 18%" in line for line in lines)


# --- offline intent & parsing ---------------------------------------------

@pytest.mark.parametrize("q,intent", [
    ("How much did I spend last month?", "expense"),
    ("Why did my expenses increase?", "expense"),
    ("Am I saving enough?", "expense"),
    ("What is my net worth?", "expense"),
    ("Can I buy a house in 10 years?", "goal_planning"),
    ("What SIP do I need for a ₹1 crore target?", "goal_planning"),
    ("What if I increase my monthly investment to ₹50,000?", "goal_planning"),
    ("How much money will I have at retirement?", "goal_planning"),
    ("Explain XIRR", "general"),
    ("What is an index fund?", "general"),
    ("Which stock should I buy?", "advice_request"),
    ("Analyse my investment portfolio", "unsupported"),
])
def test_offline_intent(q, intent):
    assert offline.classify(q) == intent


def test_follow_up_keeps_previous_intent():
    assert offline.classify("what about ₹60,000?", previous="goal_planning") == "goal_planning"


def test_parse_goal_overrides():
    assert offline.parse_goal_overrides("₹1.2 crore house in 15 years at 12% returns with 7% inflation") == {
        "target_cost": 12_000_000.0, "years": 15, "annual_return_pct": 12.0, "annual_inflation_pct": 7.0}
    assert offline.parse_goal_overrides("increase my monthly investment to ₹50,000") == {"monthly_investment": 50000.0}
    assert offline.parse_goal_overrides("invest 60k") == {"monthly_investment": 60000.0}
    assert offline.parse_goal_overrides("savings of 5 lakh") == {"current_savings": 500000.0}


# --- offline graph end to end ---------------------------------------------

@pytest.fixture
def offline_graph(store):
    return build_copilot(store, None, InMemorySaver())


def test_offline_expense_answer_is_grounded(offline_graph):
    r = ask(offline_graph, "How much did I spend last month?")
    assert r["intent"] == "expense" and r["grounded"] is True
    assert r["tools_used"] == ["get_monthly_summary"]
    assert "₹40,000" in r["answer"] and "60%" in r["answer"]


def test_offline_house_plan_matches_engine(offline_graph):
    r = ask(offline_graph, "Can I buy a house in 10 years?")
    assert "₹2,14,90,172" in r["answer"] and "₹85,40,882" in r["answer"] and "₹91,694" in r["answer"]
    assert "not guaranteed" in r["answer"]


def test_offline_memory_carries_scenario_forward(offline_graph):
    ask(offline_graph, "Can I buy a house in 10 years?")
    ask(offline_graph, "What if I invest ₹60,000 monthly?")
    r = ask(offline_graph, "And over 15 years?")
    assert "₹60,000/month" in r["answer"] and "15 years" in r["answer"] and "on track" in r["answer"]


def test_threads_are_isolated_per_user(offline_graph):
    ask(offline_graph, "Can I buy a house in 10 years?", user="rahul", thread="shared")
    r = ask(offline_graph, "How much did I spend last month?", user="priya", thread="shared")
    assert "₹12,000" in r["answer"] and "₹40,000" not in r["answer"]
    msgs = offline_graph.get_state(cfg("priya", "shared")).values["messages"]
    assert not any("house" in str(m.content).lower() for m in msgs)


def test_advice_is_declined(offline_graph):
    r = ask(offline_graph, "Which stock should I buy?")
    assert r["intent"] == "advice_request" and r["tools_used"] == []
    assert "SEBI" in r["answer"]


# --- LLM path with a scripted model ---------------------------------------

def test_llm_tool_loop_uses_authenticated_user(store):
    llm = ScriptedLLM(intents=["expense"], script=[
        tool_call("get_monthly_summary", {"month": "2026-11"}),
        AIMessage("You spent ₹40,000 in November 2026."),
    ])
    g = build_copilot(store, llm, InMemorySaver())
    r = ask(g, "How much did I spend last month?")
    assert r["grounded"] is True and r["tools_used"] == ["get_monthly_summary"]
    tool_msg = next(m for m in llm.seen[-1] if isinstance(m, ToolMessage))
    assert json.loads(tool_msg.content)["expenses"] == "₹40,000"   # Rahul's data, from config
    assert "get_monthly_summary" in llm.bound_tools[0] and "plan_goal_scenario" not in llm.bound_tools[0]


def test_llm_answer_without_tools_is_blocked(store):
    llm = ScriptedLLM(intents=["expense"], script=[AIMessage("You spent about ₹55,000 last month.")])
    r = ask(build_copilot(store, llm, InMemorySaver()), "How much did I spend last month?")
    assert r["grounded"] is False and r["answer"] == UNGROUNDED_ANSWER


def test_llm_recovers_from_tool_error(store):
    llm = ScriptedLLM(intents=["expense"], script=[
        tool_call("get_monthly_summary", {"month": "November"}, 1),
        tool_call("get_monthly_summary", {"month": "2026-11"}, 2),
        AIMessage("You spent ₹40,000."),
    ])
    r = ask(build_copilot(store, llm, InMemorySaver()), "How much did I spend in November?")
    error = next(m for m in llm.seen[1] if isinstance(m, ToolMessage))
    assert error.status == "error" and "YYYY-MM" in error.content
    assert r["grounded"] is True and r["tools_used"] == ["get_monthly_summary", "get_monthly_summary"]


def test_llm_goal_answer_gets_disclaimer(store):
    llm = ScriptedLLM(intents=["goal_planning"], script=[
        tool_call("plan_goal_scenario", {"goal_id": "house", "monthly_investment": 60000}),
        AIMessage("With ₹60,000/month your gap shrinks to ₹64,92,432."),
    ])
    r = ask(build_copilot(store, llm, InMemorySaver()), "What if I invest 60k?")
    assert r["answer"].startswith("With ₹60,000/month") and "not guaranteed" in r["answer"]


def test_model_cannot_choose_the_user(store):
    from finmate.copilot.tools import build_tools
    schema = build_tools(store)["get_monthly_summary"].tool_call_schema.model_json_schema()
    assert set(schema["properties"]) == {"month"}


def test_tool_accepts_numbers_sent_as_text(store):
    from finmate.copilot.tools import build_tools
    out = build_tools(store)["plan_goal_scenario"].invoke({"monthly_investment": "60,000", "years": "10"}, cfg())
    assert json.loads(out)["projected_corpus"] == "14997740.22"


def test_model_gets_preformatted_money_but_raw_rates(store):
    llm = ScriptedLLM(intents=["goal_planning"], script=[tool_call("plan_goal_scenario", {}), AIMessage("ok")])
    ask(build_copilot(store, llm, InMemorySaver()), "Can I buy a house?")
    data = json.loads(next(m for m in llm.seen[-1] if isinstance(m, ToolMessage)).content)
    assert data["future_cost"] == "₹2,14,90,172" and data["assumptions"]["annual_return"] == "0.10"


def test_provider_error_is_answered_not_raised(store):
    llm = ScriptedLLM(intents=["expense"], script=[])   # every model call raises
    r = ask(build_copilot(store, llm, InMemorySaver()), "How much did I spend?")
    assert "couldn't complete" in r["answer"] and r["grounded"] is False


def test_stock_tips_declined_even_if_router_would_not(store):
    llm = ScriptedLLM(intents=["goal_planning"], script=[])
    r = ask(build_copilot(store, llm, InMemorySaver()), "Which stock should I buy?")
    assert r["intent"] == "advice_request" and "SEBI" in r["answer"]
