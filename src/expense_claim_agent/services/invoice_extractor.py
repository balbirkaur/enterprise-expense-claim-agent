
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
    Extract the following information from the uploaded hotel invoice:

    - Vendor name
    - GSTIN or tax identification number
    - Invoice number
    - Invoice date
    - Hotel check-in date
    - Hotel check-out date
    - Line items, including descriptions, quantity, unit price and amount
    - Subtotal
    - CGST
    - SGST
    - IGST
    - Taxes and fees total, when shown
    - Total
    - Balance due, when shown
    - Currency

    Do not guess missing information.
    Use null for unavailable optional fields.
    CGST, SGST and IGST fields contain numeric amounts only, never labels,
    percentages or descriptions. Use numeric zero when no separate amount is
    printed. Put charge descriptions in line_items, with their amounts, when
    they contribute to the stated subtotal.
    Extract check-in and check-out dates only when explicitly printed.
    Repeated room-charge entries do not establish the number of nights.
    Extract the stated taxes and fees total; do not calculate it by adding
    CGST, SGST or IGST because those amounts may already be included.
    Return all monetary amounts in the invoice's currency without conversion.
    Include field confidence scores between 0 and 1.
    Include an overall confidence score between 0 and 1.
    Return structured invoice data only.
    """

    if settings.max_extraction_retries < 0:
        raise ValueError("max_extraction_retries cannot be negative.")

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
            raise ValueError("Gemini returned an empty invoice response.")

        try:
            return BillExtraction.model_validate_json(response.text)
        except ValidationError as error:
            if attempt == settings.max_extraction_retries:
                raise

            error_details = "; ".join(
                f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
                for item in error.errors(include_input=False)
            )
            contents = [
                prompt,
                (
                    "Your previous extraction failed schema validation: "
                    f"{error_details}. Re-read the invoice and correct the "
                    "values. Monetary fields must contain numbers only; "
                    "descriptions belong in line_items."
                ),
                invoice_part,
            ]

    raise RuntimeError("Invoice extraction ended without a result.")
