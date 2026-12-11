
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

    # Check itemized subtotal
    if invoice.line_items and invoice.subtotal is not None:

        calculated_subtotal = sum(
            (item.amount for item in invoice.line_items),
            start=Decimal("0"),
        )

        if abs(calculated_subtotal - invoice.subtotal) > TOLERANCE:
            issues.append(
                f"Line items total {calculated_subtotal} does not match "
                f"subtotal {invoice.subtotal} {invoice.currency}."
            )

    # Reconcile subtotal and taxes/fees
    if invoice.subtotal is not None:

        if invoice.taxes_fees_total is not None:
            tax_fees = invoice.taxes_fees_total
        else:
            tax_fees = (
                invoice.cgst
                + invoice.sgst
                + invoice.igst
            )

        calculated_total = invoice.subtotal + tax_fees

        difference = invoice.total - calculated_total

        if abs(difference) > TOLERANCE:
            issues.append(
                f"Invoice total is {abs(difference)} "
                f"{invoice.currency} different from subtotal plus "
                f"reported taxes and fees. The difference is unexplained."
            )

    else:
        issues.append(
            "Subtotal is missing; invoice total cannot be reconciled."
        )

    # Check payment reconciliation
    if invoice.payments_made is not None:

        calculated_balance = (
            invoice.total - invoice.payments_made
        )

        if calculated_balance < -TOLERANCE:
            issues.append(
                "Payments made exceed the invoice total."
            )

        elif invoice.balance_due is not None:
            if abs(calculated_balance - invoice.balance_due) > TOLERANCE:
                issues.append(
                    f"Payment reconciliation mismatch: expected balance "
                    f"{calculated_balance} {invoice.currency}, but invoice "
                    f"shows {invoice.balance_due} {invoice.currency}."
                )

    # Check balance due range
    if invoice.balance_due is not None:

        if invoice.balance_due > invoice.total:
            issues.append(
                "Balance due exceeds invoice total."
            )

    # GST checks
    if invoice.igst > 0 and (
        invoice.cgst > 0 or invoice.sgst > 0
    ):
        issues.append(
            "Both state GST and IGST are present. Verify tax treatment."
        )

    if (invoice.cgst > 0) != (invoice.sgst > 0):
        issues.append(
            "CGST and SGST should both be reported together."
        )

    if invoice.cgst > 0 and invoice.sgst > 0:
        if abs(invoice.cgst - invoice.sgst) > TOLERANCE:
            issues.append(
                "CGST and SGST amounts differ; verify GST calculation."
            )

    if invoice.taxes_fees_total is not None:

        gst_total = (
            invoice.cgst
            + invoice.sgst
            + invoice.igst
        )

        if gst_total - invoice.taxes_fees_total > TOLERANCE:
            issues.append(
                "GST components exceed the reported taxes and fees total."
            )

    if invoice.overall_confidence < 0.85:
        issues.append(
            "Invoice extraction confidence is below 85%."
        )

    return issues
