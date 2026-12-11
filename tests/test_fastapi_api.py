"""End-to-end tests for FastAPI /api/v1 endpoints, middleware headers, and X-API-Key security."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import SecretStr

from expense_claim_agent.api.main import create_app
from expense_claim_agent.config import settings
from expense_claim_agent.database.repository import ClaimRepository
from expense_claim_agent.graph import nodes as graph_nodes
from expense_claim_agent.graph.workflow import build_claim_workflow
from expense_claim_agent.models.invoice import BillExtraction, InvoiceLineItem
from expense_claim_agent.models.policy import PolicyAssessment
from expense_claim_agent.services.claim_service import ClaimService


def _build_test_client(tmp_path: Path, monkeypatch) -> TestClient:
    repo = ClaimRepository(db_path=tmp_path / "api_claims.db")
    monkeypatch.setattr(settings, "upload_directory", str(tmp_path / "uploads"))

    def fake_extract(invoice_path: str) -> BillExtraction:
        return BillExtraction(
            vendor_name=" Hilton Garden Inn",
            tax_id="94-1234567",
            invoice_number="INV-API-01",
            invoice_date=date.today(),
            currency="USD",
            line_items=[
                InvoiceLineItem(
                    description="Room Rate",
                    category="room_rate",
                    amount=Decimal("220.00"),
                ),
                InvoiceLineItem(
                    description="Spa Treatment",
                    category="entertainment_spa",
                    amount=Decimal("80.00"),
                ),
            ],
            subtotal=Decimal("300.00"),
            sales_tax=Decimal("30.00"),
            total=Decimal("330.00"),
            balance_due=Decimal("0.00"),
            overall_confidence=0.95,
        )

    def fake_policy(invoice: BillExtraction, **kwargs) -> PolicyAssessment:
        return PolicyAssessment(
            compliant=False,
            evidence_sufficient=True,
            evidence_reason="Spa treatment excluded per Section 4.1.",
            citations=["Section 4.1 (Page 4)"],
            required_approver="Direct Manager",
        )

    monkeypatch.setattr(graph_nodes, "extract_invoice", fake_extract)
    monkeypatch.setattr(graph_nodes, "evaluate_policy", fake_policy)
    monkeypatch.setattr(graph_nodes, "generate_audit_summary", lambda **kw: "Mock Audit Memo")
    monkeypatch.setattr(
        "expense_claim_agent.api.main.get_policy_chunk_count",
        lambda: 22,
    )

    svc = ClaimService(repository=repo, workflow=build_claim_workflow())
    return TestClient(create_app(service_override=svc))


def test_api_health_submit_list_detail_review_and_analytics(tmp_path: Path, monkeypatch):
    client = _build_test_client(tmp_path, monkeypatch)

    # Health endpoint + correlation headers
    health = client.get("/api/v1/health", headers={"X-Request-ID": "req-test-123"})
    assert health.status_code == 200
    assert health.headers["X-Request-ID"] == "req-test-123"
    assert "X-Process-Time-Ms" in health.headers
    assert health.json()["policy_chunks_indexed"] == 22

    # Invalid file extension rejected with 400
    bad_resp = client.post(
        "/api/v1/claims",
        files={"file": ("malware.exe", b"binary", "application/octet-stream")},
    )
    assert bad_resp.status_code == 400

    # Valid multipart claim submission
    submit_resp = client.post(
        "/api/v1/claims",
        data={
            "employee_id": "EMP-777",
            "employee_name": "Jordan Lee",
            "department": "Product",
            "expense_category": "Hotel",
            "business_purpose": "Q4 Product Strategy Customer Workshop — Seattle",
            "market_tier": "2",
            "nights": "1",
        },
        files={"file": ("folio.pdf", b"%PDF-1.4 test receipt", "application/pdf")},
    )
    assert submit_resp.status_code == 201
    created = submit_resp.json()
    claim_id = created["claim_id"]
    assert created["final_status"] == "PENDING_REVIEW"
    assert created["eligible_amount"] == "250.00"

    # List & filter
    list_resp = client.get("/api/v1/claims", params={"status": "PENDING_REVIEW"})
    assert list_resp.status_code == 200
    assert list_resp.json()["count"] == 1

    # Detail
    detail_resp = client.get(f"/api/v1/claims/{claim_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["claim_id"] == claim_id

    # Missing claim -> 404
    assert client.get("/api/v1/claims/CLM-DOES-NOT-EXIST").status_code == 404

    # HITL Reviewer decision
    review_resp = client.post(
        f"/api/v1/claims/{claim_id}/review",
        json={
            "reviewer_id": "FIN-09",
            "reviewer_name": "Controller",
            "decision": "APPROVED_ADJUSTED",
            "approved_amount": "250.00",
            "comments": "Excluded $80 spa charge per Section 4.1.",
        },
    )
    assert review_resp.status_code == 200
    assert review_resp.json()["final_status"] == "APPROVED_WITH_DEDUCTIONS"

    # Analytics summary
    analytics_resp = client.get("/api/v1/analytics/summary")
    assert analytics_resp.status_code == 200
    assert analytics_resp.json()["total_claims"] == 1


def test_api_key_authentication_enforced_when_configured(tmp_path: Path, monkeypatch):
    client = _build_test_client(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "api_key", SecretStr("top-secret-enterprise-key"))

    unauth = client.get("/api/v1/claims")
    assert unauth.status_code == 401

    auth = client.get("/api/v1/claims", headers={"X-API-Key": "top-secret-enterprise-key"})
    assert auth.status_code == 200


def test_web_ui_samples_and_inline_document_preview(tmp_path: Path, monkeypatch):
    client = _build_test_client(tmp_path, monkeypatch)

    # Root serves Enterprise FinTech SPA & static assets
    root = client.get("/")
    assert root.status_code == 200
    assert "TechCorp Expense Intelligence" in root.text
    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200

    # Personas & 1-click sample scenarios endpoint
    samples_resp = client.get("/api/v1/samples")
    assert samples_resp.status_code == 200
    assert len(samples_resp.json()["personas"]) >= 4
    assert len(samples_resp.json()["samples"]) == 4

    # 1-click sample execution + inline document preview
    run_resp = client.post("/api/v1/claims/sample/hotel_compliant")
    assert run_resp.status_code == 201
    sample_claim_id = run_resp.json()["claim_id"]

    doc_resp = client.get(f"/api/v1/claims/{sample_claim_id}/document")
    assert doc_resp.status_code == 200
    assert doc_resp.headers["content-type"] == "application/pdf"
    assert doc_resp.content.startswith(b"%PDF-1.4")
