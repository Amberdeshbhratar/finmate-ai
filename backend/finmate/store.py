"""In-memory, user-scoped data store with demo data.

Stands in for PostgreSQL until the persistence layer lands. The important
property carries over: every read and write takes the authenticated user_id,
and there is no method that returns another user's records.
"""
from __future__ import annotations

import itertools
import threading
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from finmate.calc import Txn, TxnKind


class Transaction(BaseModel):
    id: int
    on: date
    description: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=50)
    kind: TxnKind
    amount: Decimal = Field(gt=0, le=Decimal("10000000000"), decimal_places=2)
    source: str = "manual"          # "manual", "demo" or "csv:<filename>"

    def to_engine(self) -> Txn:
        return Txn(self.on, self.amount, self.kind, self.category)


class Asset(BaseModel):
    name: str
    category: str
    value: Decimal


class Liability(BaseModel):
    name: str
    balance: Decimal


class Goal(BaseModel):
    id: str
    name: str
    current_cost: Decimal          # in today's money
    years: int
    monthly_investment: Decimal
    current_savings: Decimal       # already earmarked for this goal
    annual_return: Decimal         # decimal, 0.10 == 10%
    annual_inflation: Decimal


@dataclass
class UserData:
    display_name: str
    transactions: list[Transaction] = field(default_factory=list)
    assets: list[Asset] = field(default_factory=list)
    liabilities: list[Liability] = field(default_factory=list)
    goals: list[Goal] = field(default_factory=list)
    budgets: dict[str, Decimal] = field(default_factory=dict)   # monthly limit per category


class UnknownUser(KeyError):
    pass


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


class Store:
    def __init__(self, today: date | None = None):
        self._today = today
        self._users: dict[str, UserData] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    @property
    def today(self) -> date:
        return self._today or date.today()

    def add_user(self, user_id: str, display_name: str) -> UserData:
        self._users[user_id] = UserData(display_name)
        return self._users[user_id]

    def _user(self, user_id: str) -> UserData:
        try:
            return self._users[user_id]
        except KeyError:
            raise UnknownUser(user_id) from None

    def profile(self, user_id: str) -> dict:
        return {"user_id": user_id, "display_name": self._user(user_id).display_name}

    # transactions -------------------------------------------------------
    def transactions(
        self, user_id: str, month: str | None = None,
        category: str | None = None, kind: TxnKind | None = None,
    ) -> list[Transaction]:
        out = self._user(user_id).transactions
        if month:
            out = [t for t in out if month_key(t.on) == month]
        if category:
            out = [t for t in out if t.category.lower() == category.lower()]
        if kind:
            out = [t for t in out if t.kind is kind]
        return sorted(out, key=lambda t: (t.on, t.id), reverse=True)

    def add_transaction(
        self, user_id: str, on: date, description: str, category: str,
        kind: TxnKind, amount: Decimal | int | str, source: str = "manual",
    ) -> Transaction:
        user = self._user(user_id)
        with self._lock:
            txn = Transaction(
                id=next(self._ids), on=on, description=description,
                category=category, kind=kind, amount=Decimal(str(amount)), source=source,
            )
            user.transactions.append(txn)
        return txn

    def delete_transaction(self, user_id: str, txn_id: int) -> bool:
        user = self._user(user_id)
        with self._lock:
            for i, t in enumerate(user.transactions):
                if t.id == txn_id:
                    del user.transactions[i]
                    return True
        return False

    # balance sheet & goals --------------------------------------------
    def assets(self, user_id: str) -> list[Asset]:
        return list(self._user(user_id).assets)

    def liabilities(self, user_id: str) -> list[Liability]:
        return list(self._user(user_id).liabilities)

    def goals(self, user_id: str) -> list[Goal]:
        return list(self._user(user_id).goals)

    def add_goal(self, user_id: str, **fields) -> Goal:
        user = self._user(user_id)
        with self._lock:
            goal = Goal(id=f"goal{next(self._ids)}", **fields)
            user.goals.append(goal)
        return goal

    def budgets(self, user_id: str) -> dict[str, Decimal]:
        return dict(self._user(user_id).budgets)

    def set_budgets(self, user_id: str, budgets: dict[str, Decimal]) -> None:
        self._user(user_id).budgets.update(budgets)

    def find_goal(self, user_id: str, hint: str | None) -> Goal | None:
        goals = self.goals(user_id)
        if not goals:
            return None
        if not hint:
            return goals[0]
        h = hint.lower()
        for g in goals:
            if g.id == h or h in g.name.lower() or g.id in h:
                return g
        return None


# ---------------------------------------------------------------------------
# Demo data
# ---------------------------------------------------------------------------

