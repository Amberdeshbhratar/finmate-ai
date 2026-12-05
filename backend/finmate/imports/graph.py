"""Statement-import workflow (human-in-the-loop).

    START → analyse → review ⏸ interrupt → commit → END
              │
              └─ unreadable file → END (error)

`review` pauses the graph with `interrupt()`; the checkpointer keeps the
analysed rows while the user edits and approves them in the UI. Only
`commit`, after a resume carrying the user's decision, writes to the store.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from finmate import services as svc
from finmate.calc import TxnKind
from finmate.imports.parser import ImportRow, StatementError, analyse, kind_matches_direction
from finmate.store import Store


class ImportState(TypedDict, total=False):
    user_id: str
    filename: str
    content: str
    rows: list[dict]
    meta: dict
    error: str
    decision: dict
    result: dict


def build_import_graph(store: Store, checkpointer: BaseCheckpointSaver):
    def analyse_node(state: ImportState):
        try:
            rows, meta = analyse(state["content"], store.today, store.transactions(state["user_id"]))
        except StatementError as e:
            return {"error": str(e), "content": ""}
        # Drop the raw file from state once parsed; keep JSON-safe rows only.
        return {"rows": [r.model_dump(mode="json") for r in rows], "meta": meta, "content": ""}

    def review_node(state: ImportState):
        decision = interrupt({"filename": state["filename"], "rows": state["rows"], "meta": state["meta"]})
        return {"decision": decision}

    def commit_node(state: ImportState):
        decision = state.get("decision") or {}
        if decision.get("action") != "commit":
            return {"result": {"status": "cancelled", "imported": 0}}
        overrides = {int(d["row_id"]): d for d in decision.get("rows", [])}
        created, skipped, problems = [], 0, []
        for raw in state["rows"]:
            row = ImportRow.model_validate(raw)
            o = overrides.get(row.row_id, {})
            include = o.get("include", row.selected)
            if not include or row.status == "error" or row.on is None or row.amount is None:
                skipped += 1
                continue
            try:
                kind = TxnKind(o.get("kind") or row.kind)
            except ValueError:
                problems.append(f"Row {row.row_id}: unknown type {o.get('kind')!r}.")
                skipped += 1
                continue
            if not kind_matches_direction(kind, row.direction):
                problems.append(f"Row {row.row_id}: a {row.direction} can't be recorded as {kind.value}.")
                skipped += 1
                continue
            category = (o.get("category") or row.category or "Other").strip()[:50] or "Other"
            t = store.add_transaction(state["user_id"], row.on, row.description, category, kind,
                                      Decimal(row.amount), source=f"csv:{state['filename'][:80]}")
            created.append(t.id)
        return {"result": {"status": "imported", "imported": len(created), "skipped": skipped,
                           "transaction_ids": created, "problems": problems}}

    g = StateGraph(ImportState)
    g.add_node("analyse", analyse_node)
    g.add_node("review", review_node)
    g.add_node("commit", commit_node)
    g.add_edge(START, "analyse")
    g.add_conditional_edges("analyse", lambda s: END if s.get("error") else "review", ["review", END])
    g.add_edge("review", "commit")
    g.add_edge("commit", END)
    return g.compile(checkpointer=checkpointer)


def pending_review(snapshot: Any) -> dict | None:
    """The interrupt payload if the import is waiting for review, else None."""
    for task in getattr(snapshot, "tasks", ()) or ():
        for intr in getattr(task, "interrupts", ()) or ():
            return intr.value
    return None
