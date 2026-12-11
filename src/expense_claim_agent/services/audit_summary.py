"""SOX-grade AI Audit Memorandum generator with deterministic fallback."""

from __future__ import annotations

import json
from typing import Any

from expense_claim_agent.config import settings
from expense_claim_agent.models.claim import ClaimSubmissionContext, EligibilityBreakdown
from expense_claim_agent.models.invoice import BillExtraction
from expense_claim_agent.models.policy import PolicyAssessment
from expense_claim_agent.observability import get_logger
from expense_claim_agent.services import gemini_client

logger = get_logger("services.audit_summary")


def _deterministic_fallback_summary(
    invoice: BillExtraction,
    validation_issues: list[str],
    duplicate_matches: list[str],
    policy_assessment: PolicyAssessment,
    routing_result: dict[str, Any],
    eligibility: EligibilityBreakdown | None = None,
) -> str:
    """Build a structured markdown audit summary if the LLM service is unreachable."""
    lines = [
        "### Enterprise Expense Audit Memorandum",
        f"- **Vendor**: {invoice.vendor_name or 'Unspecified'} | "
        f"**Invoice #**: {invoice.invoice_number or 'N/A'} | "
        f"**Date**: {invoice.invoice_date or 'N/A'}",
        f"- **Gross Total**: {invoice.total} {invoice.currency} "
        f"(Confidence: {invoice.overall_confidence:.0%})",
    ]
    if eligibility:
        lines.append(
            f"- **Eligible Reimbursable Amount**: "
            f"{eligibility.eligible_reimbursable_amount} {eligibility.currency} "
            f"(Deductions: {eligibility.total_deductions} {eligibility.currency})"
        )
    lines.append(
        f"- **Routing Decision**: `{routing_result.get('status')}` | "
        f"**Risk Tier**: `{routing_result.get('risk_tier', 'N/A')}` "
        f"({routing_result.get('risk_score', 0)}/100) | "
        f"**Required Approver**: {routing_result.get('required_approver', 'Finance Reviewer')}"
    )
    if validation_issues:
        lines.append("\n#### Financial & Governance Findings")
        lines.extend(f"- {issue}" for issue in validation_issues)
    if duplicate_matches:
        lines.append("\n#### Duplicate Detection Alerts")
        lines.extend(f"- {dup}" for dup in duplicate_matches)
    lines.append(
        f"\n#### Policy Compliance (`{settings.policy_document_id}`)\n"
        f"- **Compliant**: `{policy_assessment.compliant}` | "
        f"**Evidence Sufficient**: `{policy_assessment.evidence_sufficient}`\n"
        f"- **Basis**: {policy_assessment.evidence_reason}"
    )
    if policy_assessment.citations:
        lines.append("- **Citations**: " + "; ".join(policy_assessment.citations))
    return "\n".join(lines)


def generate_audit_summary(
    invoice: BillExtraction,
    validation_issues: list[str],
    duplicate_matches: list[str],
    policy_assessment: PolicyAssessment,
    routing_result: dict[str, Any],
    context: ClaimSubmissionContext | None = None,
    eligibility: EligibilityBreakdown | None = None,
) -> str:
    """Generate an executive markdown audit summary grounded in verified claim data."""
    audit_data: dict[str, Any] = {
        "policy_baseline": settings.policy_document_id,
        "claim_context": context.model_dump(mode="json") if context else None,
        "invoice": invoice.model_dump(mode="json"),
        "validation_issues": validation_issues,
        "duplicate_matches": duplicate_matches,
        "eligibility_breakdown": eligibility.model_dump(mode="json") if eligibility else None,
        "policy_assessment": policy_assessment.model_dump(mode="json"),
        "routing_result": routing_result,
    }

    prompt = f"""
Prepare a concise, executive-ready SOX Expense Claim Audit Memorandum in clean Markdown.

Use ONLY the supplied JSON data.

Structure with concise sections:
1. **Transaction & Identity Summary** (Employee, Category, Vendor, Invoice #, Date, Gross Amount).
2. **Financial, Tax & Arithmetic Verification** (Subtotal/Tax math, GSTIN/EIN, confidence).
3. **Duplicate & Fraud Screening** (Exact/fuzzy/document hash findings).
4. **Policy Compliance & Citations (`{settings.policy_document_id}`)** (Compliance, clauses).
5. **Eligible Reimbursement Calculation** (Gross amount, deductions, net reimbursable).
6. **Routing & Reviewer Action Items** (Routing status, risk score, approver, human review items).

Strict rules:
- Never invent policy rules, amounts, or clause citations.
- Do not override the routing status; clearly highlight anything requiring human reviewer action.

DATA:
{json.dumps(audit_data, indent=2)}
"""

    try:
        response = gemini_client.client.models.generate_content(
            model=settings.gemini_model,
            contents=prompt,
        )
        if not response.text:
            raise ValueError("Gemini returned an empty audit summary.")
        return response.text
    except Exception as exc:
        logger.warning(f"Falling back to deterministic audit memo due to LLM error: {exc}")
        return _deterministic_fallback_summary(
            invoice=invoice,
            validation_issues=validation_issues,
            duplicate_matches=duplicate_matches,
            policy_assessment=policy_assessment,
            routing_result=routing_result,
            eligibility=eligibility,
        )
