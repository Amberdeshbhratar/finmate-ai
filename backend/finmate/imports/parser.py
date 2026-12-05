"""Bank-statement CSV parsing, categorisation and duplicate detection.

Statement files are untrusted input. They are parsed as plain data, never
evaluated, and size-limited. Descriptions are cleaned of spreadsheet-formula
prefixes and length-capped before anything is stored.

Handles the common shapes of Indian bank exports:
  * preamble lines (account details) before the header row
  * separate Withdrawal / Deposit columns, or one Amount column with a sign
    or a Dr/Cr column
  * day-first dates (02/11/2026, 02-Nov-2026, 2026-11-02 ...)
  * Indian digit grouping, ₹ / Rs. prefixes, trailing Dr/Cr, (parentheses)
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel

from finmate.calc import TxnKind
from finmate.store import Transaction

MAX_BYTES = 2_000_000
MAX_ROWS = 5000

Status = Literal["ok", "duplicate", "possible_duplicate", "error"]
Direction = Literal["debit", "credit"]


class ImportRow(BaseModel):
    row_id: int
    line: int                              # 1-based line in the file
    on: date | None = None
    description: str = ""
    amount: Decimal | None = None
    direction: Direction | None = None
    kind: TxnKind | None = None
    category: str | None = None
    status: Status = "ok"
    messages: list[str] = []
    selected: bool = True
    duplicate_of: int | None = None


class StatementError(ValueError):
    """The file as a whole can't be read as a statement."""


# ---------------------------------------------------------------------------
# Header detection
# ---------------------------------------------------------------------------

_ALIASES = {
    "date": {"date", "txn date", "transaction date", "tran date", "value date", "posting date",
             "value dt", "txn dt", "trans date", "booking date"},
    "description": {"description", "narration", "particulars", "remarks", "details",
                    "transaction details", "transaction remarks", "transaction description", "merchant"},
    "debit": {"debit", "withdrawal", "withdrawal amt", "withdrawal amount", "debit amount", "dr",
              "withdrawals", "debit amt", "amount debited"},
    "credit": {"credit", "deposit", "deposit amt", "deposit amount", "credit amount", "cr",
               "deposits", "credit amt", "amount credited"},
    "amount": {"amount", "transaction amount", "amt", "txn amount"},
    "drcr": {"dr/cr", "cr/dr", "debit/credit", "dr / cr", "txn type", "transaction type", "type"},
    "category": {"category"},
    "kind": {"kind"},
}


def _norm_header(h: str) -> str:
    h = re.sub(r"\(.*?\)|[.₹:]", " ", (h or "").lower())
    return re.sub(r"\s+", " ", h).strip()


def _map_header(cells: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for i, cell in enumerate(cells):
        h = _norm_header(cell)
        for field, names in _ALIASES.items():
            if h in names and field not in mapping:
                mapping[field] = i
                break
    return mapping


def _is_header(mapping: dict[str, int]) -> bool:
    return "date" in mapping and "description" in mapping and (
        "amount" in mapping or "debit" in mapping or "credit" in mapping)


# ---------------------------------------------------------------------------
# Cell parsing
# ---------------------------------------------------------------------------

_DATE_FORMATS = ["%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%Y-%m-%d", "%Y/%m/%d",
                 "%d %b %Y", "%d-%b-%Y", "%d-%b-%y", "%d %b %y", "%d %B %Y", "%d-%B-%Y", "%b %d, %Y"]


def parse_date(s: str) -> date | None:
    s = (s or "").strip()
    if not s:
        return None
    candidates = [s]
    if " " in s or "T" in s:  # "02/11/2026 10:15:00" or ISO with time
        candidates.append(re.split(r"[ T]", s)[0])
    for c in candidates:
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(c, fmt).date()
            except ValueError:
                continue
    return None


def parse_amount(s: str) -> tuple[Decimal | None, Direction | None]:
    """Returns (absolute amount, direction implied by the cell itself, if any)."""
    raw = (s or "").strip().lower()
    if raw in ("", "-", "--", "0", "0.00", "nil"):
        return None, None
    direction: Direction | None = None
    if raw.endswith("dr"):
        direction, raw = "debit", raw[:-2]
    elif raw.endswith("cr"):
        direction, raw = "credit", raw[:-2]
    negative = raw.startswith("-") or (raw.startswith("(") and raw.endswith(")"))
    cleaned = re.sub(r"(₹|rs\.?|inr|[,\s()+-])", "", raw)
    if not re.fullmatch(r"\d+(\.\d{1,4})?", cleaned):
        raise ValueError(f"not an amount: {s!r}")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f"not an amount: {s!r}") from None
    if value == 0:
        return None, None
    if negative and direction is None:
        direction = "debit"
    return value.quantize(Decimal("0.01")), direction


