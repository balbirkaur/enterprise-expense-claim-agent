from types import SimpleNamespace

import pytest
from pydantic import ValidationError

import expense_claim_agent.services.invoice_extractor as invoice_extractor

VALID_INVOICE_JSON = """
{
    "vendor_name": "Example Hotel",
    "invoice_number": "INV-100",
    "subtotal": 100,
    "taxes_fees_total": 10,
    "cgst": 5,
    "sgst": 5,
    "igst": 0,
    "total": 110,
    "currency": "USD",
    "overall_confidence": 0.95
}
"""

INVALID_INVOICE_JSON = """
{
    "cgst": "sgst",
    "total": 110,
    "overall_confidence": 0.95
}
"""


def test_extraction_retries_schema_failure(monkeypatch, tmp_path):
    invoice_file = tmp_path / "invoice.pdf"
    invoice_file.write_bytes(b"invoice bytes")
    calls = []

    class FakeModels:
        def generate_content(self, **kwargs):
            calls.append(kwargs)
            text = INVALID_INVOICE_JSON if len(calls) == 1 else VALID_INVOICE_JSON
            return SimpleNamespace(text=text)

    monkeypatch.setattr(
        invoice_extractor,
        "client",
        SimpleNamespace(models=FakeModels()),
    )
    monkeypatch.setattr(
        invoice_extractor,
        "settings",
        SimpleNamespace(gemini_model="test-model", max_extraction_retries=1),
    )

    invoice = invoice_extractor.extract_invoice(str(invoice_file))

    assert invoice.total == 110
    assert len(calls) == 2
    assert "failed schema validation" in calls[1]["contents"][1]


def test_extraction_raises_after_retries_are_exhausted(
    monkeypatch,
    tmp_path,
):
    invoice_file = tmp_path / "invoice.pdf"
    invoice_file.write_bytes(b"invoice bytes")
    calls = []

    class FakeModels:
        def generate_content(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(text=INVALID_INVOICE_JSON)

    monkeypatch.setattr(
        invoice_extractor,
        "client",
        SimpleNamespace(models=FakeModels()),
    )
    monkeypatch.setattr(
        invoice_extractor,
        "settings",
        SimpleNamespace(gemini_model="test-model", max_extraction_retries=1),
    )

    with pytest.raises(ValidationError, match="cgst"):
        invoice_extractor.extract_invoice(str(invoice_file))

    assert len(calls) == 2
