"""Comprehensive tests for multi-category deterministic validation and eligibility calculation."""

from datetime import date, timedelta
from decimal import Decimal

from expense_claim_agent.models.claim import ClaimSubmissionContext
from expense_claim_agent.models.invoice import BillExtraction, InvoiceLineItem
from expense_claim_agent.services.financial_validator import (
    validate_claim_financials,
    validate_gstin,
    validate_invoice,
)


def test_gstin_validation_checks_format_and_state_code():
    assert validate_gstin("29ABCDE1234F1Z5") is None
    assert validate_gstin("INVALID123") is not None
    assert validate_gstin("90ABCDE1234F1Z5") is not None


def test_mixed_cgst_igst_and_total_mismatch_detected():
    inv = BillExtraction(
        vendor_name="Taj Residency",
        gstin="29ABCDE1234F1Z5",
        invoice_number="TAJ-901",
        invoice_date=date.today(),
        subtotal=Decimal("1000.00"),
        cgst=Decimal("90.00"),
        sgst=Decimal("60.00"),
        igst=Decimal("180.00"),
        total=Decimal("1200.00"),
        overall_confidence=0.95,
    )
    issues = validate_invoice(inv)
    assert any("Invoice total mismatch" in i for i in issues)
    assert any("Both CGST and IGST" in i for i in issues)
    assert any("CGST (90.00) and SGST (60.00) should be equal" in i for i in issues)


def test_hotel_deducts_minibar_spa_laundry_and_rate_overage():
    today = date.today()
    inv = BillExtraction(
        vendor_name="Chicago Hilton",
        tax_id="36-4192831",
        invoice_number="FOL-99104",
        invoice_date=today - timedelta(days=3),
        currency="USD",
        line_items=[
            InvoiceLineItem(
                description="King Room (2 nights)",
                category="room_rate",
                quantity=Decimal("2"),
                unit_price=Decimal("295.00"),
                amount=Decimal("590.00"),
            ),
            InvoiceLineItem(
                description="In-Room Mini-Bar",
                category="minibar",
                amount=Decimal("48.00"),
            ),
            InvoiceLineItem(
                description="Spa Massage",
                category="entertainment_spa",
                amount=Decimal("120.00"),
            ),
            InvoiceLineItem(
                description="Express Laundry",
                category="laundry",
                amount=Decimal("35.00"),
            ),
        ],
        subtotal=Decimal("793.00"),
        sales_tax=Decimal("95.16"),
        total=Decimal("888.16"),
        balance_due=Decimal("0.00"),
        payment_status="PAID IN FULL",
        payment_card_last4="5678",
        overall_confidence=0.97,
    )
    ctx = ClaimSubmissionContext(
        employee_id="EMP-2089",
        employee_name="Marcus Vance",
        expense_category="Hotel",
        business_purpose="Q4 Enterprise Customer Onsite Meetings — Chicago",
        submission_date=today,
        market_tier=2,
        nights=2,
        conference_hotel_block=False,
    )

    issues, findings, eligibility = validate_claim_financials(inv, ctx)
    codes = {f.code for f in findings}
    assert "HOTEL_NON_REIMBURSABLE_ITEM" in codes
    assert "HOTEL_LAUNDRY_UNDER_5_NIGHTS" in codes
    assert "HOTEL_NIGHTLY_RATE_EXCEEDED" in codes
    # Non-reimbursable: 48 + 120 + 35 = 203.00; Room overage: 590 - 500 = 90.00 -> Total 293.00
    assert eligibility.non_reimbursable_deductions == Decimal("203.00")
    assert eligibility.cap_overage_deductions == Decimal("90.00")
    assert eligibility.eligible_reimbursable_amount == Decimal("595.16")
    assert len(issues) >= 3


