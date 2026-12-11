"""Tests for 3-layer cryptographic, perceptual image, tax ID, and fuzzy duplicate detection."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from PIL import Image, ImageDraw

from expense_claim_agent.models.invoice import BillExtraction
from expense_claim_agent.services.duplicate_detector import (
    compute_file_sha256,
    compute_perceptual_hash,
    detect_duplicate,
    detect_duplicates_against_ledger,
)


def test_exact_and_fuzzy_bill_extraction_duplicates():
    base = BillExtraction(
        vendor_name="Austin Grand Marriott Hotel",
        gstin="29ABCDE1234F1Z5",
        invoice_number="INV-2026-100",
        invoice_date=date(2026, 12, 1),
        total=Decimal("598.00"),
        overall_confidence=0.95,
    )

    exact_cand = BillExtraction(
        vendor_name="Marriott",
        gstin="29abcde1234f1z5",
        invoice_number="inv-2026-100",
        invoice_date=date(2026, 12, 5),
        total=Decimal("999.00"),
        overall_confidence=0.95,
    )
    assert any("Exact duplicate" in m for m in detect_duplicate(exact_cand, [base]))

    fuzzy_cand = BillExtraction(
        vendor_name="Austin Grand Marriott Hotels",
        invoice_number="DIFFERENT-NUM",
        invoice_date=date(2026, 12, 1),
        total=Decimal("598.00"),
        overall_confidence=0.95,
    )
    assert any("Possible duplicate" in m for m in detect_duplicate(fuzzy_cand, [base]))


def test_3_layer_ledger_sha256_and_perceptual_image_duplicates(tmp_path: Path):
    img_a = tmp_path / "receipt_original.png"
    img_b = tmp_path / "receipt_recompressed.jpg"

    canvas = Image.new("RGB", (240, 160), color=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([20, 20, 220, 70], fill=(20, 20, 20))
    draw.rectangle([20, 95, 160, 135], fill=(60, 60, 60))
    canvas.save(img_a, format="PNG")
    canvas.save(img_b, format="JPEG", quality=85)

    sha_a = compute_file_sha256(img_a)
    phash_a = compute_perceptual_hash(img_a)
    sha_b = compute_file_sha256(img_b)
    phash_b = compute_perceptual_hash(img_b)

    assert sha_a != sha_b
    assert phash_a is not None and phash_b is not None

    historical = [
        {
            "claim_id": "CLM-20261201-AAA111",
            "employee_id": "EMP-01",
            "vendor_name": "Marriott",
            "tax_id_or_gstin": "74-2891044",
            "invoice_number": "FOL-100",
            "invoice_date": "2026-12-01",
            "invoice_total": "500.00",
            "file_sha256": sha_a,
            "perceptual_hash": phash_a,
        }
    ]

    candidate = BillExtraction(
        vendor_name="Unrelated OCR Vendor",
        invoice_number="NEW-999",
        invoice_date=date(2026, 12, 10),
        total=Decimal("123.00"),
        overall_confidence=0.90,
    )

    # Identical SHA-256 caught immediately
    sha_matches = detect_duplicates_against_ledger(
        candidate=candidate,
        historical_records=historical,
        file_sha256=sha_a,
        perceptual_hash=None,
    )
    assert any("Cryptographic file duplicate" in m for m in sha_matches)

    # Re-compressed JPEG with different SHA-256 caught by perceptual image hash
    visual_matches = detect_duplicates_against_ledger(
        candidate=candidate,
        historical_records=historical,
        file_sha256=sha_b,
        perceptual_hash=phash_b,
    )
    assert any("Visual receipt duplicate" in m for m in visual_matches)
