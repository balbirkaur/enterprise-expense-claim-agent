
from expense_claim_agent.models.policy import PolicyAssessment


def route_claim(
    validation_issues: list[str],
    duplicate_matches: list[str],
    overall_confidence: float,
    policy_assessment: PolicyAssessment | None = None,
) -> dict:

    review_reasons = []

    if validation_issues:
        review_reasons.extend(validation_issues)

    if duplicate_matches:
        review_reasons.extend(duplicate_matches)

    if overall_confidence < 0.85:
        review_reasons.append(
            "Invoice extraction confidence is below 85%."
        )

    if policy_assessment is None:
        review_reasons.append(
            "Policy assessment has not been completed."
        )
    else:
        if not policy_assessment.policy_evidence_sufficient:
            review_reasons.append(
                "Retrieved policy evidence is insufficient: "
                + policy_assessment.policy_evidence_reason
            )

        if not policy_assessment.claim_evidence_sufficient:
            if policy_assessment.claim_evidence_issues:
                review_reasons.extend(
                    policy_assessment.claim_evidence_issues
                )
            else:
                review_reasons.append(
                    "Invoice evidence is insufficient for policy review."
                )

        review_reasons.extend(policy_assessment.citation_issues)

        if not policy_assessment.compliant:
            review_reasons.append(
                "Policy assessment identified non-compliance."
            )

    if review_reasons:
        return {
            "status": "HUMAN_REVIEW",
            "reason": review_reasons,
        }

    return {
        "status": "AUTO_APPROVAL",
        "reason": [
            "Financial validation passed.",
            "No duplicate matches found.",
            "Extraction confidence is acceptable.",
            "Policy assessment is compliant.",
        ],
    }
