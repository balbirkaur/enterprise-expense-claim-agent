
import json
from pathlib import Path

from google.genai import types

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
    - Line items
    - Subtotal
    - CGST
    - SGST
    - IGST
    - Total
    - Currency

    Do not guess missing information.
    Use null for unavailable optional fields.
    Use zero for missing tax amounts.
    Include field confidence scores between 0 and 1.
    Include an overall confidence score between 0 and 1.
    Return structured invoice data only.
    """

    response = client.models.generate_content(
        model=settings.gemini_model,
        contents=[
            prompt,
            types.Part.from_bytes(
                data=path.read_bytes(),
                mime_type=mime_type,
            ),
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=BillExtraction,
        ),
    )

    # Check Gemini response
    if not response.text:
        raise ValueError(
            "Gemini returned an empty invoice response."
        )

    # Parse JSON
    invoice_data = json.loads(response.text)

    # Normalize missing tax values
    tax_fields = ["cgst", "sgst", "igst"]

    for field in tax_fields:
        value = invoice_data.get(field)

        if value is None or str(value).strip().lower() in (
            "null",
            "",
        ):
            invoice_data[field] = "0"

    # Validate extracted data
    invoice = BillExtraction.model_validate(invoice_data)

    return invoice
