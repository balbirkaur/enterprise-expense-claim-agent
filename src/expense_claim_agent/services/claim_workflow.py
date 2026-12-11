
from expense_claim_agent.models.invoice import BillExtraction
from expense_claim_agent.services.invoice_extractor import extract_invoice
from expense_claim_agent.services.financial_validator import validate_invoice
from expense_claim_agent.services.duplicate_detector import detect_duplicate
from expense_claim_agent.services.claim_router import route_claim
from expense_claim_agent.services.audit_summary import generate_audit_summary


def process_claim(
    invoice_path: str,
    existing_invoices: list[BillExtraction] | None = None,
) -> dict:
    """Run the initial expense claim processing pipeline."""

    existing_invoices = existing_invoices or []

    # 1. Extract invoice data using Gemini
    invoice = extract_invoice(invoice_path)

    # 2. Validate financial information using Python
    validation_issues = validate_invoice(invoice)

    # 3. Check for duplicate invoices
    duplicate_matches = detect_duplicate(
        invoice,
        existing_invoices,
    )

    # 4. Decide whether human review is required
    routing_result = route_claim(
        validation_issues,
        duplicate_matches,
        invoice.overall_confidence,
    )

    # 5. Generate an explanatory audit summary
    audit_summary = generate_audit_summary(
        invoice,
        validation_issues,
        duplicate_matches,
        routing_result,
    )

    return {
        "invoice": invoice.model_dump(mode="json"),
        "validation_issues": validation_issues,
        "duplicate_matches": duplicate_matches,
        "routing": routing_result,
        "audit_summary": audit_summary,
    }
