
from difflib import SequenceMatcher

from expense_claim_agent.models.invoice import BillExtraction


def normalize(value: str | None) -> str:
    return (value or "").strip().lower()


def detect_duplicate(
    candidate: BillExtraction,
    existing_invoices: list[BillExtraction],
) -> list[str]:

    matches = []

    for existing in existing_invoices:
        same_gstin = (
            normalize(candidate.gstin)
            and normalize(candidate.gstin) == normalize(existing.gstin)
        )

        same_invoice_number = (
            normalize(candidate.invoice_number)
            and normalize(candidate.invoice_number)
            == normalize(existing.invoice_number)
        )

        if same_gstin and same_invoice_number:
            matches.append("Exact duplicate: GSTIN and invoice number match.")
            continue

        vendor_similarity = SequenceMatcher(
            None,
            normalize(candidate.vendor_name),
            normalize(existing.vendor_name),
        ).ratio()

        same_amount = candidate.total == existing.total
        same_date = candidate.invoice_date == existing.invoice_date

        if vendor_similarity >= 0.85 and same_amount and same_date:
            matches.append(
                "Possible duplicate: vendor, amount and invoice date match."
            )

    return matches
