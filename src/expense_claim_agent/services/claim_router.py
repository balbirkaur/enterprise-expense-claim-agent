"""Risk-scored claim routing and approver matrix determination."""

from __future__ import annotations

from typing import Any

from expense_claim_agent.config import settings
from expense_claim_agent.models.claim import EligibilityBreakdown, ValidationFinding
from expense_claim_agent.models.policy import PolicyAssessment


def _compute_risk_score(
    validation_issues: list[str],
    duplicate_matches: list[str],
    overall_confidence: float,
    policy_assessment: PolicyAssessment | None,
    findings: list[ValidationFinding] | None = None,
) -> tuple[int, str]:
    """Calculate a deterministic 0–100 enterprise audit risk score and risk tier."""
    score = 0

    if duplicate_matches:
        has_exact = any(
            "exact" in m.lower() or "cryptographic" in m.lower() for m in duplicate_matches
        )
        score += 55 if has_exact else 35

    if findings:
        for f in findings:
            if f.severity == "CRITICAL":
                score += 30
            elif f.severity == "WARNING":
                score += 15
    else:
        score += min(45, len(validation_issues) * 18)

    if overall_confidence < settings.confidence_threshold:
        gap = settings.confidence_threshold - overall_confidence
        score += max(15, int(gap * 100))

    if policy_assessment is None:
        score += 25
    else:
        if not policy_assessment.compliant:
            score += 25
        if not policy_assessment.evidence_sufficient:
            score += 15
        for flag in policy_assessment.policy_flags:
            sev = flag.severity.upper()
            score += 12 if sev in {"HIGH", "CRITICAL"} else 6

    bounded = min(100, max(0, score))
    if bounded >= 70:
        tier = "CRITICAL"
    elif bounded >= 40:
        tier = "HIGH"
    elif bounded >= 15:
        tier = "MEDIUM"
    else:
        tier = "LOW"
    return bounded, tier


def route_claim(
    validation_issues: list[str],
    duplicate_matches: list[str],
    overall_confidence: float,
    policy_assessment: PolicyAssessment | None = None,
    findings: list[ValidationFinding] | None = None,
    eligibility: EligibilityBreakdown | None = None,
) -> dict[str, Any]:
    """Determine routing path (AUTO_APPROVAL vs HUMAN_REVIEW), risk score, and approver."""
    review_reasons: list[str] = []

    if validation_issues:
        review_reasons.extend(validation_issues)

    if duplicate_matches:
        review_reasons.extend(duplicate_matches)

    threshold = settings.confidence_threshold
    pct = int(threshold * 100)
    low_conf_msg = f"Invoice extraction confidence is below {pct}%."
    if overall_confidence < threshold and low_conf_msg not in review_reasons:
        review_reasons.append(low_conf_msg)

    if policy_assessment is None:
        review_reasons.append("Policy assessment has not been completed.")
    else:
        if not policy_assessment.evidence_sufficient:
            review_reasons.append(
                "Policy evidence is insufficient: " + policy_assessment.evidence_reason
            )
        if not policy_assessment.compliant:
            review_reasons.append("Policy assessment identified non-compliance.")

    if eligibility and eligibility.total_deductions > 0:
        deduction_note = (
            f"Deterministic policy deductions applied: "
            f"{eligibility.total_deductions} {eligibility.currency} deducted "
            f"(Eligible: {eligibility.eligible_reimbursable_amount} {eligibility.currency})."
        )
        if deduction_note not in review_reasons:
            review_reasons.append(deduction_note)

    risk_score, risk_tier = _compute_risk_score(
        validation_issues=validation_issues,
        duplicate_matches=duplicate_matches,
        overall_confidence=overall_confidence,
        policy_assessment=policy_assessment,
        findings=findings,
    )

    required_approver = (
        policy_assessment.required_approver
        if policy_assessment and policy_assessment.required_approver
        else "Direct Manager"
    )
    if risk_tier == "CRITICAL" and required_approver == "Direct Manager":
        required_approver = "Senior Finance Controller / VP"

    sla_hours = 4 if risk_tier == "CRITICAL" else (24 if risk_tier in {"HIGH", "MEDIUM"} else 48)

    if review_reasons:
        return {
            "status": "HUMAN_REVIEW",
            "reason": review_reasons,
            "risk_score": risk_score,
            "risk_tier": risk_tier,
            "required_approver": required_approver,
            "sla_hours": sla_hours,
        }

    return {
        "status": "AUTO_APPROVAL",
        "reason": [
            "Financial validation passed.",
            "No duplicate matches found.",
            "Extraction confidence is acceptable.",
            "Policy assessment is compliant.",
        ],
        "risk_score": risk_score,
        "risk_tier": risk_tier,
        "required_approver": "Automated Control Engine (Direct Manager Notified)",
        "sla_hours": 0,
    }
