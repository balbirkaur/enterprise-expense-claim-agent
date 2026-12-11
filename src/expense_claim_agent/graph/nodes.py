"""LangGraph execution nodes supporting parallel audit fan-out/fan-in and report generation."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from expense_claim_agent.models.claim import ClaimSubmissionContext
from expense_claim_agent.observability import get_logger, timed_stage
from expense_claim_agent.services.audit_summary import generate_audit_summary
from expense_claim_agent.services.claim_router import route_claim
from expense_claim_agent.services.duplicate_detector import (
    analyze_duplicates_against_ledger,
    detect_duplicate,
)
from expense_claim_agent.services.financial_validator import evaluate_validation_checklist
from expense_claim_agent.services.invoice_extractor import extract_invoice
from expense_claim_agent.services.policy_evaluator import evaluate_policy
from expense_claim_agent.services.report_generator import generate_claim_report

logger = get_logger("graph.nodes")


def _resolve_context(state: dict[str, Any]) -> ClaimSubmissionContext | None:
    raw = state.get("claim_context")
    if raw is None:
        return None
    if isinstance(raw, ClaimSubmissionContext):
        return raw
    if isinstance(raw, dict):
        return ClaimSubmissionContext.model_validate(raw)
    return None


def validate_claim_input_node(state: dict[str, Any]) -> dict[str, Any]:
    timings: dict[str, float] = {}
    with timed_stage("validate_claim_input", timings, logger):
        market_tier = state.get("market_tier", 2)
        if market_tier not in (1, 2, 3):
            raise ValueError("market_tier must be 1, 2, or 3.")

        nights = state.get("nights", 1)
        if nights < 1:
            raise ValueError("nights must be at least 1.")

    return {"node_timings_ms": timings}


def extract_invoice_node(state: dict[str, Any]) -> dict[str, Any]:
    timings: dict[str, float] = {}
    with timed_stage("extract_invoice", timings, logger):
        invoice = extract_invoice(state["invoice_path"])
    return {"invoice": invoice, "node_timings_ms": timings}


def financial_validation_node(state: dict[str, Any]) -> dict[str, Any]:
    timings: dict[str, float] = {}
    context = _resolve_context(state)
    with timed_stage("financial_validation", timings, logger):
        issues, findings, eligibility, checks, gstin_info = evaluate_validation_checklist(
            invoice=state["invoice"],
            context=context,
            db_path=state.get("db_path"),
        )
    return {
        "validation_issues": issues,
        "validation_findings": findings,
        "validation_checks": checks,
        "gstin_registry": gstin_info,
        "eligibility_breakdown": eligibility,
        "node_timings_ms": timings,
    }


def duplicate_detection_node(state: dict[str, Any]) -> dict[str, Any]:
    """Block 3a (Parallel branch): 3-layer exact, hash, and ±2%/±3d fuzzy duplicate check."""
    timings: dict[str, float] = {}
    with timed_stage("duplicate_detection", timings, logger):
        matches: list[str] = []
        existing_models = state.get("existing_invoices") or []
        if existing_models:
            matches.extend(detect_duplicate(state["invoice"], existing_models))

        historical_records = state.get("historical_records") or []
        report_obj = analyze_duplicates_against_ledger(
            candidate=state["invoice"],
            historical_records=historical_records,
            file_sha256=state.get("file_sha256"),
            perceptual_hash=state.get("perceptual_hash"),
            exclude_claim_id=state.get("claim_id"),
        )
        for flag in report_obj.dup_flags:
            if flag not in matches:
                matches.append(flag)

        report_dict = report_obj.model_dump(mode="json")
        report_dict["is_duplicate"] = bool(matches)
        report_dict["dup_flags"] = matches

    return {
        "duplicate_matches": matches,
        "duplicate_report": report_dict,
        "node_timings_ms": timings,
    }


def policy_evaluation_node(state: dict[str, Any]) -> dict[str, Any]:
    """Block 3b (Parallel branch): Grounded ChromaDB policy RAG evaluation."""
    timings: dict[str, float] = {}
    context = _resolve_context(state)
    with timed_stage("policy_evaluation", timings, logger):
        assessment = evaluate_policy(
            invoice=state["invoice"],
            market_tier=state.get("market_tier", 2),
            nights=state.get("nights", 1),
            conference_hotel_block=state.get("conference_hotel_block", False),
            context=context,
            feedback_examples=state.get("reviewer_feedback_examples"),
        )
    return {"policy_assessment": assessment, "node_timings_ms": timings}


def audit_summary_node(state: dict[str, Any]) -> dict[str, Any]:
    """Block 3c (Fan-in): Synthesizes findings from validation, 3a duplicate, and 3b policy."""
    timings: dict[str, float] = {}
    context = _resolve_context(state)
    with timed_stage("audit_summary", timings, logger):
        preview_routing = state.get("routing_result") or route_claim(
            validation_issues=state["validation_issues"],
            duplicate_matches=state["duplicate_matches"],
            overall_confidence=state["invoice"].overall_confidence,
            policy_assessment=state["policy_assessment"],
            findings=state.get("validation_findings"),
            eligibility=state.get("eligibility_breakdown"),
        )
        summary = generate_audit_summary(
            invoice=state["invoice"],
            validation_issues=state["validation_issues"],
            duplicate_matches=state["duplicate_matches"],
            policy_assessment=state["policy_assessment"],
            routing_result=preview_routing,
            context=context,
            eligibility=state.get("eligibility_breakdown"),
        )
    return {"audit_summary": summary, "node_timings_ms": timings}


def claim_routing_node(state: dict[str, Any]) -> dict[str, Any]:
    """Block 4: Deterministic conditional router and 0–100 risk score calculator."""
    timings: dict[str, float] = {}
    with timed_stage("claim_routing", timings, logger):
        result = route_claim(
            validation_issues=state["validation_issues"],
            duplicate_matches=state["duplicate_matches"],
            overall_confidence=state["invoice"].overall_confidence,
            policy_assessment=state["policy_assessment"],
            findings=state.get("validation_findings"),
            eligibility=state.get("eligibility_breakdown"),
        )
    return {"routing_result": result, "node_timings_ms": timings}


def auto_approve_node(state: dict[str, Any]) -> dict[str, Any]:
    """Block 5a: Touchless auto-approval branch for clean, high-confidence claims."""
    timings: dict[str, float] = {}
    with timed_stage("auto_approve", timings, logger):
        elig = state.get("eligibility_breakdown")
        invoice = state["invoice"]
        if hasattr(elig, "eligible_reimbursable_amount"):
            approved = str(elig.eligible_reimbursable_amount)
        elif isinstance(elig, dict) and "eligible_reimbursable_amount" in elig:
            approved = str(elig["eligible_reimbursable_amount"])
        else:
            approved = str(invoice.total)

    return {
        "reviewer_id": "system",
        "reviewer_name": "Automated Control Engine",
        "reviewer_decision": "AUTO_APPROVED",
        "approved_amount": approved,
        "final_status": "AUTO_APPROVAL",
        "node_timings_ms": timings,
    }


def human_review_node(state: dict[str, Any]) -> dict[str, Any]:
    """Block 5b: Human-in-the-loop pause checkpoint via LangGraph interrupt()."""
    from langgraph.types import interrupt

    review_result = interrupt(
        {
            "message": "This expense claim requires human review.",
            "claim_id": state.get("claim_id"),
            "routing": state["routing_result"],
            "audit_summary": state["audit_summary"],
        }
    )

    decision = review_result["decision"]
    status_map = {
        "APPROVED": "APPROVED_BY_REVIEWER",
        "APPROVED_ADJUSTED": "APPROVED_WITH_DEDUCTIONS",
        "PENDING_CLARIFICATION": "PENDING_CLARIFICATION",
        "REJECTED": "REJECTED_BY_REVIEWER",
    }
    final_status = status_map.get(decision, "PENDING_REVIEW")
    approved_amt = review_result.get("approved_amount")

    return {
        "reviewer_id": review_result.get("reviewer_id", ""),
        "reviewer_name": review_result.get("reviewer_name", ""),
        "reviewer_decision": decision,
        "reviewer_comments": review_result.get("comments", ""),
        "approved_amount": str(approved_amt) if approved_amt is not None else None,
        "final_status": final_status,
    }


def report_and_notify_node(state: dict[str, Any]) -> dict[str, Any]:
    """Block 6: Merge branch writing reports/<claim_id>.pdf & .html and notification status."""
    timings: dict[str, float] = {}
    with timed_stage("report_and_notify", timings, logger):
        routing_status = state["routing_result"]["status"]
        final_status = state.get("final_status")
        if not final_status:
            if routing_status == "HUMAN_REVIEW":
                decision = state.get("reviewer_decision", "PENDING")
                status_map = {
                    "APPROVED": "APPROVED_BY_REVIEWER",
                    "APPROVED_ADJUSTED": "APPROVED_WITH_DEDUCTIONS",
                    "PENDING_CLARIFICATION": "PENDING_CLARIFICATION",
                    "REJECTED": "REJECTED_BY_REVIEWER",
                }
                final_status = status_map.get(decision, "PENDING_REVIEW")
            else:
                final_status = routing_status

        context = _resolve_context(state)
        inv = state.get("invoice")
        inv_dict = inv.model_dump(mode="json") if isinstance(inv, BaseModel) else (inv or {})
        elig = state.get("eligibility_breakdown")
        elig_dict = elig.model_dump(mode="json") if isinstance(elig, BaseModel) else (elig or {})
        pol = state.get("policy_assessment")
        pol_dict = pol.model_dump(mode="json") if isinstance(pol, BaseModel) else (pol or {})
        checks_raw = state.get("validation_checks") or []
        checks_list = [
            c.model_dump(mode="json") if isinstance(c, BaseModel) else c for c in checks_raw
        ]

        claim_id = state.get("claim_id")
        report_meta: dict[str, str] = {}
        if claim_id:
            report_payload = {
                "claim_id": claim_id,
                "employee_id": context.employee_id if context else "EMP001",
                "employee_name": context.employee_name if context else "Employee",
                "department": context.department if context else "Engineering",
                "expense_category": context.expense_category if context else "Hotel",
                "business_purpose": context.business_purpose if context else "",
                "currency": inv_dict.get("currency", "USD"),
                "invoice_total": str(inv_dict.get("total", "0.00")),
                "claimed_amount": str(
                    elig_dict.get("claimed_amount") or inv_dict.get("total", "0.00")
                ),
                "eligible_amount": str(
                    elig_dict.get("eligible_reimbursable_amount") or inv_dict.get("total", "0.00")
                ),
                "approved_amount": state.get("approved_amount"),
                "overall_confidence": float(inv_dict.get("overall_confidence", 0.0)),
                "risk_score": int(state["routing_result"].get("risk_score", 0)),
                "risk_tier": state["routing_result"].get("risk_tier", "LOW"),
                "required_approver": state["routing_result"].get(
                    "required_approver", "Direct Manager"
                ),
                "final_status": final_status,
                "invoice": inv_dict,
                "eligibility": elig_dict,
                "policy_assessment": pol_dict,
                "validation_checks": checks_list,
                "validation_issues": state.get("validation_issues", []),
                "duplicate_matches": state.get("duplicate_matches", []),
                "duplicate_report": state.get("duplicate_report", {}),
                "reviewer_id": state.get("reviewer_id"),
                "reviewer_name": state.get("reviewer_name"),
                "reviewer_decision": state.get("reviewer_decision"),
                "reviewer_comments": state.get("reviewer_comments"),
                "audit_summary": state.get("audit_summary", ""),
            }
            report_meta = generate_claim_report(
                report_payload, reports_dir=state.get("reports_dir")
            )

    return {
        "final_status": final_status,
        "report_path": report_meta.get("pdf_path"),
        "report_html_path": report_meta.get("html_path"),
        "notification_message": report_meta.get("notification"),
        "node_timings_ms": timings,
    }


# Backward-compatible node alias
finalize_claim_node = report_and_notify_node
