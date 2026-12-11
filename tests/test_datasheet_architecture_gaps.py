"""Tests proving 100% alignment with all 5 datasheet architecture capabilities."""

from __future__ import annotations

import threading
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from expense_claim_agent.api.main import create_app
from expense_claim_agent.config import settings
from expense_claim_agent.database.repository import ClaimRepository
from expense_claim_agent.graph import nodes as graph_nodes
from expense_claim_agent.graph.workflow import build_claim_workflow
from expense_claim_agent.models.claim import (
    ClaimSubmissionContext,
    DuplicateCheckReport,
    ReviewerDecisionRequest,
)
from expense_claim_agent.models.invoice import BillExtraction, InvoiceLineItem
from expense_claim_agent.models.policy import PolicyAssessment
from expense_claim_agent.services.claim_service import ClaimService
from expense_claim_agent.services.duplicate_detector import analyze_duplicates_against_ledger
from expense_claim_agent.services.financial_validator import evaluate_validation_checklist
from expense_claim_agent.services.gstin_registry import (
    compute_gstin_check_digit,
    gstin_lookup,
    register_mock_gstin,
)


def test_gap1_true_parallel_fanout_and_fanin_execution(tmp_path: Path, monkeypatch):
    """Prove duplicate_detection and policy_evaluation run concurrently via Barrier(2)."""
    barrier = threading.Barrier(2, timeout=4.0)
    parallel_verified = {"dup": False, "pol": False}

    def fake_extract(invoice_path: str) -> BillExtraction:
        return BillExtraction(
            vendor_name="Hotel Sunrise Pvt Ltd",
            gstin="27AABCS1234F1Z5",
            invoice_number="HS/2526/0891",
            invoice_date=date.today(),
            subtotal=Decimal("5000.00"),
            cgst=Decimal("125.00"),
            sgst=Decimal("125.00"),
            total=Decimal("5250.00"),
            currency="INR",
            overall_confidence=0.95,
        )

    def concurrent_dup_check(*args, **kwargs) -> DuplicateCheckReport:
        barrier.wait()
        parallel_verified["dup"] = True
        return DuplicateCheckReport(is_duplicate=False, near_matches=[], dup_flags=[])

    def concurrent_policy_eval(*args, **kwargs) -> PolicyAssessment:
        barrier.wait()
        parallel_verified["pol"] = True
        return PolicyAssessment(
            compliant=True,
            evidence_sufficient=True,
            evidence_reason="Compliant stay.",
            citations=["Section 4 (Page 4)"],
        )

    monkeypatch.setattr(graph_nodes, "extract_invoice", fake_extract)
    monkeypatch.setattr(graph_nodes, "analyze_duplicates_against_ledger", concurrent_dup_check)
    monkeypatch.setattr(graph_nodes, "evaluate_policy", concurrent_policy_eval)
    monkeypatch.setattr(graph_nodes, "generate_audit_summary", lambda **kw: "Parallel Summary OK")

    wf = build_claim_workflow(checkpoint_db_path=tmp_path / "parallel_cp.db")
    receipt = tmp_path / "bill.pdf"
    receipt.write_bytes(b"%PDF-1.4 sample")

    out = wf.invoke(
        {
            "claim_id": "CLM-PARALLEL-01",
            "invoice_path": str(receipt),
            "db_path": str(tmp_path / "reg.db"),
            "reports_dir": str(tmp_path / "reports"),
            "market_tier": 2,
            "nights": 2,
        },
        config={"configurable": {"thread_id": "CLM-PARALLEL-01"}},
    )

    assert parallel_verified == {"dup": True, "pol": True}
    assert out["final_status"] == "AUTO_APPROVAL"
    assert "duplicate_detection" in out["node_timings_ms"]
    assert "policy_evaluation" in out["node_timings_ms"]
    assert Path(out["report_path"]).is_file()


