
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class InvoiceLineItem(BaseModel):
    """A single item extracted from an invoice."""

    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal = Field(ge=0)


class BillExtraction(BaseModel):
    """Structured information extracted from an invoice by Gemini."""

    model_config = ConfigDict(extra="forbid")

    vendor_name: str | None = None
    gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None

    line_items: list[InvoiceLineItem] = Field(default_factory=list)

    subtotal: Decimal | None = Field(default=None, ge=0)
    cgst: Decimal = Field(default=Decimal("0"), ge=0)
    sgst: Decimal = Field(default=Decimal("0"), ge=0)
    igst: Decimal = Field(default=Decimal("0"), ge=0)
    total: Decimal = Field(ge=0)

    currency: str = "INR"

    field_confidence: dict[str, float] = Field(default_factory=dict)
    overall_confidence: float = Field(ge=0, le=1)

    ocr_attempts: int = Field(default=1, ge=1)

    @field_validator("cgst", "sgst", "igst", mode="before")
    @classmethod
    def normalize_missing_tax_amounts(cls, value):
        if value is None or (
            isinstance(value, str) and value.strip().casefold() == "null"
        ):
            return Decimal("0")
        return value
    
