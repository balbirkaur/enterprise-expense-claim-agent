"""LangGraph workflow state schema with parallel branch reducers."""

from typing import Annotated, Any, TypedDict


def merge_timings(
    left: dict[str, float] | None,
    right: dict[str, float] | None,
) -> dict[str, float]:
    """Reducer safely merging stage timing dictionaries across parallel supersteps."""
    merged = dict(left or {})
    if right:
        merged.update(right)
    return merged


class ClaimState(TypedDict, total=False):
    # Identification & Context
    claim_id: str
    invoice_path: str
    db_path: str | None
    reports_dir: str | None
    market_tier: int
    nights: int
    conference_hotel_block: bool
    claim_context: Any
    file_sha256: str | None
    perceptual_hash: str | None

    # Historical data & reviewer feedback memory
    existing_invoices: list[Any]
    historical_records: list[dict[str, Any]]
    reviewer_feedback_examples: list[dict[str, Any]]

    # Extracted information (Block 1)
    invoice: Any

    # Deterministic validation, GSTIN registry & eligibility (Block 2)
    validation_issues: list[str]
    validation_findings: list[Any]
    validation_checks: list[Any]
    gstin_registry: dict[str, Any] | None
    eligibility_breakdown: Any

    # Parallel Audit Branches (Block 3a & 3b)
    duplicate_matches: list[str]
    duplicate_report: dict[str, Any]
    policy_assessment: Any

    # Fan-In Audit Summary & Router (Block 3c & 4)
    audit_summary: str
    routing_result: dict[str, Any]

    # Decision Branches (Block 5a Auto-approve & 5b Human review)
    reviewer_id: str
    reviewer_name: str
    reviewer_decision: str
    reviewer_comments: str
    approved_amount: str | None

    # Report & Notify (Block 6) & Telemetry
    final_status: str
    report_path: str | None
    report_html_path: str | None
    notification_message: str | None
    node_timings_ms: Annotated[dict[str, float], merge_timings]
