
from datetime import date
from decimal import Decimal

from expense_claim_agent.models.invoice import BillExtraction


def validate_invoice(invoice: BillExtraction) -> list[str]:
    issues = []

    if not invoice.vendor_name:
        issues.append("Vendor name is missing.")

    if not invoice.invoice_number:
        issues.append("Invoice number is missing.")

    if invoice.invoice_date and invoice.invoice_date > date.today():
        issues.append("Invoice date is in the future.")

    if invoice.subtotal is not None:
        calculated_total = (
            invoice.subtotal
            + invoice.cgst
            + invoice.sgst
            + invoice.igst
        )

        if abs(calculated_total - invoice.total) > Decimal("0.01"):
            issues.append(
                f"Invoice total mismatch: calculated {calculated_total}, "
                f"but invoice shows {invoice.total}."
            )

    if invoice.cgst > 0 and invoice.igst > 0:
        issues.append("Both CGST and IGST are present. Verify tax treatment.")

    if invoice.overall_confidence < 0.85:
        issues.append("Invoice extraction confidence is below 85%.")

    return issues
