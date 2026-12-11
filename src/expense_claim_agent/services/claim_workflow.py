
from expense_claim_agent.models.invoice import BillExtraction

from expense_claim_agent.services.invoice_extractor import extract_invoice
from expense_claim_agent.services.financial_validator import validate_invoice
from expense_claim_agent.services.duplicate_detector import detect_duplicate
from expense_claim_agent.services.policy_evaluator import evaluate_policy
from expense_claim_agent.services.claim_router import route_claim
from expense_claim_agent.services.audit_summary import generate_audit_summary


def process_claim(
    invoice_path: str,
    market_tier: int,
    nights: int,
    conference_hotel_block: bool = False,
    existing_invoices: list[BillExtraction] | None = None,
):
    if market_tier not in (1, 2, 3):
        raise ValueError("market_tier must be 1, 2, or 3.")

    if nights < 1:
        raise ValueError("nights must be at least 1.")
    existing_invoices = existing_invoices or []

    # 1. Extract invoice using Gemini
    invoice = extract_invoice(invoice_path)

    # 2. Validate invoice financial information using Python
    validation_issues = validate_invoice(invoice)

    # 3. Detect duplicate invoices
    duplicate_matches = detect_duplicate(
        invoice,
        existing_invoices,
    )

    # 4. Evaluate claim against company policy using RAG + Gemini
    policy_assessment = evaluate_policy(
        invoice=invoice,
        market_tier=market_tier,
        nights=nights,
        conference_hotel_block=conference_hotel_block,
    )

    # 5. Route claim based on all validation results
    routing_result = route_claim(
        validation_issues=validation_issues,
        duplicate_matches=duplicate_matches,
        overall_confidence=invoice.overall_confidence,
        policy_assessment=policy_assessment,
    )

    # 6. Generate audit summary including policy findings
    audit_summary = generate_audit_summary(
        invoice=invoice,
        validation_issues=validation_issues,
        duplicate_matches=duplicate_matches,
        policy_assessment=policy_assessment,
        routing_result=routing_result,
    )

    return {
        "invoice": invoice.model_dump(mode="json"),
        "validation_issues": validation_issues,
        "duplicate_matches": duplicate_matches,
        "policy_assessment": policy_assessment.model_dump(mode="json"),
        "routing": routing_result,
        "audit_summary": audit_summary,
    }
