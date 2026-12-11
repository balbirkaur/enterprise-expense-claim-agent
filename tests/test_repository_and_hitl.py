"""Integration tests for ClaimRepository, SOX audit events, HITL pause/resume, and duplicates."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from expense_claim_agent.database.repository import ClaimRepository
from expense_claim_agent.graph import nodes as graph_nodes
from expense_claim_agent.graph.workflow import build_claim_workflow
from expense_claim_agent.models.claim import (
    ClaimSubmissionContext,
    ReviewerDecisionRequest,
)
from expense_claim_agent.models.invoice import BillExtraction, InvoiceLineItem
from expense_claim_agent.models.policy import PolicyAssessment, PolicyFlag
from expense_claim_agent.services.claim_service import ClaimService


def test_claim_service_auto_approval_and_hitl_resume_and_duplicate_block(
    tmp_path: Path, monkeypatch
):
    db_file = tmp_path / "test_claims.db"
    repo = ClaimRepository(db_path=db_file)
    monkeypatch.setattr(
        "expense_claim_agent.config.settings.upload_directory", str(tmp_path / "uploads")
    )

    receipt_1 = tmp_path / "hotel_clean.pdf"
    receipt_1.write_bytes(b"%PDF-1.4 clean hotel folio content")

    receipt_2 = tmp_path / "hotel_minibar.pdf"
    receipt_2.write_bytes(b"%PDF-1.4 flagged hotel folio content")

    today = date.today()

    def fake_extract(invoice_path: str) -> BillExtraction:
        if "hotel_clean" in invoice_path:
            return BillExtraction(
                vendor_name="Austin Marriott",
                tax_id="74-2891044",
                invoice_number="FOL-1001",
                invoice_date=today - timedelta(days=2),
                currency="USD",
                line_items=[
                    InvoiceLineItem(
                        description="Conference Room",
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
                overall_confidence=0.97,
            )
        return BillExtraction(
            vendor_name="Chicago Hilton",
            tax_id="36-4192831",
            invoice_number="FOL-2002",
            invoice_date=today - timedelta(days=2),
            currency="USD",
            line_items=[
                InvoiceLineItem(
                    description="Room Rate",
                    category="room_rate",
                    quantity=Decimal("1"),
                    unit_price=Decimal("240.00"),
                    amount=Decimal("240.00"),
                ),
                InvoiceLineItem(
                    description="Mini-Bar Alcohol",
                    category="minibar",
                    amount=Decimal("45.00"),
                ),
            ],
            subtotal=Decimal("285.00"),
            sales_tax=Decimal("30.00"),
            total=Decimal("315.00"),
            balance_due=Decimal("0.00"),
            overall_confidence=0.94,
        )

    def fake_policy_eval(invoice: BillExtraction, **kwargs) -> PolicyAssessment:
        if invoice.invoice_number == "FOL-1001":
            return PolicyAssessment(
                compliant=True,
                evidence_sufficient=True,
                evidence_reason="Verified against Section 4 conference block cap.",
                citations=["Section 4 (Page 4)"],
                required_approver="Direct Manager",
            )
        return PolicyAssessment(
            compliant=False,
            evidence_sufficient=True,
            evidence_reason="Mini-bar item excluded per Section 4.1.",
            policy_flags=[
                PolicyFlag(
                    clause="4.1",
                    page=4,
                    rule="Mini-bar prohibited",
                    observed="Mini-Bar Alcohol $45.00",
                    excess_amount=Decimal("45.00"),
                    severity="HIGH",
                )
            ],
            citations=["Section 4.1 (Page 4)"],
            required_approver="Department VP",
            deductible_amount=Decimal("45.00"),
            recommended_eligible_amount=Decimal("270.00"),
        )

    def fake_audit_summary(**kwargs) -> str:
        return "### Mock SOX Audit Memorandum\nVerified in integration test."

    monkeypatch.setattr(graph_nodes, "extract_invoice", fake_extract)
    monkeypatch.setattr(graph_nodes, "evaluate_policy", fake_policy_eval)
    monkeypatch.setattr(graph_nodes, "generate_audit_summary", fake_audit_summary)

    svc = ClaimService(repository=repo, workflow=build_claim_workflow())

    # 1. Clean submission -> AUTO_APPROVAL
    clean_ctx = ClaimSubmissionContext(
        employee_id="EMP-100",
        employee_name="Priya Sharma",
        expense_category="Hotel",
        business_purpose="Global Enterprise AI Summit 2026 — Austin TX",
        market_tier=2,
        nights=2,
        conference_hotel_block=True,
    )
    claim_1 = svc.submit_claim(receipt_1, "hotel_clean.pdf", clean_ctx)
    assert claim_1["final_status"] == "AUTO_APPROVAL"
    assert claim_1["approved_amount"] == "598.00"
    assert len(claim_1["audit_events"]) == 2

    # 2. Re-submitting identical receipt_1 -> caught by SHA-256 + Tax ID duplicate check
    dup_claim = svc.submit_claim(receipt_1, "renamed_copy.pdf", clean_ctx)
    assert dup_claim["final_status"] == "PENDING_REVIEW"
    assert any("Cryptographic file duplicate" in d for d in dup_claim["duplicate_matches"])

    # 3. Flagged mini-bar submission -> pauses at HITL PENDING_REVIEW -> APPROVED_ADJUSTED
    flagged_ctx = ClaimSubmissionContext(
        employee_id="EMP-200",
        employee_name="Marcus Vance",
        expense_category="Hotel",
        business_purpose="Chicago Enterprise Customer Onsite Review",
        market_tier=2,
        nights=1,
    )
    claim_2 = svc.submit_claim(receipt_2, "hotel_minibar.pdf", flagged_ctx)
    assert claim_2["final_status"] == "PENDING_REVIEW"
    assert claim_2["eligible_amount"] == "270.00"

    resumed = svc.review_claim(
        claim_2["claim_id"],
        ReviewerDecisionRequest(
            reviewer_id="FIN-01",
            reviewer_name="Ananya Desai",
            decision="APPROVED_ADJUSTED",
            approved_amount=Decimal("270.00"),
            comments="Deducted $45.00 mini-bar charge per Section 4.1.",
        ),
    )
    assert resumed["final_status"] == "APPROVED_WITH_DEDUCTIONS"
    assert resumed["approved_amount"] == "270.00"
    assert len(resumed["audit_events"]) == 3

    summary = repo.get_analytics_summary()
    assert summary["total_claims"] == 3
    assert Decimal(summary["policy_savings_amount"]) >= Decimal("45.00")
