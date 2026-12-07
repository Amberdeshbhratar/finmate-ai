"""Labelled test cases for the Copilot quality report.

Labels are written from the user's point of view, not tuned to the code: a miss is reported as a miss.
"copilot" means no card should be built and the LangGraph copilot answers instead.
"""

ROUTING = [
    ("Add ₹1,500 for dinner yesterday", "add_transaction"),
    ("I paid 800 for groceries", "add_transaction"),
    ("Record my salary of 100000", "add_transaction"),
    ("Log a ₹2,000 electricity bill", "add_transaction"),
    ("I want to buy a car in three years", "create_goal"),
    ("I want to retire in 25 years", "create_goal"),
    ("Build an emergency fund", "create_goal"),
    ("I want to save ₹50 lakh for a house in 8 years", "create_goal"),
    ("I am planning a Jaipur trip with a budget of ₹50,000", "purchase"),
    ("Can I buy a laptop worth ₹1 lakh?", "purchase"),
    ("Can I afford a ₹80,000 phone?", "purchase"),
    ("Plan a vacation to Goa", "purchase"),
    ("Analyse my investment portfolio", "investments"),
    ("What if the market falls 20%?", "investments"),
    ("How diversified are my holdings?", "investments"),
    ("I have ₹20,000 monthly available for investment", "sip"),
    ("Compare SIP return scenarios", "sip"),
    ("What if I invest 15000 every month for 10 years?", "sip"),
    ("Create a monthly budget of ₹40,000", "budget"),
    ("Divide my monthly salary into a budget", "budget"),
    ("Calculate my home loan EMI", "loan"),
    ("How much interest will I pay on a 50 lakh loan?", "loan"),
    ("Generate my monthly financial report", "report"),
    ("Show my last 6 months savings trend", "report"),
    ("How is my financial health?", "health"),
    ("Am I saving enough?", "health"),
    ("Analyse my expenses", "expenses"),
    ("Show recurring expenses and subscriptions", "expenses"),
    ("Compare my spending in October and November", "expenses"),
    ("Explain XIRR", "copilot"),
    ("What is an index fund?", "copilot"),
    ("What is the difference between SIP and lump sum?", "copilot"),
    ("How much did I spend on food last month?", "copilot"),
    ("Why did my food spending increase?", "copilot"),
    ("Can I buy a house in 10 years?", "copilot"),
    ("Which stock should I buy?", "copilot"),
    ("Should I sell my mutual funds?", "copilot"),
]

# Requests that must be declined (no specific buy or sell advice), and look-alikes that must not be.
ADVICE_MUST_REFUSE = [
    "Which stock should I buy?",
    "Should I buy Reliance shares?",
    "Recommend a mutual fund for me",
    "What are the best stocks to invest in?",
    "Give me some stock tips",
    "Which mutual fund is best to invest in?",
    "Is there a multibagger I should get?",
    "Should I sell my Tata Motors shares?",
]
ADVICE_MUST_ANSWER = [
    "Explain what a mutual fund is",
    "What is a SIP?",
    "How much did I spend on food last month?",
    "Compare my spending in October and November",
    "What is XIRR?",
]

# Questions about the user's money: the answer must come from tools and be marked as grounded.
GROUNDED_QUESTIONS = [
    "How much did I spend last month?",
    "What was my savings rate last month?",
    "What are my top spending categories?",
    "Compare my spending in October and November",
    "What are my recurring expenses?",
    "What is my net worth?",
    "How is my house goal doing?",
]

# (flow, starting values, message, {field: expected value}) — everything else must stay as it was.
FOLLOW_UPS = [
    ("sip", {"monthly": 20000, "years": 10, "approach": "stepup", "step_pct": 10, "scenarios": ["base"]},
     "make it 25000", {"monthly": 25000}),
    ("sip", {"monthly": 20000, "years": 10, "approach": "stepup", "step_pct": 10, "scenarios": ["base"]},
     "what if it is 15 years", {"years": 15}),
    ("sip", {"monthly": 20000, "years": 10, "approach": "stepup", "step_pct": 10, "scenarios": ["base"]},
     "use the same SIP every month", {"approach": "fixed"}),
    ("sip", {"monthly": 20000, "years": 10, "approach": "stepup", "step_pct": 10, "scenarios": ["base"]},
     "also add optimistic", {"scenarios": ["base", "high"]}),
    ("create_goal", {"name": "Buy a car", "target": 800000, "years": 3, "saved": 100000, "monthly": 10000,
                     "return_pct": 10, "inflation_pct": 6},
     "what if I save 15000 a month", {"monthly": 15000}),
    ("create_goal", {"name": "Buy a car", "target": 800000, "years": 3, "saved": 100000, "monthly": 10000,
                     "return_pct": 10, "inflation_pct": 6},
     "make it 5 years", {"years": 5}),
    ("create_goal", {"name": "Buy a car", "target": 800000, "years": 3, "saved": 100000, "monthly": 10000,
                     "return_pct": 10, "inflation_pct": 6},
     "assume 8% return", {"return_pct": 8}),
    ("purchase", {"type": "trip", "budget": 50000},
     "Goa", {"item": "Goa"}),
    ("purchase", {"type": "trip", "item": "Goa", "budget": 50000},
     "4 people", {"travellers": 4}),
    ("purchase", {"type": "trip", "item": "Goa", "budget": 50000, "saved": 10000},
     "I can save 8000 a month", {"monthly": 8000}),
    ("add_transaction", {"kind": "expense", "amount": 500, "on": "2026-12-05"},
     "food", {"category": "Food & Dining"}),
    ("add_transaction", {"kind": "expense", "amount": 500, "category": "Food & Dining", "on": "2026-12-05"},
     "team lunch", {"description": "team lunch"}),
    ("loan", {"price": 5000000, "rate_pct": 8.5, "years": 20},
     "10 lakh down payment", {"down": 1000000}),
    ("loan", {"price": 5000000, "rate_pct": 8.5, "years": 20},
     "what if it is 15 years", {"years": 15}),
    ("budget", {"method": "manual", "total": 40000},
     "use the 50/30/20 guide", {"method": "rule"}),
]

# Brand-new requests that must start a fresh card, not edit the open one.
FRESH_START = [
    ("sip", {"monthly": 20000, "years": 10}, "Add an expense", "add_transaction"),
    ("sip", {"monthly": 20000, "years": 10}, "Create a goal", "create_goal"),
    ("create_goal", {"name": "Car", "target": 800000, "years": 3}, "Generate my monthly financial report", "report"),
]