def clean_description(s: str) -> str:
    s = re.sub(r"\s+", " ", (s or "")).strip()
    s = s.lstrip("=+@-\t\r ")          # neutralise spreadsheet formula prefixes
    return s[:200] or "(no description)"


# ---------------------------------------------------------------------------
# Categorisation (rule-based; deterministic and explainable)
# ---------------------------------------------------------------------------

_DEBIT_RULES: list[tuple[str, TxnKind, str]] = [
    (r"\bsip\b|mutual ?fund|\bmf\b|zerodha|groww|\bcoin\b|kuvera|\bnps\b|\bppf\b|\belss\b|nifty|index fund", TxnKind.INVESTMENT, "Investments"),
    (r"\bself\b|own a/?c|own account|to savings|sweep|transfer to .*(savings|fd)", TxnKind.TRANSFER, "Transfer"),
    (r"\brent\b|landlord|nobroker", TxnKind.EXPENSE, "Rent"),
    (r"swiggy|zomato|restaurant|cafe|coffee|domino|mcdonald|kfc|pizza|starbucks|eatsure|dine|food|chai|\btea\b", TxnKind.EXPENSE, "Food & Dining"),
    (r"bigbasket|blinkit|zepto|dmart|grocer|grofers|instamart|jiomart|kirana|supermarket|more retail", TxnKind.EXPENSE, "Groceries"),
    (r"uber|\bola\b|metro|irctc|rapido|fuel|petrol|diesel|hpcl|bpcl|iocl|fastag|redbus|indigo|air ?india", TxnKind.EXPENSE, "Transport"),
    (r"netflix|spotify|prime video|amazon prime|hotstar|youtube|apple\.com|google play|sonyliv|zee5", TxnKind.EXPENSE, "Subscriptions"),
    (r"electric|bescom|tata power|adani|mseb|broadband|airtel|\bjio\b|vodafone|\bvi\b|recharge|postpaid|gas bill|water bill|\bbill\b|act fibernet", TxnKind.EXPENSE, "Bills"),
    (r"amazon|flipkart|myntra|ajio|nykaa|meesho|croma|reliance digital|decathlon", TxnKind.EXPENSE, "Shopping"),
    (r"pharma|apollo|hospital|clinic|1mg|medplus|netmeds|diagnostic|doctor", TxnKind.EXPENSE, "Health"),
    (r"insurance|lic\b|premium", TxnKind.EXPENSE, "Insurance"),
    (r"\bemi\b|loan", TxnKind.EXPENSE, "Loan EMI"),
    (r"\batm\b|cash withdrawal|\bcwdr\b", TxnKind.EXPENSE, "Cash"),
]
_CREDIT_RULES: list[tuple[str, TxnKind, str]] = [
    (r"salary|\bsal\b|payroll|stipend", TxnKind.INCOME, "Salary"),
    (r"refund|reversal|reversed|cashback|return", TxnKind.REFUND, "Refunds"),
    (r"\bself\b|own a/?c|own account|from savings|sweep", TxnKind.TRANSFER, "Transfer"),
    (r"interest|\bint\.? ?pd\b|int credit", TxnKind.INCOME, "Interest"),
    (r"dividend", TxnKind.INCOME, "Dividends"),
]

