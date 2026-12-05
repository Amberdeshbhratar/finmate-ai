from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import TODAY
from finmate.api import create_app
from finmate.calc import TxnKind
from finmate.imports.parser import (
    StatementError, analyse, clean_description, parse_amount, parse_date, parse_statement,
)

SAMPLE = (Path(__file__).parents[2] / "frontend" / "public" / "sample-statement.csv").read_text(encoding="utf-8")
RAHUL = {"Authorization": "Bearer demo-rahul"}
PRIYA = {"Authorization": "Bearer demo-priya"}


# --- cells -----------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("1,00,000.00", (Decimal("100000.00"), None)),
    ("₹ 2,500", (Decimal("2500.00"), None)),
    ("Rs. 99.5", (Decimal("99.50"), None)),
    ("-450", (Decimal("450.00"), "debit")),
    ("(500.00)", (Decimal("500.00"), "debit")),
    ("1,234.50 Dr", (Decimal("1234.50"), "debit")),
    ("2,000 CR", (Decimal("2000.00"), "credit")),
    ("", (None, None)),
    ("0.00", (None, None)),
])
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


def test_parse_amount_rejects_text():
    with pytest.raises(ValueError):
        parse_amount("twelve")


@pytest.mark.parametrize("raw,expected", [
    ("02/11/2026", date(2026, 11, 2)),    # day first, as Indian banks write it
    ("02-11-26", date(2026, 11, 2)),
    ("2026-11-02", date(2026, 11, 2)),
    ("02-Nov-2026", date(2026, 11, 2)),
    ("02 Nov 26", date(2026, 11, 2)),
    ("02/11/2026 10:15:00", date(2026, 11, 2)),
    ("31/02/2026", None),
    ("yesterday", None),
])
def test_parse_date(raw, expected):
    assert parse_date(raw) == expected


def test_formula_prefixes_are_neutralised():
    assert clean_description('=HYPERLINK("http://x","click")') == 'HYPERLINK("http://x","click")'
    assert clean_description("  +cmd|' /C calc'!A0") == "cmd|' /C calc'!A0"
    assert len(clean_description("x" * 500)) == 200


# --- whole statements ------------------------------------------------------

def test_sample_statement_parses_with_preamble_and_footer():
    rows, meta, _ = parse_statement(SAMPLE, TODAY)
    assert meta["header_line"] == 5 and meta["skipped_lines"] == 1
    assert len(rows) == 14 and all(r.status == "ok" for r in rows)
    salary = rows[0]
    assert (salary.on, salary.amount, salary.direction) == (date(2026, 11, 1), Decimal("100000.00"), "credit")


def test_sample_statement_categories(store):
    rows, _ = analyse(SAMPLE, TODAY, store.transactions("rahul"))
    by_desc = {r.description: (r.kind, r.category) for r in rows}
    assert by_desc["NEFT CR-ACME TECH PVT LTD-SALARY DEC"] == (TxnKind.INCOME, "Salary")
    assert by_desc["UPI-SWIGGY-swiggy@icici-ORDER 8812"] == (TxnKind.EXPENSE, "Food & Dining")
    assert by_desc["UPI-ZEPTO MARKETPLACE"] == (TxnKind.EXPENSE, "Groceries")
    assert by_desc["ACH D- ZERODHA COIN SIP"] == (TxnKind.INVESTMENT, "Investments")
    assert by_desc["TRANSFER TO OWN A/C SAVINGS"] == (TxnKind.TRANSFER, "Transfer")
    assert by_desc["AMAZON PAY REFUND ORDER 402"] == (TxnKind.REFUND, "Refunds")
    assert by_desc["BESCOM ELECTRICITY BILL"] == (TxnKind.EXPENSE, "Bills")


def test_duplicates_against_existing_records(store):
    rows, meta = analyse(SAMPLE, TODAY, store.transactions("rahul"))
    netflix = next(r for r in rows if "NETFLIX" in r.description)
    rent = next(r for r in rows if "RENT" in r.description)
    salary_nov = rows[0]
    assert netflix.status == "duplicate" and not netflix.selected      # same day, amount, merchant
    assert rent.status == "possible_duplicate" and not rent.selected   # same day and amount, different wording
    assert salary_nov.status == "possible_duplicate"
    chai = [r for r in rows if r.description == "UPI-CHAI POINT"]
    assert chai[1].status == "possible_duplicate" and chai[1].selected  # repeat buys stay ticked
    assert meta["counts"]["ok"] == 10


def test_single_amount_column_with_drcr_and_file_categories():
    csv_text = ("Txn Date,Description,Amount,Dr/Cr,Category\n"
                "2026-11-05,Gym membership,1500,DR,Fitness\n"
                "2026-11-06,Freelance payment,12000,CR,\n")
    rows, _ = analyse(csv_text, TODAY, [])
    assert (rows[0].direction, rows[0].kind, rows[0].category) == ("debit", TxnKind.EXPENSE, "Fitness")
    assert (rows[1].direction, rows[1].kind, rows[1].category) == ("credit", TxnKind.INCOME, "Other income")


