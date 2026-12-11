
from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    WithJsonSchema,
    field_validator,
)


def _is_missing(value: object) -> bool:
    """Check whether an extracted value represents missing data."""
    return value is None or (
        isinstance(value, str)
        and value.strip().casefold() in {"", "null", "none"}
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
    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    quantity: DecimalNumber | None = None
    unit_price: DecimalNumber | None = None
    amount: NonNegativeDecimal

    @field_validator("quantity", "unit_price", mode="before")
    @classmethod
    def normalize_missing_optional_amounts(
        cls, value: object
    ) -> object:
        if _is_missing(value):
            return None
        return value


class BillExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Invoice and vendor information
    guest_name: str | None = None
    vendor_name: str | None = None
    gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None

    # Hotel stay information
    check_in_date: date | None = None
    check_out_date: date | None = None
    nights: int | None = Field(default=None, ge=1)
    rate_code: str | None = None

    # Invoice line items
    line_items: list[InvoiceLineItem] = Field(default_factory=list)

    # Financial summary
    subtotal: NonNegativeDecimal | None = None
    taxes_fees_total: NonNegativeDecimal | None = None

    cgst: NonNegativeDecimal = Decimal("0")
    sgst: NonNegativeDecimal = Decimal("0")
    igst: NonNegativeDecimal = Decimal("0")

    total: NonNegativeDecimal

    payments_made: NonNegativeDecimal | None = None
    balance_due: NonNegativeDecimal | None = None

    # Currency
    currency: str = "INR"

    # Extraction metadata
    field_confidence: dict[str, float] = Field(default_factory=dict)
    overall_confidence: float = Field(ge=0, le=1)
    ocr_attempts: int = Field(default=1, ge=1)

    # Normalize optional financial fields
    @field_validator(
        "subtotal",
        "taxes_fees_total",
        "payments_made",
        "balance_due",
        mode="before",
    )
    @classmethod
    def normalize_missing_optional_totals(
        cls, value: object
    ) -> object:
        if _is_missing(value):
            return None
        return value

    # Normalize missing GST components to zero
    @field_validator(
        "cgst",
        "sgst",
        "igst",
        mode="before",
    )
    @classmethod
    def normalize_missing_tax_amounts(
        cls, value: object
    ) -> object:
        if _is_missing(value):
            return Decimal("0")
        return value

    # Normalize currency code
    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency_code(
        cls, value: object
    ) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value