def test_gap2_gstin_registry_checksum_and_pass_fail_checklist(tmp_path: Path):
    """Verify gstin_lookup mock registry, Modulo-36 checksum, and 8-rule pass/fail checks."""
    reg_db = tmp_path / "gstin_test.db"
    prefix = "27AABCS1234F1Z"
    valid_gstin = prefix + compute_gstin_check_digit(prefix)
    register_mock_gstin(valid_gstin, "Hotel Sunrise Pvt Ltd", status="Active", db_path=reg_db)

    active_res = gstin_lookup(valid_gstin, db_path=reg_db)
    assert active_res["valid"] is True
    assert active_res["checksum_valid"] is True
    assert active_res["status"] == "Active"
    assert active_res["legal_name"] == "Hotel Sunrise Pvt Ltd"

    # Cancelled GSTIN triggers CRITICAL finding and 'fail' in validation_checks
    cancelled_inv = BillExtraction(
        vendor_name="Metro Grand Hospitality Pvt Ltd",
        gstin="07AABCF9999K1Z2",
        invoice_number="MG-404",
        invoice_date=date.today(),
        subtotal=Decimal("2000.00"),
        cgst=Decimal("100.00"),
        sgst=Decimal("100.00"),
        total=Decimal("2200.00"),
        currency="INR",
        overall_confidence=0.96,
    )
    _, findings, _, checks, gst_info = evaluate_validation_checklist(
        cancelled_inv, context=None, db_path=reg_db
    )
    assert gst_info is not None and gst_info["status"] == "Cancelled"
    assert any(f.code == "INACTIVE_GSTIN_REGISTRY" for f in findings)
    check_map = {c.rule: c.status for c in checks}
    assert check_map["gstin_registry"] == "fail"
    assert check_map["gst_and_total_math"] == "pass"


def test_gap3_fuzzy_2pct_3day_tolerance_and_near_matches():
    """Verify ±2% amount & ±3-day date fuzzy matching plus sub-threshold near_matches."""
    base_date = date(2026, 11, 20)
    historical = [
        {
            "claim_id": "CLM-2026-0098",
            "employee_id": "EMP-1043",
            "vendor_name": "Hotel Sunrise Pvt Ltd",
            "tax_id_or_gstin": "27AABCS1234F1Z5",
            "invoice_number": "HS/2526/0100",
            "invoice_date": "2026-10-05",
            "invoice_total": "8900.00",
        },
        {
            "claim_id": "CLM-2026-0115",
            "employee_id": "EMP-1043",
            "vendor_name": "Austin Grand Marriott",
            "tax_id_or_gstin": "74-2891044",
            "invoice_number": "FOL-500",
            "invoice_date": base_date.isoformat(),
            "invoice_total": "500.00",
        },
    ]

    # 1) Same vendor, +1.6% amount ($508 vs $500), +2 days shifted -> caught as fuzzy duplicate
    altered_bill = BillExtraction(
        vendor_name="Austin Grand Marriott Hotel",
        invoice_number="FOL-500-EDITED",
        invoice_date=base_date + timedelta(days=2),
        total=Decimal("508.00"),
        currency="USD",
        overall_confidence=0.95,
    )
    rep_dup = analyze_duplicates_against_ledger(altered_bill, historical)
    assert rep_dup.is_duplicate is True
    assert any("±2%" in f for f in rep_dup.dup_flags)

    # 2) Same vendor (Hotel Sunrise), different month & amount -> logged as near_match (0.42)
    other_trip_bill = BillExtraction(
        vendor_name="Hotel Sunrise Pvt Ltd",
        gstin="27AABCS1234F1Z5",
        invoice_number="HS/2526/0891",
        invoice_date=base_date,
        total=Decimal("5250.00"),
        currency="INR",
        overall_confidence=0.95,
    )
    rep_near = analyze_duplicates_against_ledger(other_trip_bill, historical)
    assert rep_near.is_duplicate is False
    assert len(rep_near.near_matches) == 1
    assert rep_near.near_matches[0].claim_id == "CLM-2026-0098"
    assert rep_near.near_matches[0].score == 0.42
    assert "same vendor" in rep_near.near_matches[0].why


