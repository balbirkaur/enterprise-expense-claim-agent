
from expense_claim_agent.models.invoice import BillExtraction
from expense_claim_agent.models.policy import PolicyAssessment
from expense_claim_agent.services.claim_router import route_claim
from expense_claim_agent.services.duplicate_detector import detect_duplicate
from expense_claim_agent.services.financial_validator import validate_invoice


def make_invoice(**overrides):
    values = {
        "vendor_name": "Example Hotel",
        "invoice_number": "INV-100",
        "line_items": [{"description": "Room", "amount": "921.02"}],
        "subtotal": "921.02",
        "cgst": "46.06",
        "sgst": "46.05",
        "taxes_fees_total": "92.11",
        "total": "1013.13",
        "balance_due": "0",
        "currency": "USD",
        "overall_confidence": 0.95,
    }
    values.update(overrides)
    return BillExtraction(**values)


def test_aggregate_taxes_fees_prevent_double_counting_gst():
    invoice = make_invoice()

    assert validate_invoice(invoice) == []


def test_line_item_sum_must_match_subtotal():
    invoice = make_invoice(
        line_items=[{"description": "Room", "amount": "900.00"}],
    )

    issues = validate_invoice(invoice)

    assert any("Line items total" in issue for issue in issues)


def test_balance_due_cannot_exceed_total():
    invoice = make_invoice(balance_due="1013.14")

    issues = validate_invoice(invoice)

    assert any("Balance due" in issue for issue in issues)


def test_invalid_currency_code_is_reported():
    invoice = make_invoice(currency="$")

    issues = validate_invoice(invoice)

    assert any("Currency must be" in issue for issue in issues)


def test_gst_fields_are_fallback_when_aggregate_is_missing():
    invoice = make_invoice(
        line_items=[],
        subtotal="5000.00",
        taxes_fees_total=None,
        cgst="125.00",
        sgst="125.00",
        total="5250.00",
        balance_due="0",
        currency="INR",
    )

    assert validate_invoice(invoice) == []


def test_gst_components_cannot_exceed_aggregate_taxes_and_fees():
    invoice = make_invoice(taxes_fees_total="90.00")

    issues = validate_invoice(invoice)

    assert any("GST components total" in issue for issue in issues)


def test_unexplained_us_total_and_missing_balance_require_review():
    invoice = make_invoice(
        taxes_fees_total=None,
        cgst="0",
        sgst="0",
        igst="0",
        balance_due=None,
    )
    issues = validate_invoice(invoice)
    duplicates = detect_duplicate(invoice, [])
    assessment = PolicyAssessment(
        compliant=True,
        policy_evidence_sufficient=True,
        policy_evidence_reason="The hotel cap is present.",
        claim_evidence_sufficient=False,
        claim_evidence_issues=[
            "Balance due is missing; the zero-balance folio requirement "
            "is unverified.",
            "The invoice has 3 room-charge entries, while the claim form "
            "says 1 night; verify the duration."
        ],
    )

    routing = route_claim(
        validation_issues=issues,
        duplicate_matches=duplicates,
        overall_confidence=invoice.overall_confidence,
        policy_assessment=assessment,
    )

    assert any("92.11 USD" in issue and "unexplained" in issue for issue in issues)
    assert routing["status"] == "HUMAN_REVIEW"
    assert duplicates == []
