"""LangGraph parallel fan-out/fan-in workflow with durable SQLite state checkpointing."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from expense_claim_agent.config import settings
from expense_claim_agent.graph.nodes import (
    audit_summary_node,
    auto_approve_node,
    claim_routing_node,
    duplicate_detection_node,
    extract_invoice_node,
    financial_validation_node,
    human_review_node,
    policy_evaluation_node,
    report_and_notify_node,
    validate_claim_input_node,
)
from expense_claim_agent.graph.state import ClaimState

BASE_DIR = Path(__file__).resolve().parents[3]
_DEFAULT_SQLITE_SAVER: SqliteSaver | None = None


def _default_checkpoint_db_path() -> Path:
    url = settings.database_url
    raw = url[len("sqlite:///") :] if url.startswith("sqlite:///") else url
    db_file = Path(raw)
    if not db_file.is_absolute():
        db_file = (BASE_DIR / db_file).resolve()
    cp_path = db_file.parent / "langgraph_checkpoints.db"
    cp_path.parent.mkdir(parents=True, exist_ok=True)
    return cp_path


def create_sqlite_checkpointer(db_path: str | Path | None = None) -> SqliteSaver:
    """Create a thread-safe persistent LangGraph SqliteSaver checkpointer."""
    target = str(db_path) if db_path is not None else str(_default_checkpoint_db_path())
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, check_same_thread=False, timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    saver = SqliteSaver(conn)
    saver.setup()
    return saver


def get_default_sqlite_checkpointer() -> SqliteSaver:
    """Return shared process-level SqliteSaver instance."""
    global _DEFAULT_SQLITE_SAVER
    if _DEFAULT_SQLITE_SAVER is None:
        _DEFAULT_SQLITE_SAVER = create_sqlite_checkpointer()
    return _DEFAULT_SQLITE_SAVER


def route_decision(state: ClaimState) -> str:
    """Conditional edge router (Block 4) branching to auto_approve or human_review."""
    if state["routing_result"]["status"] == "HUMAN_REVIEW":
        return "human_review"
    return "auto_approve"


# Backward-compatible alias
review_required = route_decision


def build_claim_workflow(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    checkpoint_db_path: str | Path | None = None,
):
    """Compile the parallel fan-out/fan-in claim workflow backed by SqliteSaver."""
    graph = StateGraph(ClaimState)

    # Sequential intake, OCR, and deterministic validation (Blocks 0, 1, 2)
    graph.add_node("validate_claim_input", validate_claim_input_node)
    graph.add_node("extract_invoice", extract_invoice_node)
    graph.add_node("financial_validation", financial_validation_node)

    # Parallel Audit Fan-Out (Blocks 3a & 3b)
    graph.add_node("duplicate_detection", duplicate_detection_node)
    graph.add_node("policy_evaluation", policy_evaluation_node)

    # Fan-In Summary & Conditional Router (Blocks 3c & 4)
    graph.add_node("audit_summary", audit_summary_node)
    graph.add_node("claim_routing", claim_routing_node)

    # Decision Branches (Blocks 5a & 5b) and Report Merge (Block 6)
    graph.add_node("auto_approve", auto_approve_node)
    graph.add_node("human_review", human_review_node)
    graph.add_node("report_and_notify", report_and_notify_node)

    graph.add_edge(START, "validate_claim_input")
    graph.add_edge("validate_claim_input", "extract_invoice")
    graph.add_edge("extract_invoice", "financial_validation")

    # Parallel Fan-Out: both 3a and 3b execute concurrently in the same superstep
    graph.add_edge("financial_validation", "duplicate_detection")
    graph.add_edge("financial_validation", "policy_evaluation")

    # Synchronization Fan-In: waits for both parallel branches before summarizing
    graph.add_edge(["duplicate_detection", "policy_evaluation"], "audit_summary")
    graph.add_edge("audit_summary", "claim_routing")

    # Conditional Router Edge
    graph.add_conditional_edges(
        "claim_routing",
        route_decision,
        {
            "auto_approve": "auto_approve",
            "human_review": "human_review",
        },
    )

    # Merge both branches into Step 6 Report & Notify
    graph.add_edge("auto_approve", "report_and_notify")
    graph.add_edge("human_review", "report_and_notify")
    graph.add_edge("report_and_notify", END)

    if checkpointer is not None:
        active_checkpointer = checkpointer
    elif checkpoint_db_path is not None:
        active_checkpointer = create_sqlite_checkpointer(checkpoint_db_path)
    else:
        active_checkpointer = get_default_sqlite_checkpointer()

    return graph.compile(checkpointer=active_checkpointer)
