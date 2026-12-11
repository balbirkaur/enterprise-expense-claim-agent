from decimal import Decimal

import pytest
from pydantic import ValidationError

from expense_claim_agent.models.invoice import BillExtraction


def test_valid_invoice():
    invoice = BillExtraction(
        vendor_name="ABC Hotel",
        gstin="22AAAAA0000A1Z5",
        invoice_number="INV-101",
        invoice_date="2026-12-10",
        subtotal="5000.00",
        cgst="125.00",
        sgst="125.00",
        total="5250.00",
        overall_confidence=0.95,
    )

    assert invoice.vendor_name == "ABC Hotel"
    assert invoice.total == Decimal("5250.00")
    assert invoice.overall_confidence == 0.95


def test_negative_total_is_rejected():
    try:
        BillExtraction(
            total="-500",
            overall_confidence=0.95,
        )
    except ValueError:
        return

    raise AssertionError("Negative invoice total should be rejected")

def test_confidence_must_be_between_zero_and_one():
    with pytest.raises(ValidationError):
        BillExtraction(
            total="500",
            overall_confidence=1.5,
        )


def test_null_tax_amounts_are_normalized_to_zero():
    invoice = BillExtraction.model_validate_json(
        """
        {
            "cgst": "null",
            "sgst": null,
            "igst": " NULL ",
            "total": "500",
            "overall_confidence": 0.95
        }
        """
    )

    assert invoice.cgst == Decimal("0")
    assert invoice.sgst == Decimal("0")
    assert invoice.igst == Decimal("0")


def test_missing_optional_totals_accept_null_strings():
    invoice = BillExtraction.model_validate_json(
        """
        {
            "subtotal": "null",
            "taxes_fees_total": "null",
            "total": "500",
            "balance_due": "NULL",
            "overall_confidence": 0.95
        }
        """
    )

    assert invoice.subtotal is None
    assert invoice.taxes_fees_total is None
    assert invoice.balance_due is None


def test_json_schema_requires_numeric_monetary_fields():
    schema = BillExtraction.model_json_schema()
    tax_schema = schema["properties"]["cgst"]
    fees_schema = schema["properties"]["taxes_fees_total"]

    assert tax_schema["type"] == "number"
    assert {item["type"] for item in fees_schema["anyOf"]} == {
        "number",
        "null",
    }


def test_tax_amount_fields_reject_charge_descriptions():
    with pytest.raises(ValidationError):
        BillExtraction(
            cgst="City Lodging Tax (9.0%)",
            sgst="High-Speed Business Internet",
            igst="High-Speed Business Internet",
            total="1013.13",
            overall_confidence=0.95,
        )