def test_signed_amounts_and_semicolons():
    rows, _ = analyse("Date;Narration;Amount\n05/11/2026;Coffee;-180\n06/11/2026;Interest credit;42.10\n", TODAY, [])
    assert rows[0].direction == "debit" and rows[1].direction == "credit"
    assert rows[1].category == "Interest"


def test_bad_rows_become_errors_not_crashes():
    rows, meta = analyse("Date,Narration,Debit,Credit\n32/11/2026,Bad date,100,\n"
                         "05/11/2026,Two sides,100,200\n05/11/2030,Future,100,\n05/11/2026,Fine,100,\n", TODAY, [])
    assert [r.status for r in rows] == ["error", "error", "error", "ok"]
    assert "Unrecognised date" in rows[0].messages[0] and not rows[0].selected
    assert meta["counts"]["error"] == 3


def test_unrecognised_file_is_rejected():
    with pytest.raises(StatementError, match="header row"):
        analyse("name,email\nRahul,r@example.com\n", TODAY, [])


# --- workflow through the API (interrupt → review → resume) ----------------

@pytest.fixture
def client(store):
    return TestClient(create_app(store, llm=None))


def test_import_waits_for_approval_then_saves_only_approved_rows(client, store):
    before = len(store.transactions("rahul"))
    r = client.post("/api/imports", headers=RAHUL, json={"filename": "hdfc.csv", "content": SAMPLE})
    assert r.status_code == 201
    preview = r.json()
    assert preview["status"] == "pending_review" and len(preview["rows"]) == 14
    assert len(store.transactions("rahul")) == before          # nothing saved before approval

    swiggy = next(x for x in preview["rows"] if "SWIGGY" in x["description"])
    medplus = next(x for x in preview["rows"] if "MEDPLUS" in x["description"])
    result = client.post(f"/api/imports/{preview['import_id']}/commit", headers=RAHUL, json={"rows": [
        {"row_id": swiggy["row_id"], "include": True, "category": "Eating out"},
        {"row_id": medplus["row_id"], "include": False},
    ]}).json()
    # 14 rows − 3 flagged duplicates (unticked by default) − Medplus (unticked by the user) = 10
    assert result["status"] == "imported" and result["imported"] == 10 and result["skipped"] == 4
    dec = store.transactions("rahul", month="2026-12")
    assert any(t.category == "Eating out" and t.source == "csv:hdfc.csv" for t in dec)
    assert not any("MEDPLUS" in t.description for t in dec)
    assert not any("NETFLIX" in t.description for t in store.transactions("rahul", month="2026-11")
                   if t.source.startswith("csv"))

    again = client.post(f"/api/imports/{preview['import_id']}/commit", headers=RAHUL, json={"rows": []})
    assert again.status_code == 409

    # The imported current month now shows up in analytics.
    months = [m["month"] for m in client.get("/api/analytics/cashflow?months=3", headers=RAHUL).json()]
    assert months == ["2026-10", "2026-11", "2026-12"]


def test_import_is_private_to_its_user(client):
    import_id = client.post("/api/imports", headers=RAHUL, json={"filename": "a.csv", "content": SAMPLE}).json()["import_id"]
    assert client.get(f"/api/imports/{import_id}", headers=PRIYA).status_code == 404
    assert client.post(f"/api/imports/{import_id}/commit", headers=PRIYA, json={"rows": []}).status_code == 404
    assert client.get(f"/api/imports/{import_id}", headers=RAHUL).json()["status"] == "pending_review"


def test_cancel_saves_nothing(client, store):
    before = len(store.transactions("rahul"))
    import_id = client.post("/api/imports", headers=RAHUL, json={"filename": "a.csv", "content": SAMPLE}).json()["import_id"]
    assert client.post(f"/api/imports/{import_id}/cancel", headers=RAHUL).json()["status"] == "cancelled"
    assert len(store.transactions("rahul")) == before
    assert client.get(f"/api/imports/{import_id}", headers=RAHUL).json()["status"] == "cancelled"


def test_commit_rejects_kind_that_contradicts_money_direction(client, store):
    preview = client.post("/api/imports", headers=RAHUL, json={"filename": "a.csv", "content": SAMPLE}).json()
    salary = next(x for x in preview["rows"] if "SALARY DEC" in x["description"])
    result = client.post(f"/api/imports/{preview['import_id']}/commit", headers=RAHUL, json={"rows": [
        {"row_id": salary["row_id"], "include": True, "kind": "expense"}]}).json()
    assert any("can't be recorded as expense" in p for p in result["problems"])


def test_unreadable_upload_is_422(client):
    r = client.post("/api/imports", headers=RAHUL, json={"filename": "x.csv", "content": "hello\nworld\n"})
    assert r.status_code == 422 and "header row" in r.json()["detail"]
