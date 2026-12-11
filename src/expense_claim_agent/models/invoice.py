
from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, field_validator


def _is_missing(value: object) -> bool:
    return value is None or (
        isinstance(value, str) and value.strip().casefold() in {"", "null"}
    )


DecimalNumber = Annotated[
    Decimal,
    WithJsonSchema({"type": "number"}),
]
NonNegativeDecimal = Annotated[
    Decimal,
    Field(ge=0),
    WithJsonSchema({"type": "number", "minimum": 0}),
]


class InvoiceLineItem(BaseModel):
    """A single item extracted from an invoice."""

    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    quantity: DecimalNumber | None = None
    unit_price: DecimalNumber | None = None
    amount: NonNegativeDecimal

    @field_validator("quantity", "unit_price", mode="before")
    @classmethod
    def normalize_missing_optional_amounts(cls, value: object) -> object:
        return None if _is_missing(value) else value


class BillExtraction(BaseModel):
    """Structured information extracted from an invoice by Gemini."""

    model_config = ConfigDict(extra="forbid")

    vendor_name: str | None = None
    gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    check_in_date: date | None = None
    check_out_date: date | None = None

    line_items: list[InvoiceLineItem] = Field(default_factory=list)

    subtotal: NonNegativeDecimal | None = None
    taxes_fees_total: NonNegativeDecimal | None = None
    cgst: NonNegativeDecimal = Decimal("0")
    sgst: NonNegativeDecimal = Decimal("0")
    igst: NonNegativeDecimal = Decimal("0")
    total: NonNegativeDecimal
    balance_due: NonNegativeDecimal | None = None

    currency: str = "INR"

    field_confidence: dict[str, float] = Field(default_factory=dict)
    overall_confidence: float = Field(ge=0, le=1)

    ocr_attempts: int = Field(default=1, ge=1)

    @field_validator("subtotal", "taxes_fees_total", "balance_due", mode="before")
    @classmethod
    def normalize_missing_optional_totals(cls, value: object) -> object:
        return None if _is_missing(value) else value

    @field_validator("cgst", "sgst", "igst", mode="before")
    @classmethod
    def normalize_missing_tax_amounts(cls, value: object) -> object:
        if _is_missing(value):
            return Decimal("0")
        return value

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency_code(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value