def test_hotel_conference_block_honored_only_with_corp_tech_04():
    today = date.today()
    inv = BillExtraction(
        vendor_name="Austin Marriott",
        tax_id="74-2891044",
        invoice_number="FOL-88412",
        invoice_date=today - timedelta(days=2),
        currency="USD",
        line_items=[
            InvoiceLineItem(
                description="Conference Room Rate",
                category="room_rate",
                quantity=Decimal("2"),
                unit_price=Decimal("260.00"),
                amount=Decimal("520.00"),
            )
        ],
        subtotal=Decimal("520.00"),
        sales_tax=Decimal("78.00"),
        total=Decimal("598.00"),
        balance_due=Decimal("0.00"),
        corporate_rate_code="CORP-TECH-04",
        payment_card_last4="5678",
        overall_confidence=0.98,
    )
    ctx = ClaimSubmissionContext(
        employee_id="EMP-1042",
        employee_name="Priya Sharma",
        expense_category="Hotel",
        business_purpose="Global Enterprise AI Summit 2026 — Austin TX",
        submission_date=today,
        market_tier=2,
        nights=2,
        conference_hotel_block=True,
    )
    issues, _, eligibility = validate_claim_financials(inv, ctx)
    assert issues == []
    assert eligibility.total_deductions == Decimal("0.00")
    assert eligibility.eligible_reimbursable_amount == Decimal("598.00")


def test_meals_excessive_gratuity_and_individual_alcohol_deducted():
    today = date.today()
    inv = BillExtraction(
        vendor_name="Bistro Grill",
        invoice_number="CHK-100",
        invoice_date=today - timedelta(days=1),
        currency="USD",
        line_items=[
            InvoiceLineItem(description="Steak Dinner", category="meal", amount=Decimal("60.00")),
            InvoiceLineItem(description="Craft Beer", category="alcohol", amount=Decimal("15.00")),
        ],
        subtotal=Decimal("75.00"),
        sales_tax=Decimal("6.00"),
        tip_amount=Decimal("22.50"),  # 30% tip -> max allowed 20% = 15.00 -> excess 7.50
        total=Decimal("103.50"),
        overall_confidence=0.96,
    )
    ctx = ClaimSubmissionContext(
        expense_category="Meals",
        meal_type="Individual Overnight",
        business_purpose="Overnight travel dinner during NYC client workshop",
        submission_date=today,
    )
    _, findings, eligibility = validate_claim_financials(inv, ctx)
    codes = {f.code for f in findings}
    assert "MEAL_PROHIBITED_ALCOHOL" in codes
    assert "EXCESSIVE_GRATUITY_OVER_25" in codes
    assert eligibility.non_reimbursable_deductions == Decimal("15.00")
    assert eligibility.cap_overage_deductions == Decimal("7.50")
    assert eligibility.eligible_reimbursable_amount == Decimal("81.00")


def test_conference_po_gate_and_gift_card_prohibition_and_60_day_forfeiture():
    today = date.today()
    # 1) Conference > $1,000 without PO
    conf_inv = BillExtraction(
        vendor_name="CNCF",
        invoice_number="CNCF-77",
        invoice_date=today - timedelta(days=5),
        currency="USD",
        line_items=[
            InvoiceLineItem(
                description="Delegate Pass", category="conference", amount=Decimal("1350.00")
            ),
            InvoiceLineItem(
                description="VIP Gala Dinner", category="vip_gala", amount=Decimal("250.00")
            ),
        ],
        subtotal=Decimal("1600.00"),
        total=Decimal("1600.00"),
        overall_confidence=0.95,
    )
    conf_ctx = ClaimSubmissionContext(
        expense_category="Conferences & Training",
        business_purpose="KubeCon 2026 Engineering Summit Attendance",
        submission_date=today,
    )
    _, conf_findings, conf_elig = validate_claim_financials(conf_inv, conf_ctx)
    assert any(f.code == "CONFERENCE_MISSING_PO" for f in conf_findings)
    assert conf_elig.eligible_reimbursable_amount == Decimal("1350.00")

    # 2) Client gift card + > 60 day forfeiture
    gift_inv = BillExtraction(
        vendor_name="Retail Store",
        invoice_number="GFT-01",
        invoice_date=today - timedelta(days=75),
        currency="USD",
        line_items=[
            InvoiceLineItem(
                description="Amazon Gift Card", category="gift_card", amount=Decimal("75.00")
            )
        ],
        subtotal=Decimal("75.00"),
        total=Decimal("75.00"),
        overall_confidence=0.95,
    )
    gift_ctx = ClaimSubmissionContext(
        expense_category="Client Gifts",
        business_purpose="Year-end appreciation token for enterprise partner",
        submission_date=today,
    )
    _, gift_findings, gift_elig = validate_claim_financials(gift_inv, gift_ctx)
    gift_codes = {f.code for f in gift_findings}
    assert "FORFEITED_OVER_60_DAYS" in gift_codes
    assert "PROHIBITED_GIFT_CARD" in gift_codes
    assert gift_elig.eligible_reimbursable_amount == Decimal("0.00")
