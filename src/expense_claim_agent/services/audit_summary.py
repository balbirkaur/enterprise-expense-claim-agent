
import json

from expense_claim_agent.config import settings
from expense_claim_agent.models.invoice import BillExtraction
from expense_claim_agent.models.policy import PolicyAssessment
from expense_claim_agent.services.gemini_client import client


def generate_audit_summary(
    invoice: BillExtraction,
    validation_issues: list[str],
    duplicate_matches: list[str],
    policy_assessment: PolicyAssessment,
    routing_result: dict,
) -> str:

    audit_data = {
        "invoice": invoice.model_dump(mode="json"),
        "validation_issues": validation_issues,
        "duplicate_matches": duplicate_matches,
        "policy_assessment": policy_assessment.model_dump(mode="json"),
        "routing_result": routing_result,
    }

    prompt = f"""
    Prepare a concise expense claim audit summary.

    Use only the supplied information.

    Include:
    1. Invoice details.
    2. Financial validation findings.
    3. Duplicate detection findings.
    4. Policy assessment and evidence sufficiency.
    5. Relevant policy clause citations.
    6. Final routing status.

    Do not invent policy rules or citations.
    Do not make an approval or rejection decision.
    Clearly identify anything requiring human verification.

    DATA:
    {json.dumps(audit_data, indent=2)}
    """

    response = client.models.generate_content(
        model=settings.gemini_model,
        contents=prompt,
    )

    if not response.text:
        raise ValueError("Gemini returned an empty audit summary.")

    return response.text
