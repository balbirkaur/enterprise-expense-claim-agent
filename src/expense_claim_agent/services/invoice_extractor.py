
from pathlib import Path

from google.genai import types

from expense_claim_agent.config import settings
from expense_claim_agent.models.invoice import BillExtraction
from expense_claim_agent.services.gemini_client import client


def extract_invoice(invoice_path: str) -> BillExtraction:
    path = Path(invoice_path)

    if not path.is_file():
        raise FileNotFoundError(f"Invoice not found: {invoice_path}")

    mime_types = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
    }

    mime_type = mime_types.get(path.suffix.lower())
    if mime_type is None:
        raise ValueError("Supported formats: PDF, PNG, JPG, JPEG")

    prompt = """
    Extract vendor name, GSTIN, invoice number, invoice date,
    line items, subtotal, CGST, SGST, IGST and total.

    Do not guess missing information. Use null for unavailable
    optional fields. Include field confidence scores between 0 and 1.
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

    if not response.text:
        raise ValueError("Gemini returned an empty response.")

    return BillExtraction.model_validate_json(response.text)
