
from pathlib import Path

from google.genai import types
from pydantic import ValidationError

from expense_claim_agent.config import settings
from expense_claim_agent.models.invoice import BillExtraction
from expense_claim_agent.services.gemini_client import client


def extract_invoice(invoice_path: str) -> BillExtraction:

    path = Path(invoice_path)

    if not path.is_file():
        raise FileNotFoundError(
            f"Invoice not found: {invoice_path}"
        )

    mime_types = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
    }

    mime_type = mime_types.get(path.suffix.lower())

    if mime_type is None:
        raise ValueError(
            "Supported formats: PDF, PNG, JPG, JPEG"
        )

    prompt = """
    You are an invoice and hotel folio extraction specialist.

    Read the entire uploaded document and extract only information
    explicitly printed on the document.

    INVOICE DETAILS:
    - Vendor name
    - GSTIN or other tax identification number
    - Invoice number
    - Invoice date
    - Currency
    - Guest name
    - Check-in date
    - Check-out date
    - Number of nights, if printed
    - Hotel rate code

    ITEMIZED CHARGES:
    Extract every line separately:
    - Description
    - Quantity
    - Unit price
    - Amount

    FINANCIAL SUMMARY:
    - Subtotal
    - Taxes and fees total
    - CGST
    - SGST
    - IGST
    - Total charges
    - Payments made
    - Balance due

    IMPORTANT EXTRACTION RULES:

    1. Do not guess or invent information.
    2. Use null for unavailable optional fields.
    3. Extract check-in and check-out dates from guest stay details.
    4. Extract the printed number of nights when available.
    5. Never infer the number of nights by counting room-charge rows.
    6. Extract the taxes and fees total from the financial summary.
    7. Do not calculate taxes and fees by adding tax line items.
    8. Extract payments separately from total charges.
    9. Extract the final balance due exactly as printed.
    10. A payment card reference alone does not prove payment;
        extract only the printed payment amount or status.
    11. Preserve the original currency without conversion.
    12. Do not invent GSTIN for international invoices.
    13. Do not combine repeated line items.
    14. Do not omit repeated room charges.
    15. Monetary fields must contain numeric values only.
    16. Include field confidence scores between 0 and 1.
    17. Include overall confidence between 0 and 1.

    Return structured invoice data only.
    """

    if settings.max_extraction_retries < 0:
        raise ValueError(
            "max_extraction_retries cannot be negative."
        )

    invoice_part = types.Part.from_bytes(
        data=path.read_bytes(),
        mime_type=mime_type,
    )

    contents = [prompt, invoice_part]

    generation_config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=BillExtraction,
    )

    for attempt in range(settings.max_extraction_retries + 1):

        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=contents,
            config=generation_config,
        )

        if not response.text:
            raise ValueError(
                "Gemini returned an empty invoice response."
            )

        try:
            invoice = BillExtraction.model_validate_json(
                response.text
            )

            return invoice.model_copy(
                update={"ocr_attempts": attempt + 1}
            )

        except ValidationError as error:

            if attempt == settings.max_extraction_retries:
                raise

            error_details = "; ".join(
                f"{'.'.join(str(part) for part in item['loc'])}: "
                f"{item['msg']}"
                for item in error.errors(include_input=False)
            )

            contents = [
                prompt,
                (
                    "Your previous extraction failed schema validation: "
                    f"{error_details}. Correct the values and return "
                    "valid structured JSON."
                ),
                invoice_part,
            ]

    raise RuntimeError(
        "Invoice extraction ended without a result."
    )
