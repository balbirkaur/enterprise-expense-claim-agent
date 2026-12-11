"""Enterprise service orchestrating intake, parallel LangGraph, SqliteSaver, reports, and HITL."""

from __future__ import annotations

import re
import shutil
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from langgraph.types import Command
from pydantic import BaseModel

from expense_claim_agent.config import settings
from expense_claim_agent.database.repository import BASE_DIR, ClaimRepository, get_repository
from expense_claim_agent.graph.workflow import build_claim_workflow
from expense_claim_agent.models.claim import (
    ClaimSubmissionContext,
    EligibilityBreakdown,
    ReviewerDecisionRequest,
)
from expense_claim_agent.models.invoice import BillExtraction
from expense_claim_agent.models.policy import PolicyAssessment
from expense_claim_agent.observability import get_logger, set_correlation_id
from expense_claim_agent.services.duplicate_detector import (
    compute_file_sha256,
    compute_perceptual_hash,
)
from expense_claim_agent.services.report_generator import generate_claim_report

logger = get_logger("services.claim_service")


def _sanitize_filename(name: str) -> str:
    base = Path(name).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("_")
    return cleaned or "receipt.pdf"


def _resolve_upload_dir() -> Path:
    configured = Path(settings.upload_directory)
    if not configured.is_absolute():
        configured = (BASE_DIR / configured).resolve()
    configured.mkdir(parents=True, exist_ok=True)
    return configured


def _coerce_invoice(raw: Any) -> BillExtraction:
    if isinstance(raw, BillExtraction):
        return raw
    if isinstance(raw, BaseModel):
        return BillExtraction.model_validate(raw.model_dump())
    if isinstance(raw, Mapping):
        return BillExtraction.model_validate(raw)
    raise TypeError(f"Unsupported extracted invoice payload: {type(raw)!r}")


def _coerce_policy(raw: Any) -> PolicyAssessment:
    if isinstance(raw, PolicyAssessment):
        return raw
    if isinstance(raw, BaseModel):
        return PolicyAssessment.model_validate(raw.model_dump())
    if isinstance(raw, Mapping):
        return PolicyAssessment.model_validate(raw)
    return PolicyAssessment(
        compliant=False,
        evidence_sufficient=False,
        evidence_reason="Policy assessment unavailable.",
    )


def _coerce_eligibility(
    raw: Any, invoice: BillExtraction, context: ClaimSubmissionContext
) -> EligibilityBreakdown:
    if isinstance(raw, EligibilityBreakdown):
        return raw
    if isinstance(raw, BaseModel):
        return EligibilityBreakdown.model_validate(raw.model_dump())
    if isinstance(raw, Mapping):
        return EligibilityBreakdown.model_validate(raw)
    claimed = context.claimed_amount if context.claimed_amount is not None else invoice.total
    return EligibilityBreakdown(
        currency=invoice.currency,
        gross_invoice_amount=invoice.total,
        claimed_amount=claimed,
        eligible_reimbursable_amount=invoice.total,
    )


