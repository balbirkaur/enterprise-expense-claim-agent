
import json

from expense_claim_agent.config import settings
from expense_claim_agent.models.invoice import BillExtraction
from expense_claim_agent.services.gemini_client import client


def generate_audit_summary(
    invoice: BillExtraction,
    validation_issues: list[str],
    duplicate_matches: list[str],
    routing_result: dict,
) -> str:

    audit_data = {
        "invoice": invoice.model_dump(mode="json"),
        "validation_issues": validation_issues,
        "duplicate_matches": duplicate_matches,
        "routing_result": routing_result,
    }

    prompt = f"""
    Prepare a concise expense invoice audit summary.

    Use only the information supplied below.
    Explain the invoice details, validation findings,
    duplicate warnings and routing status.

    Do not invent policy rules or missing information.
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
