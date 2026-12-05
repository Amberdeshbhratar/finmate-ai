from datetime import date
from decimal import Decimal

import pytest

from finmate.calc import (
    D, Txn, TxnKind, compare_periods, inflate, lumpsum_future_value, net_worth,
    plan_goal, required_monthly_sip, savings_rate, sip_future_value, summarise, xirr,
)


def within(actual: Decimal, expected: str, tol: str = "1") -> bool:
    return abs(actual - Decimal(expected)) <= Decimal(tol)


# --- core metrics ---------------------------------------------------------

def test_net_worth():
    assert net_worth([500000, "250000.50"], [120000]) == Decimal("630000.50")


def test_savings_rate_demo_user():
    assert savings_rate(100000, 40000) == Decimal("60.00")


def test_savings_rate_no_income_is_none():
    assert savings_rate(0, 500) is None


def test_float_inputs_have_no_binary_noise():
    assert D(0.1) + D(0.2) == Decimal("0.3")


# --- growth -------------------------------------------------------------

def test_sip_zero_rate_is_plain_sum():
    assert sip_future_value(10000, 0, 12) == Decimal("120000.00")


def test_sip_end_vs_begin():
    end = sip_future_value(10000, "0.12", 12)
    begin = sip_future_value(10000, "0.12", 12, timing="begin")
    assert end == Decimal("126825.03")
    assert begin == (end * Decimal("1.01")).quantize(Decimal("0.01"))


def test_inflation():
    assert inflate(12_000_000, "0.06", 10) == Decimal("21490172.36")


def test_required_sip_round_trips():
    sip = required_monthly_sip(10_000_000, "0.12", 180)
    assert sip_future_value(sip, "0.12", 180) >= Decimal("10000000")
    assert sip_future_value(sip - Decimal("0.01"), "0.12", 180) < Decimal("10000000")


def test_required_sip_zero_when_savings_already_enough():
    assert required_monthly_sip(100000, "0.10", 12, current_savings=200000) == 0


def test_negative_inputs_rejected():
    with pytest.raises(ValueError):
        sip_future_value(-1, "0.1", 12)


# --- the overview's house example ----------------------------------------

def test_house_plan_matches_overview():
    plan = plan_goal(
        current_cost=12_000_000, years=10, monthly_investment=50_000,
        annual_return="0.10", annual_inflation="0.06", current_savings=1_000_000,
    )
    # Figures published in the FinMate overview (rounded to the rupee there).
    assert within(plan.future_cost, "21490172")
    assert within(plan.projected_corpus, "12949290")
    assert within(plan.funding_gap, "8540882")
    assert plan.surplus == 0 and not plan.on_track
    # And the gap closes exactly at the required SIP.
    closed = plan_goal(12_000_000, 10, plan.required_monthly_sip, "0.10", "0.06", 1_000_000)
    assert closed.on_track and closed.funding_gap == 0


# --- XIRR -------------------------------------------------------------------

def test_xirr_simple_one_year_doubling():
    r = xirr([(date(2025, 1, 1), -100000), (date(2026, 1, 1), 200000)])
    assert abs(r - Decimal("1")) < Decimal("0.001")


def test_xirr_known_irregular_case():
    # Reference value from spreadsheet XIRR for these flows: ~0.373363
    flows = [
        (date(2008, 1, 1), -10000), (date(2008, 3, 1), 2750),
        (date(2008, 10, 30), 4250), (date(2009, 2, 15), 3250),
        (date(2009, 4, 1), 2750),
    ]
    assert abs(xirr(flows) - Decimal("0.373363")) < Decimal("0.00001")


def test_xirr_needs_sign_change():
    with pytest.raises(ValueError):
        xirr([(date(2025, 1, 1), 100), (date(2026, 1, 1), 100)])


# --- transaction accounting ----------------------------------------------

DEC = [
    Txn(date(2025, 12, 1), D(80000), TxnKind.INCOME, "Salary"),
    Txn(date(2025, 12, 2), D(2500), TxnKind.EXPENSE, "Food"),
    Txn(date(2025, 12, 4), D(1200), TxnKind.EXPENSE, "Bills"),
    Txn(date(2025, 12, 5), D(10000), TxnKind.INVESTMENT, "SIP"),
    Txn(date(2025, 12, 6), D(20000), TxnKind.TRANSFER, "Own account"),
    Txn(date(2025, 12, 7), D(500), TxnKind.REFUND, "Food"),
]


def test_sip_transfer_and_refund_are_not_expenses():
    s = summarise(DEC)
    assert s.income == Decimal("80000.00")
    assert s.expenses == Decimal("3200.00")       # 2500 + 1200 - 500 refund
    assert s.invested == Decimal("10000.00")
    assert s.savings == Decimal("76800.00")
    assert s.by_category == {"Bills": Decimal("1200.00"), "Food": Decimal("2000.00")}


def test_compare_periods():
    nov = summarise([
        Txn(date(2025, 11, 2), D(1700), TxnKind.EXPENSE, "Food"),
        Txn(date(2025, 11, 4), D(1500), TxnKind.EXPENSE, "Bills"),
    ])
    cmp = compare_periods(nov, summarise(DEC))
    assert cmp.total_change == Decimal("0.00")
    assert cmp.largest_increase.category == "Food"
    assert cmp.largest_increase.pct_change == Decimal("17.65")
    assert cmp.largest_decrease.category == "Bills"
