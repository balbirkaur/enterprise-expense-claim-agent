"""Pydantic models for structured invoice and receipt extraction."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _normalize_zero_decimal(value: object) -> object:
    if value is None:
        return Decimal("0")
    if isinstance(value, str) and value.strip().casefold() in {"", "null", "none", "n/a"}:
        return Decimal("0")
    return value


class InvoiceLineItem(BaseModel):
    """A single line item extracted from an invoice or receipt."""

    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    category: str | None = Field(
        default=None,
        description=(
            "Normalized item category such as room_rate, tax, internet, meal, "
            "minibar, alcohol, laundry, entertainment_spa, airfare, baggage, "
            "lounge, car_rental, insurance_cdw, fuel, ride_hail, fine, "
            "conference, vip_gala, saas, hardware, telecom, gift, gift_card, other"
        ),
    )
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal = Field(ge=0)


class BillExtraction(BaseModel):
    """Structured information extracted from an invoice or folio by Gemini."""

    model_config = ConfigDict(extra="forbid")

    vendor_name: str | None = None
    vendor_address: str | None = None
    gstin: str | None = None
    tax_id: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None

    line_items: list[InvoiceLineItem] = Field(default_factory=list)

    subtotal: Decimal | None = Field(default=None, ge=0)
    cgst: Decimal = Field(default=Decimal("0"), ge=0)
    sgst: Decimal = Field(default=Decimal("0"), ge=0)
    igst: Decimal = Field(default=Decimal("0"), ge=0)
    sales_tax: Decimal = Field(default=Decimal("0"), ge=0)
    surcharges: Decimal = Field(default=Decimal("0"), ge=0)
    tip_amount: Decimal = Field(default=Decimal("0"), ge=0)
    discount_amount: Decimal = Field(default=Decimal("0"), ge=0)
    total: Decimal = Field(ge=0)
    balance_due: Decimal | None = Field(default=None, ge=0)

    currency: str = "INR"
    payment_status: str | None = None
    payment_card_last4: str | None = None
    corporate_rate_code: str | None = None
    purchase_order_number: str | None = None
    guest_or_passenger_name: str | None = None

    field_confidence: dict[str, float] = Field(default_factory=dict)
    overall_confidence: float = Field(ge=0, le=1)

    ocr_attempts: int = Field(default=1, ge=1)

    @field_validator(
        "cgst",
        "sgst",
        "igst",
        "sales_tax",
        "surcharges",
        "tip_amount",
        "discount_amount",
        mode="before",
    )
    @classmethod
    def normalize_missing_tax_amounts(cls, value: object) -> object:
        return _normalize_zero_decimal(value)

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> str:
        if not value or not isinstance(value, str):
            return "INR"
        cleaned = value.strip().upper()
        symbol_map = {"$": "USD", "US$": "USD", "₹": "INR", "RS": "INR", "€": "EUR", "£": "GBP"}
        return symbol_map.get(cleaned, cleaned[:3] if len(cleaned) >= 3 else "INR")