_DEBIT_KINDS = {TxnKind.EXPENSE, TxnKind.INVESTMENT, TxnKind.TRANSFER}
_CREDIT_KINDS = {TxnKind.INCOME, TxnKind.REFUND, TxnKind.TRANSFER}


def kind_matches_direction(kind: TxnKind, direction: Direction) -> bool:
    return kind in (_DEBIT_KINDS if direction == "debit" else _CREDIT_KINDS)


def categorise(description: str, direction: Direction) -> tuple[TxnKind, str]:
    d = description.lower()
    for pattern, kind, category in (_DEBIT_RULES if direction == "debit" else _CREDIT_RULES):
        if re.search(pattern, d):
            return kind, category
    return (TxnKind.EXPENSE, "Other") if direction == "debit" else (TxnKind.INCOME, "Other income")


# ---------------------------------------------------------------------------
# Parse
# ---------------------------------------------------------------------------

def _decode(content: str | bytes) -> str:
    if isinstance(content, str):
        return content.lstrip("﻿")
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    raise StatementError("Couldn't decode the file. Save it as CSV (UTF-8) and try again.")


def parse_statement(content: str | bytes, today: date) -> tuple[list[ImportRow], dict, dict[int, dict]]:
    """Returns (rows, meta, given) where `given` holds the file's own kind/category per row."""
    text = _decode(content)
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise StatementError(f"File is larger than {MAX_BYTES // 1_000_000} MB.")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    lines = list(csv.reader(io.StringIO(text), dialect))

    header_idx, mapping = None, {}
    for i, cells in enumerate(lines[:30]):
        m = _map_header(cells)
        if _is_header(m):
            header_idx, mapping = i, m
            break
    if header_idx is None:
        raise StatementError(
            "Couldn't find a header row with Date, Description/Narration and Amount "
            "(or Withdrawal/Deposit) columns in the first 30 lines.")

    data = lines[header_idx + 1:]
    if len(data) > MAX_ROWS:
        raise StatementError(f"File has more than {MAX_ROWS} rows. Split it and import in parts.")

    def cell(cells: list[str], field: str) -> str:
        i = mapping.get(field)
        return cells[i] if i is not None and i < len(cells) else ""

    rows: list[ImportRow] = []
    given: dict[int, dict] = {}
    skipped = 0
    for offset, cells in enumerate(data):
        line = header_idx + offset + 2
        if not any(c.strip() for c in cells):
            continue
        raw_date = cell(cells, "date")
        on = parse_date(raw_date)
        row = ImportRow(row_id=len(rows) + 1, line=line, description=clean_description(cell(cells, "description")))
        errors: list[str] = []

        try:
            debit, d_dir = parse_amount(cell(cells, "debit"))
            credit, c_dir = parse_amount(cell(cells, "credit"))
            amount, a_dir = parse_amount(cell(cells, "amount"))
        except ValueError as e:
            debit = credit = amount = None
            d_dir = c_dir = a_dir = None
            errors.append(str(e))

        # Footer / summary lines: no date and no amount at all.
        if on is None and not (debit or credit or amount) and not errors:
            skipped += 1
            continue

        if debit and credit:
            errors.append("Both withdrawal and deposit are filled in.")
        elif debit:
            row.amount, row.direction = debit, "debit"
        elif credit:
            row.amount, row.direction = credit, "credit"
        elif amount:
            marker = cell(cells, "drcr").strip().lower()
            if marker in ("dr", "debit", "d", "withdrawal", "db"):
                a_dir = "debit"
            elif marker in ("cr", "credit", "c", "deposit"):
                a_dir = "credit"
            row.amount, row.direction = amount, a_dir or "credit"
            if a_dir is None:
                row.messages.append("No sign or Dr/Cr marker: treated as money in.")
        elif not errors:
            errors.append("No amount.")

        if on is None:
            errors.append(f"Unrecognised date {raw_date!r}." if raw_date.strip() else "Missing date.")
        elif on > today + timedelta(days=1) or on.year < 1990:
            errors.append(f"Date {on.isoformat()} is out of range.")
        else:
            row.on = on

        if errors:
            row.status, row.selected = "error", False
            row.messages = errors + row.messages
        marker = cell(cells, "drcr").strip().lower()
        given[row.row_id] = {
            "kind": cell(cells, "kind") or (marker if marker in {k.value for k in TxnKind} else ""),
            "category": cell(cells, "category"),
        }
        rows.append(row)

    meta = {
        "columns": {k: lines[header_idx][v] for k, v in mapping.items()},
        "header_line": header_idx + 1,
        "skipped_lines": skipped,
    }
    if not rows:
        raise StatementError("No transactions found below the header row.")
    return rows, meta, given


