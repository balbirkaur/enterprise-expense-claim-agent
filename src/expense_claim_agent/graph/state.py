
from typing import Any, TypedDict


class ClaimState(TypedDict, total=False):
    # Input
    invoice_path: str
    market_tier: int
    nights: int
    conference_hotel_block: bool

    # Extracted information
    invoice: Any

    # Validation results
    validation_issues: list[str]
    duplicate_matches: list[str]

    # Policy evaluation
    policy_assessment: Any

    # Routing
    routing_result: dict

    # Audit
    audit_summary: str

    # Human review
    reviewer_decision: str
    reviewer_comments: str

    # Final output
    final_status: str
    existing_invoices: list[Any]
