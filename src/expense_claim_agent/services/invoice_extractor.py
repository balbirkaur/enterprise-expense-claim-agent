"""Vision LLM invoice and receipt extraction with validation retry."""

from __future__ import annotations

import time
from pathlib import Path

from google.genai import types
from pydantic import ValidationError

from expense_claim_agent.config import settings
from expense_claim_agent.models.invoice import BillExtraction
from expense_claim_agent.observability import get_logger
from expense_claim_agent.services import gemini_client

logger = get_logger("services.invoice_extractor")

SUPPORTED_MIME_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

EXTRACTION_PROMPT = """
Extract structured accounting and audit data from the uploaded receipt, folio, or tax invoice.

Extract carefully:
- vendor_name: Legal merchant / hotel / airline / vendor name
- vendor_address: Physical street/city/state address if shown
- gstin: 15-character Indian GSTIN if present (otherwise null)
- tax_id: US EIN (XX-XXXXXXX), VAT number, or non-GSTIN tax identifier if present (otherwise null)
- invoice_number: Folio, receipt, e-ticket, or invoice identifier
- invoice_date: Transaction or checkout date in YYYY-MM-DD format
- line_items: Every itemized charge with:
    - description
    - category: classify each item into one of:
      room_rate, tax, internet, meal, minibar, alcohol, laundry, entertainment_spa,
      airfare, baggage, lounge, car_rental, insurance_cdw, fuel, ride_hail, fine,
      conference, vip_gala, saas, hardware, telecom, gift, gift_card, other
    - quantity (numeric or null)
    - unit_price (numeric or null)
    - amount (numeric >= 0)
- subtotal: Pre-tax / pre-tip subtotal (numeric or null)
- cgst, sgst, igst: Indian GST components (0 if not applicable)
- sales_tax: Total occupancy tax, city lodging tax, state/county sales tax, or VAT (0 if none)
- surcharges: Municipal mandates (SF Health Mandate), airport/facility/booking fees (0 if none)
- tip_amount: Gratuity / tip amount (0 if none)
- discount_amount: Any discount deducted before total (0 if none)
- total: Final gross billed total
- balance_due: Remaining balance due shown on folio (e.g., 0.00 for zero-balance checkout, or null)
- currency: 3-letter ISO currency code (e.g., USD, INR, EUR, GBP)
- payment_status: Payment status phrase printed (e.g., "PAID IN FULL", "ZERO BALANCE", "UNPAID")
- payment_card_last4: Last 4 digits of payment card if shown (e.g., "4820" or "5678")
- corporate_rate_code: Any corporate rate or discount ID shown (e.g., "CORP-TECH-04", "TC-84920")
- purchase_order_number: Any PO reference shown (e.g., "PO-2026-TC-1042")
- guest_or_passenger_name: Employee, guest, or passenger name shown on document
- field_confidence: Confidence scores between 0.0 and 1.0 for key extracted fields
- overall_confidence: Overall extraction confidence score between 0.0 and 1.0

Strict rules:
1. Do not invent or guess missing values; use null for unavailable optional fields.
2. Use numeric 0 (never the string "null") for missing tax, surcharge, tip, or discount amounts.
3. Exclude tax/tip summary lines from line_items if already captured in sales_tax/GST/tip/surcharges
   so subtotal + taxes + surcharges + tip - discount equals total.
4. Return valid JSON matching the schema only.
"""


def extract_invoice(invoice_path: str) -> BillExtraction:
    """Extract and validate structured invoice data with automatic retry on failure."""
    path = Path(invoice_path)

    if not path.is_file():
        raise FileNotFoundError(f"Invoice not found: {invoice_path}")

    file_size_mb = path.stat().st_size / (1024 * 1024)
    if file_size_mb > settings.max_upload_size_mb:
        raise ValueError(
            f"File size ({file_size_mb:.2f} MB) exceeds maximum limit "
            f"of {settings.max_upload_size_mb} MB."
        )

    mime_type = SUPPORTED_MIME_TYPES.get(path.suffix.lower())
    if mime_type is None:
        raise ValueError("Supported formats: PDF, PNG, JPG, JPEG, WEBP")

    raw_bytes = path.read_bytes()
    if not raw_bytes:
        raise ValueError("Uploaded invoice file is empty.")

    max_attempts = max(1, 1 + settings.max_extraction_retries)
    last_error: Exception | None = None
    validation_feedback = ""

    for attempt in range(1, max_attempts + 1):
        try:
            prompt = EXTRACTION_PROMPT
            if validation_feedback:
                prompt = (
                    f"{EXTRACTION_PROMPT}\n\n"
                    f"PREVIOUS ATTEMPT FAILED VALIDATION — FIX THESE ERRORS:\n{validation_feedback}"
                )

            response = gemini_client.client.models.generate_content(
                model=settings.gemini_model,
                contents=[
                    prompt,
                    types.Part.from_bytes(
                        data=raw_bytes,
                        mime_type=mime_type,
                    ),
                ],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=BillExtraction,
                    temperature=0.0,
                ),
            )

            if not response.text:
                raise ValueError("Gemini returned an empty invoice response.")

            extracted = BillExtraction.model_validate_json(response.text)
            extracted.ocr_attempts = attempt
            logger.info(
                f"Extracted invoice '{extracted.invoice_number}' from '{extracted.vendor_name}' "
                f"(confidence={extracted.overall_confidence:.2f}, attempt={attempt})"
            )
            return extracted

        except ValidationError as val_err:
            last_error = val_err
            validation_feedback = str(val_err)
            logger.warning(f"Extraction schema validation failed on attempt {attempt}: {val_err}")
        except Exception as err:
            last_error = err
            logger.warning(f"Extraction call failed on attempt {attempt}/{max_attempts}: {err}")
            if attempt < max_attempts:
                time.sleep(0.5 * attempt)

    assert last_error is not None
    raise last_error