def apply_categories(rows: list[ImportRow], given: dict[int, dict]) -> None:
    """Fill kind/category: from the file's own columns when valid, else from rules."""
    for row in rows:
        if row.status == "error" or row.direction is None:
            continue
        kind, category = categorise(row.description, row.direction)
        given_kind = given.get(row.row_id, {}).get("kind")
        given_cat = given.get(row.row_id, {}).get("category")
        if given_kind:
            try:
                k = TxnKind(given_kind.strip().lower())
                if kind_matches_direction(k, row.direction):
                    kind = k
                else:
                    row.messages.append(f"Ignored kind '{given_kind}': it doesn't match the money direction.")
            except ValueError:
                pass
        if given_cat and given_cat.strip():
            category = clean_description(given_cat)[:50]
        row.kind, row.category = kind, category


# ---------------------------------------------------------------------------
# Duplicates
# ---------------------------------------------------------------------------

def _tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z]+", s.lower()) if len(t) > 2}


def _similar(a: str, b: str) -> bool:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return a.strip().lower() == b.strip().lower()
    return len(ta & tb) / len(ta | tb) >= 0.5 or ta <= tb or tb <= ta


def _txn_direction_ok(t: Transaction, direction: Direction) -> bool:
    return kind_matches_direction(t.kind, direction)


def mark_duplicates(rows: list[ImportRow], existing: list[Transaction], window_days: int = 3) -> None:
    by_amount: dict[Decimal, list[Transaction]] = {}
    for t in existing:
        by_amount.setdefault(t.amount, []).append(t)
    seen: dict[tuple, int] = {}
    for row in rows:
        if row.status == "error" or row.on is None or row.amount is None or row.direction is None:
            continue
        candidates = [t for t in by_amount.get(row.amount, []) if _txn_direction_ok(t, row.direction)]
        exact = next((t for t in candidates if t.on == row.on and _similar(t.description, row.description)), None)
        near = next((t for t in sorted(candidates, key=lambda t: abs((t.on - row.on).days))
                     if abs((t.on - row.on).days) <= window_days), None)
        if exact:
            row.status, row.selected, row.duplicate_of = "duplicate", False, exact.id
            row.messages.append(f"Already recorded: \"{exact.description}\" on {exact.on.isoformat()}.")
        elif near:
            row.status, row.selected, row.duplicate_of = "possible_duplicate", False, near.id
            row.messages.append(f"Same amount as \"{near.description}\" on {near.on.isoformat()}. "
                                "Tick it if this is a separate transaction.")
        key = (row.on, row.amount, row.direction, row.description.lower())
        if key in seen and row.status == "ok":
            row.status = "possible_duplicate"   # stays selected: repeat purchases are common
            row.messages.append(f"Identical to row {seen[key]} in this file.")
        seen.setdefault(key, row.row_id)


def analyse(content: str | bytes, today: date, existing: list[Transaction]) -> tuple[list[ImportRow], dict]:
    """Parse, categorise and flag duplicates. Raises StatementError for unreadable files."""
    rows, meta, given = parse_statement(content, today)
    apply_categories(rows, given)
    mark_duplicates(rows, existing)
    meta["counts"] = {s: sum(r.status == s for r in rows)
                      for s in ("ok", "duplicate", "possible_duplicate", "error")}
    return rows, meta