def _shift(today: date, months_back: int) -> tuple[int, int]:
    idx = today.year * 12 + today.month - 1 - months_back
    return idx // 12, idx % 12 + 1


# Three full months before "today". The latest month totals exactly
# ₹1,00,000 income and ₹40,000 expenses, and Food & Dining rises 18% over
# the month before, matching the product overview's demo.
_RAHUL_MONTHS = [
    {  # 3 months ago
        "food": [("Swiggy", 1500), ("Zomato", 1400), ("Dinner with friends", 2100), ("Third Wave Coffee", 1000)],
        "groceries": 3900, "transport": 2600,
        "shopping": [("Amazon order", 2100)], "refund": None,
    },
    {  # 2 months ago
        "food": [("Swiggy", 1800), ("Zomato", 1700), ("Birthday dinner", 2300), ("Third Wave Coffee", 1200)],
        "groceries": 4000, "transport": 2300,
        "shopping": [("Myntra order", 5200)], "refund": ("Myntra return", 1200),
    },
    {  # last month
        "food": [("Swiggy", 2100), ("Zomato", 1860), ("Team lunch", 2800), ("Third Wave Coffee", 1500)],
        "groceries": 4200, "transport": 2500,
        "shopping": [("Amazon order", 3674)], "refund": None,
    },
]


def seed_demo(store: Store) -> None:
    rahul = store.add_user("rahul", "Rahul")
    for back, m in zip((3, 2, 1), _RAHUL_MONTHS):
        y, mo = _shift(store.today, back)
        add = lambda day, desc, cat, kind, amt: store.add_transaction(  # noqa: E731
            "rahul", date(y, mo, day), desc, cat, kind, amt)
        add(1, "Monthly salary", "Salary", TxnKind.INCOME, 100000)
        add(2, "House rent", "Rent", TxnKind.EXPENSE, 18000)
        add(5, "SIP - Nifty 50 index fund", "Investments", TxnKind.INVESTMENT, 10000)
        add(6, "Transfer to savings account", "Transfer", TxnKind.TRANSFER, 20000)
        add(8, "Electricity bill", "Bills", TxnKind.EXPENSE, 1200)
        add(9, "Mobile recharge", "Bills", TxnKind.EXPENSE, 599)
        add(10, "Broadband internet", "Bills", TxnKind.EXPENSE, 799)
        add(12, "Netflix", "Subscriptions", TxnKind.EXPENSE, 649)
        add(12, "Spotify", "Subscriptions", TxnKind.EXPENSE, 119)
        add(14, "Groceries - BigBasket", "Groceries", TxnKind.EXPENSE, m["groceries"])
        add(16, "Metro and cabs", "Transport", TxnKind.EXPENSE, m["transport"])
        for i, (desc, amt) in enumerate(m["food"]):
            add(17 + i * 3, desc, "Food & Dining", TxnKind.EXPENSE, amt)
        for desc, amt in m["shopping"]:
            add(20, desc, "Shopping", TxnKind.EXPENSE, amt)
        if m["refund"]:
            add(25, m["refund"][0], "Shopping", TxnKind.REFUND, m["refund"][1])

    rahul.assets = [
        Asset(name="Savings account", category="Cash", value=Decimal("650000")),
        Asset(name="Indian stocks", category="Investments", value=Decimal("200000")),
        Asset(name="Mutual funds", category="Investments", value=Decimal("250000")),
        Asset(name="Other investments", category="Investments", value=Decimal("50000")),
    ]
    rahul.liabilities = [Liability(name="Car loan", balance=Decimal("150000"))]
    rahul.goals = [
        Goal(id="house", name="Buy a house", current_cost=Decimal("12000000"), years=10,
             monthly_investment=Decimal("50000"), current_savings=Decimal("1000000"),
             annual_return=Decimal("0.10"), annual_inflation=Decimal("0.06")),
        Goal(id="retirement", name="Retirement", current_cost=Decimal("20000000"), years=25,
             monthly_investment=Decimal("15000"), current_savings=Decimal("200000"),
             annual_return=Decimal("0.11"), annual_inflation=Decimal("0.06")),
    ]

    # A second user, so isolation is tested against real data.
    priya = store.add_user("priya", "Priya")
    y, mo = _shift(store.today, 1)
    store.add_transaction("priya", date(y, mo, 1), "Stipend", "Salary", TxnKind.INCOME, 35000)
    store.add_transaction("priya", date(y, mo, 3), "PG rent", "Rent", TxnKind.EXPENSE, 12000)
    priya.assets = [Asset(name="Savings account", category="Cash", value=Decimal("40000"))]