class ClaimService:
    """High-level facade shared by the FastAPI backend and Streamlit portal."""

    def __init__(
        self,
        repository: ClaimRepository | None = None,
        workflow: Any | None = None,
        reports_dir: str | Path | None = None,
    ) -> None:
        self.repo = repository or get_repository()
        self.workflow = workflow or build_claim_workflow()
        self.reports_dir = str(reports_dir) if reports_dir else None

    def submit_claim(
        self,
        source_file_path: str | Path,
        original_filename: str,
        context: ClaimSubmissionContext,
    ) -> dict[str, Any]:
        """Persist receipt, execute parallel LangGraph audit, generate PDF report, and log SOX."""
        claim_id = f"CLM-{datetime.now(UTC).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        # Keyed directly by thread_id = claim_id per architecture datasheet
        thread_id = claim_id
        set_correlation_id(claim_id)

        src_path = Path(source_file_path)
        if not src_path.is_file():
            raise FileNotFoundError(f"Receipt file not found: {src_path}")

        safe_name = _sanitize_filename(original_filename)
        upload_dir = _resolve_upload_dir()
        stored_path = upload_dir / f"{claim_id}_{safe_name}"
        shutil.copy2(src_path, stored_path)

        file_sha256 = compute_file_sha256(stored_path)
        perceptual_hash = compute_perceptual_hash(stored_path)
        historical = self.repo.list_duplicate_fingerprints()
        feedback_examples = self.repo.list_reviewer_feedback(
            category=context.expense_category, limit=3
        )

        initial_state: dict[str, Any] = {
            "claim_id": claim_id,
            "invoice_path": str(stored_path),
            "db_path": str(self.repo.db_path),
            "reports_dir": self.reports_dir,
            "market_tier": context.market_tier,
            "nights": context.nights,
            "conference_hotel_block": context.conference_hotel_block,
            "claim_context": context,
            "file_sha256": file_sha256,
            "perceptual_hash": perceptual_hash,
            "existing_invoices": [],
            "historical_records": historical,
            "reviewer_feedback_examples": feedback_examples,
            "node_timings_ms": {},
        }

        config = {"configurable": {"thread_id": thread_id}}
        logger.info(
            f"Submitting claim {claim_id} for employee {context.employee_id} "
            f"(category={context.expense_category}, file={safe_name})"
        )

        result = self.workflow.invoke(initial_state, config=config)

        invoice_model = _coerce_invoice(result.get("invoice"))
        if not invoice_model.vendor_name and invoice_model.total <= Decimal("0"):
            raise ValueError(
                "Invoice extraction returned empty vendor and zero total; "
                "please upload a legible itemized invoice or receipt."
            )

        policy_model = _coerce_policy(result.get("policy_assessment"))
        eligibility_model = _coerce_eligibility(
            result.get("eligibility_breakdown"), invoice_model, context
        )
        routing_result: dict[str, Any] = dict(result.get("routing_result") or {})
        routing_status = routing_result.get("status", "HUMAN_REVIEW")

        final_status = result.get("final_status")
        if not final_status:
            final_status = "PENDING_REVIEW" if routing_status == "HUMAN_REVIEW" else routing_status

        claimed_amount = (
            context.claimed_amount if context.claimed_amount is not None else invoice_model.total
        )
        approved_amount = (
            result.get("approved_amount")
            if result.get("approved_amount") is not None
            else (
                str(eligibility_model.eligible_reimbursable_amount)
                if final_status == "AUTO_APPROVAL"
                else None
            )
        )

        findings_serialized = [
            f.model_dump(mode="json") if isinstance(f, BaseModel) else f
            for f in (result.get("validation_findings") or [])
        ]
        checks_serialized = [
            c.model_dump(mode="json") if isinstance(c, BaseModel) else c
            for c in (result.get("validation_checks") or [])
        ]

        record: dict[str, Any] = {
            "claim_id": claim_id,
            "thread_id": thread_id,
            "employee_id": context.employee_id.strip(),
            "employee_name": context.employee_name.strip(),
            "department": context.department.strip(),
            "expense_category": context.expense_category,
            "business_purpose": context.business_purpose.strip(),
            "claimed_amount": str(claimed_amount),
            "eligible_amount": str(eligibility_model.eligible_reimbursable_amount),
            "approved_amount": approved_amount,
            "currency": invoice_model.currency,
            "vendor_name": invoice_model.vendor_name,
            "tax_id_or_gstin": invoice_model.gstin or invoice_model.tax_id,
            "invoice_number": invoice_model.invoice_number,
            "invoice_date": (
                invoice_model.invoice_date.isoformat() if invoice_model.invoice_date else None
            ),
            "invoice_total": str(invoice_model.total),
            "overall_confidence": invoice_model.overall_confidence,
            "risk_score": int(routing_result.get("risk_score", 0)),
            "risk_tier": routing_result.get("risk_tier", "LOW"),
            "required_approver": routing_result.get("required_approver", "Direct Manager"),
            "routing_status": routing_status,
            "final_status": final_status,
            "file_name": safe_name,
            "file_sha256": file_sha256,
            "perceptual_hash": perceptual_hash,
            "stored_file_path": str(stored_path),
            "claim_context": context.model_dump(mode="json"),
            "invoice": invoice_model.model_dump(mode="json"),
            "validation_issues": result.get("validation_issues", []),
            "validation_findings": findings_serialized,
            "validation_checks": checks_serialized,
            "gstin_registry": result.get("gstin_registry"),
            "eligibility": eligibility_model.model_dump(mode="json"),
            "duplicate_matches": result.get("duplicate_matches", []),
            "duplicate_report": result.get("duplicate_report", {}),
            "policy_assessment": policy_model.model_dump(mode="json"),
            "routing_result": routing_result,
            "audit_summary": result.get("audit_summary", ""),
            "report_path": result.get("report_path"),
            "node_timings_ms": result.get("node_timings_ms", {}),
        }

        # Ensure an interim PDF decision certificate exists even while paused at human_review
        if not record["report_path"]:
            interim_rep = generate_claim_report(record, reports_dir=self.reports_dir)
            record["report_path"] = interim_rep["pdf_path"]

        self.repo.save_claim(record)
        self.repo.append_audit_event(
            claim_id=claim_id,
            event_type="CLAIM_SUBMITTED",
            actor=f"{context.employee_name} ({context.employee_id})",
            previous_status=None,
            new_status="PROCESSING",
            details={
                "category": context.expense_category,
                "claimed_amount": str(claimed_amount),
                "currency": invoice_model.currency,
                "file_name": safe_name,
                "file_sha256": file_sha256[:16],
            },
        )
        self.repo.append_audit_event(
            claim_id=claim_id,
            event_type=(
                "WORKFLOW_AUTO_APPROVED"
                if final_status == "AUTO_APPROVAL"
                else "WORKFLOW_PAUSED_FOR_REVIEW"
            ),
            actor="LangGraph Parallel Control Engine",
            previous_status="PROCESSING",
            new_status=final_status,
            details={
                "risk_score": record["risk_score"],
                "risk_tier": record["risk_tier"],
                "required_approver": record["required_approver"],
                "eligible_amount": record["eligible_amount"],
                "report_path": record["report_path"],
                "reasons": routing_result.get("reason", []),
            },
        )

        hydrated = self.repo.get_claim(claim_id)
        assert hydrated is not None
        return hydrated

    def review_claim(
        self,
        claim_id: str,
        review: ReviewerDecisionRequest,
    ) -> dict[str, Any]:
        """Resume a SqliteSaver HITL checkpoint, regenerate PDF report, and save feedback."""
        set_correlation_id(claim_id)
        existing = self.repo.get_claim(claim_id)
        if existing is None:
            raise KeyError(f"Claim '{claim_id}' not found.")

        previous_status = existing["final_status"]
        thread_id = existing["thread_id"]
        config = {"configurable": {"thread_id": thread_id}}

        eligible_dec = Decimal(str(existing["eligible_amount"] or existing["invoice_total"]))
        if review.decision == "REJECTED":
            resolved_approved: Decimal | None = Decimal("0.00")
        elif review.decision == "PENDING_CLARIFICATION":
            resolved_approved = None
        elif review.approved_amount is not None:
            resolved_approved = review.approved_amount.quantize(Decimal("0.01"))
        else:
            resolved_approved = eligible_dec

        resume_payload = {
            "reviewer_id": review.reviewer_id,
            "reviewer_name": review.reviewer_name,
            "decision": review.decision,
            "approved_amount": str(resolved_approved) if resolved_approved is not None else None,
            "comments": review.comments,
        }

        new_status: str | None = None
        resumed_report_path: str | None = None
        try:
            state_snapshot = self.workflow.get_state(config)
            if state_snapshot and getattr(state_snapshot, "next", None):
                resumed = self.workflow.invoke(Command(resume=resume_payload), config=config)
                new_status = resumed.get("final_status")
                resumed_report_path = resumed.get("report_path")
        except Exception as exc:
            logger.info(
                f"SqliteSaver checkpoint unavailable for {claim_id} ({exc}); "
                "applying persisted state transition."
            )

        if not new_status:
            status_map = {
                "APPROVED": "APPROVED_BY_REVIEWER",
                "APPROVED_ADJUSTED": "APPROVED_WITH_DEDUCTIONS",
                "PENDING_CLARIFICATION": "PENDING_CLARIFICATION",
                "REJECTED": "REJECTED_BY_REVIEWER",
            }
            new_status = status_map[review.decision]

        now = datetime.now(UTC).isoformat()
        existing.update(
            {
                "final_status": new_status,
                "approved_amount": (
                    str(resolved_approved) if resolved_approved is not None else None
                ),
                "reviewer_id": review.reviewer_id.strip(),
                "reviewer_name": review.reviewer_name.strip(),
                "reviewer_decision": review.decision,
                "reviewer_comments": review.comments.strip(),
                "reviewed_at": now,
            }
        )

        if resumed_report_path:
            existing["report_path"] = resumed_report_path
        else:
            final_rep = generate_claim_report(existing, reports_dir=self.reports_dir)
            existing["report_path"] = final_rep["pdf_path"]

        self.repo.save_claim(existing)

        # Persist to dedicated reviewer_feedback memory table for threshold/prompt calibration
        self.repo.record_reviewer_feedback(
            claim_record=existing,
            reviewer_id=review.reviewer_id.strip(),
            reviewer_decision=review.decision,
            reviewer_approved_amount=resolved_approved,
            reviewer_comments=review.comments.strip(),
        )

        self.repo.append_audit_event(
            claim_id=claim_id,
            event_type="REVIEWER_DECISION_RECORDED",
            actor=f"{review.reviewer_name} ({review.reviewer_id})",
            previous_status=previous_status,
            new_status=new_status,
            details={
                "decision": review.decision,
                "approved_amount": (
                    str(resolved_approved) if resolved_approved is not None else None
                ),
                "report_path": existing["report_path"],
                "comments": review.comments,
            },
        )

        updated = self.repo.get_claim(claim_id)
        assert updated is not None
        return updated


_default_service: ClaimService | None = None


def get_claim_service() -> ClaimService:
    """Return shared ClaimService singleton."""
    global _default_service
    if _default_service is None:
        _default_service = ClaimService()
    return _default_service