def test_gap4_and_gap5_sqlitesaver_restart_feedback_and_pdf_report_api(tmp_path: Path, monkeypatch):
    """Prove SqliteSaver resumes across separate workflow instances, feedback & PDF report."""
    monkeypatch.setattr(settings, "upload_directory", str(tmp_path / "uploads"))
    claims_db = tmp_path / "claims.db"
    cp_db = tmp_path / "checkpoints.db"
    reports_dir = tmp_path / "reports"

    def fake_extract(invoice_path: str) -> BillExtraction:
        return BillExtraction(
            vendor_name="Hotel Sunrise Pvt Ltd",
            gstin="27AABCS1234F1Z5",
            invoice_number="HS/2526/0891",
            invoice_date=date.today(),
            currency="USD",
            line_items=[
                InvoiceLineItem(description="Room", category="room_rate", amount=Decimal("300.00")),
                InvoiceLineItem(
                    description="Mini-Bar", category="minibar", amount=Decimal("50.00")
                ),
            ],
            subtotal=Decimal("350.00"),
            total=Decimal("350.00"),
            balance_due=Decimal("0.00"),
            overall_confidence=0.93,
        )

    def fake_policy(invoice: BillExtraction, **kwargs) -> PolicyAssessment:
        return PolicyAssessment(
            compliant=False,
            evidence_sufficient=True,
            evidence_reason="Mini-bar & Tier-2 cap exceeded.",
            citations=["Section 4.1 (Page 4)"],
            required_approver="Department VP",
        )

    monkeypatch.setattr(graph_nodes, "extract_invoice", fake_extract)
    monkeypatch.setattr(graph_nodes, "evaluate_policy", fake_policy)
    monkeypatch.setattr(graph_nodes, "generate_audit_summary", lambda **kw: "Datasheet Memo")
    monkeypatch.setattr("expense_claim_agent.api.main.get_policy_chunk_count", lambda: 21)

    repo = ClaimRepository(db_path=claims_db)
    wf_instance_1 = build_claim_workflow(checkpoint_db_path=cp_db)
    svc_1 = ClaimService(repository=repo, workflow=wf_instance_1, reports_dir=reports_dir)

    receipt = tmp_path / "folio.pdf"
    receipt.write_bytes(b"%PDF-1.4 folio")
    submitted = svc_1.submit_claim(
        source_file_path=receipt,
        original_filename="folio.pdf",
        context=ClaimSubmissionContext(
            employee_id="EMP-1043",
            employee_name="Karan Verma",
            expense_category="Hotel",
            business_purpose="Bengaluru Architecture Summit 2026",
            market_tier=2,
            nights=1,
        ),
    )
    cid = submitted["claim_id"]
    assert submitted["thread_id"] == cid
    assert submitted["final_status"] == "PENDING_REVIEW"
    assert Path(submitted["report_path"]).is_file()

    # Simulate process restart: brand-new workflow instance backed by the same SqliteSaver file
    wf_instance_2 = build_claim_workflow(checkpoint_db_path=cp_db)
    snapshot = wf_instance_2.get_state({"configurable": {"thread_id": cid}})
    assert "human_review" in snapshot.next

    svc_2 = ClaimService(repository=repo, workflow=wf_instance_2, reports_dir=reports_dir)
    finalized = svc_2.review_claim(
        cid,
        ReviewerDecisionRequest(
            reviewer_id="MGR-07",
            reviewer_name="Ananya Desai",
            decision="APPROVED_ADJUSTED",
            approved_amount=Decimal("250.00"),
            comments="Approve at Tier-2 cap ($250), exclude mini-bar ($50).",
        ),
    )
    assert finalized["final_status"] == "APPROVED_WITH_DEDUCTIONS"
    assert finalized["approved_amount"] == "250.00"
    assert Path(finalized["report_path"]).read_bytes().startswith(b"%PDF-1.4")

    # Verify reviewer_feedback table recorded row + API endpoints serve PDF/GSTIN/feedback
    client = TestClient(create_app(service_override=svc_2))
    rep_resp = client.get(f"/api/v1/claims/{cid}/report")
    assert rep_resp.status_code == 200
    assert rep_resp.headers["content-type"] == "application/pdf"

    fb_resp = client.get("/api/v1/feedback")
    assert fb_resp.status_code == 200
    assert fb_resp.json()["count"] == 1
    assert fb_resp.json()["items"][0]["reviewer_id"] == "MGR-07"

    gst_resp = client.get("/api/v1/gstin/27AABCS1234F1Z5")
    assert gst_resp.status_code == 200
    assert gst_resp.json()["status"] == "Active"
