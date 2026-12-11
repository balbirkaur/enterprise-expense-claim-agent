
from datetime import date
from decimal import Decimal

from expense_claim_agent.models.invoice import BillExtraction

TOLERANCE = Decimal("0.01")


def validate_invoice(invoice: BillExtraction) -> list[str]:
    issues = []

    if not invoice.vendor_name:
        issues.append("Vendor name is missing.")

    if not invoice.invoice_number:
        issues.append("Invoice number is missing.")

    if invoice.invoice_date and invoice.invoice_date > date.today():
        issues.append("Invoice date is in the future.")

    if invoice.total <= 0:
        issues.append("Invoice total must be positive.")

    if (
        len(invoice.currency) != 3
        or not invoice.currency.isascii()
        or not invoice.currency.isalpha()
        or not invoice.currency.isupper()
    ):
        issues.append(
            "Currency must be a three-letter uppercase currency code."
        )

    if invoice.line_items and invoice.subtotal is not None:
        line_items_total = sum(
            (item.amount for item in invoice.line_items),
            start=Decimal("0"),
        )
        if abs(line_items_total - invoice.subtotal) > TOLERANCE:
            issues.append(
                f"Line items total {line_items_total} does not match "
                f"subtotal {invoice.subtotal} {invoice.currency}."
            )

    if invoice.subtotal is not None:
        tax_fees_total = invoice.taxes_fees_total
        if tax_fees_total is None:
            tax_fees_total = invoice.cgst + invoice.sgst + invoice.igst

        calculated_total = invoice.subtotal + tax_fees_total
        difference = invoice.total - calculated_total
        if abs(difference) > TOLERANCE:
            relation = "above" if difference > 0 else "below"
            issues.append(
                f"Invoice total is {abs(difference)} {invoice.currency} "
                f"{relation} subtotal plus reported taxes and fees "
                f"({calculated_total} {invoice.currency}); the difference "
                "is unexplained."
            )

    if invoice.balance_due is not None and not (
        Decimal("0") <= invoice.balance_due <= invoice.total
    ):
        issues.append(
            f"Balance due must be between 0 and invoice total "
            f"({invoice.total} {invoice.currency}); found "
            f"{invoice.balance_due} {invoice.currency}."
        )

    if invoice.igst > 0 and (invoice.cgst > 0 or invoice.sgst > 0):
        issues.append(
            "Both state GST (CGST/SGST) and IGST are present. "
            "Verify tax treatment."
        )

    if (invoice.cgst > 0) != (invoice.sgst > 0):
        issues.append("CGST and SGST should both be reported together.")

    if invoice.cgst > 0 and invoice.sgst > 0:
        if abs(invoice.cgst - invoice.sgst) > TOLERANCE:
            issues.append(
                "CGST and SGST amounts differ; verify the GST calculation."
            )

    if invoice.taxes_fees_total is not None:
        gst_total = invoice.cgst + invoice.sgst + invoice.igst
        if gst_total - invoice.taxes_fees_total > TOLERANCE:
            issues.append(
                f"GST components total {gst_total} {invoice.currency}, "
                f"exceeding taxes and fees total "
                f"{invoice.taxes_fees_total} {invoice.currency}."
            )

    if invoice.overall_confidence < 0.85:
        issues.append("Invoice extraction confidence is below 85%.")

    return issues
