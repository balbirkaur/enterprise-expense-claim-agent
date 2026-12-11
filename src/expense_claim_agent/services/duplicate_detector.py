"""Multi-layered duplicate and near-match screening (SHA-256, perceptual, tax ID, ±2%/±3d fuzzy)."""

from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from PIL import Image

from expense_claim_agent.config import settings
from expense_claim_agent.models.claim import DuplicateCheckReport, NearDuplicateMatch
from expense_claim_agent.models.invoice import BillExtraction


def normalize(value: str | None) -> str:
    """Normalize text for case-insensitive matching."""
    return " ".join((value or "").strip().lower().split())


def compute_file_sha256(file_path: str | Path) -> str:
    """Compute cryptographic SHA-256 digest of an uploaded document."""
    hasher = hashlib.sha256()
    with Path(file_path).open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            hasher.update(block)
    return hasher.hexdigest()


def compute_perceptual_hash(file_path: str | Path) -> str | None:
    """Compute 64-bit average perceptual hash (aHash) for image receipts."""
    path = Path(file_path)
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        return None
    try:
        with Image.open(path) as img:
            gray = img.convert("L").resize((8, 8), Image.Resampling.LANCZOS)
            pixels = (
                list(gray.get_flattened_data())
                if hasattr(gray, "get_flattened_data")
                else list(gray.getdata())
            )
            avg = sum(pixels) / len(pixels)
            bits = "".join("1" if px >= avg else "0" for px in pixels)
            return f"{int(bits, 2):016x}"
    except Exception:
        return None


def hamming_distance_hex(hash_a: str, hash_b: str) -> int:
    """Bitwise Hamming distance between two 64-bit hex perceptual hashes."""
    try:
        return (int(hash_a, 16) ^ int(hash_b, 16)).bit_count()
    except ValueError:
        return 64


def _within_amount_tolerance(cand_total: Decimal, ref_total: Decimal, pct: str = "0.02") -> bool:
    """Return True if candidate amount is within ±2% (or ±0.01) of reference amount."""
    tolerance = max(Decimal("0.01"), abs(ref_total) * Decimal(pct))
    return abs(cand_total - ref_total) <= tolerance


def _within_date_tolerance(
    cand_date: date | None, ref_date: date | None, max_days: int = 3
) -> bool:
    """Return True if candidate and reference invoice dates are within ±max_days calendar days."""
    if cand_date is None or ref_date is None:
        return False
    return abs((cand_date - ref_date).days) <= max_days


def _parse_iso_date(raw: Any) -> date | None:
    if isinstance(raw, date):
        return raw
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def detect_duplicate(
    candidate: BillExtraction,
    existing_invoices: list[BillExtraction],
) -> list[str]:
    """Detect exact and fuzzy (±2% amount, ±3 days date) duplicates against BillExtraction list."""
    matches: list[str] = []
    cand_tax = normalize(candidate.gstin) or normalize(candidate.tax_id)
    cand_inv = normalize(candidate.invoice_number)
    cand_vendor = normalize(candidate.vendor_name)

    for existing in existing_invoices:
        exist_tax = normalize(existing.gstin) or normalize(existing.tax_id)
        exist_inv = normalize(existing.invoice_number)
        exist_vendor = normalize(existing.vendor_name)

        same_gstin = bool(
            normalize(candidate.gstin) and normalize(candidate.gstin) == normalize(existing.gstin)
        )
        same_tax = bool(cand_tax and cand_tax == exist_tax)
        same_invoice_number = bool(cand_inv and cand_inv == exist_inv)

        if same_gstin and same_invoice_number:
            matches.append("Exact duplicate: GSTIN and invoice number match.")
            continue

        if same_tax and same_invoice_number:
            matches.append("Exact duplicate: Tax ID and invoice number match.")
            continue

        if cand_vendor and cand_vendor == exist_vendor and same_invoice_number:
            matches.append("Exact duplicate: vendor name and invoice number match.")
            continue

        vendor_similarity = SequenceMatcher(None, cand_vendor, exist_vendor).ratio()
        close_amount = _within_amount_tolerance(candidate.total, existing.total)
        close_date = _within_date_tolerance(candidate.invoice_date, existing.invoice_date)

        if vendor_similarity >= settings.fuzzy_duplicate_threshold and close_amount and close_date:
            matches.append(
                "Possible duplicate: vendor, amount (±2%) and invoice date (±3 days) match."
            )

    return matches


def analyze_duplicates_against_ledger(
    candidate: BillExtraction,
    historical_records: list[dict[str, Any]],
    file_sha256: str | None = None,
    perceptual_hash: str | None = None,
    exclude_claim_id: str | None = None,
) -> DuplicateCheckReport:
    """Run 3-layer duplicate check + sub-threshold near_matches scoring against SQLite ledger."""
    dup_flags: list[str] = []
    near_matches: list[NearDuplicateMatch] = []

    cand_tax = normalize(candidate.gstin) or normalize(candidate.tax_id)
    cand_inv = normalize(candidate.invoice_number)
    cand_vendor = normalize(candidate.vendor_name)

    for rec in historical_records:
        rec_id = str(rec.get("claim_id", "UNKNOWN"))
        if exclude_claim_id and rec_id == exclude_claim_id:
            continue

        rec_emp = str(rec.get("employee_id", "unknown"))

        # Layer 1A: Exact SHA-256 document hash
        if file_sha256 and rec.get("file_sha256") and file_sha256 == rec["file_sha256"]:
            dup_flags.append(
                f"Cryptographic file duplicate: identical document already submitted "
                f"in claim {rec_id} (Employee {rec_emp})."
            )
            near_matches.append(
                NearDuplicateMatch(
                    claim_id=rec_id,
                    employee_id=rec_emp,
                    score=1.0,
                    why="identical SHA-256 document hash",
                )
            )
            continue

        # Layer 1B: Perceptual image hash (re-saved / compressed image receipt)
        rec_phash = rec.get("perceptual_hash")
        if perceptual_hash and rec_phash:
            dist = hamming_distance_hex(perceptual_hash, str(rec_phash))
            if dist <= 4:
                dup_flags.append(
                    f"Visual receipt duplicate: perceptually identical receipt image matches "
                    f"claim {rec_id} (Employee {rec_emp})."
                )
                near_matches.append(
                    NearDuplicateMatch(
                        claim_id=rec_id,
                        employee_id=rec_emp,
                        score=round(1.0 - (dist / 64.0), 2),
                        why=f"perceptual image hash match (Hamming distance {dist})",
                    )
                )
                continue

        # Layer 2: Exact Tax ID/GSTIN + Invoice Number or Vendor + Invoice Number
        rec_tax = normalize(rec.get("tax_id_or_gstin"))
        rec_inv = normalize(rec.get("invoice_number"))
        rec_vendor = normalize(rec.get("vendor_name"))

        if cand_tax and cand_inv and cand_tax == rec_tax and cand_inv == rec_inv:
            dup_flags.append(
                f"Exact duplicate: Tax ID/GSTIN and invoice number '{candidate.invoice_number}' "
                f"already claimed in {rec_id} (Employee {rec_emp})."
            )
            near_matches.append(
                NearDuplicateMatch(
                    claim_id=rec_id,
                    employee_id=rec_emp,
                    score=0.99,
                    why="exact Tax ID/GSTIN and invoice number match",
                )
            )
            continue

        if cand_vendor and cand_inv and cand_vendor == rec_vendor and cand_inv == rec_inv:
            dup_flags.append(
                f"Exact duplicate: vendor '{candidate.vendor_name}' and invoice number "
                f"'{candidate.invoice_number}' match claim {rec_id} (Employee {rec_emp})."
            )
            near_matches.append(
                NearDuplicateMatch(
                    claim_id=rec_id,
                    employee_id=rec_emp,
                    score=0.98,
                    why="exact vendor name and invoice number match",
                )
            )
            continue

        # Layer 3: Fuzzy Vendor + Amount (±2%) + Date (±3 days) AND sub-threshold near_matches
        vendor_sim = SequenceMatcher(None, cand_vendor, rec_vendor).ratio()
        try:
            rec_total = Decimal(str(rec.get("invoice_total", "0")))
        except Exception:
            rec_total = Decimal("0")

        rec_date = _parse_iso_date(rec.get("invoice_date"))
        close_amount = _within_amount_tolerance(candidate.total, rec_total)
        close_date = _within_date_tolerance(candidate.invoice_date, rec_date)

        if vendor_sim >= settings.fuzzy_duplicate_threshold and close_amount and close_date:
            day_diff = (
                abs((candidate.invoice_date - rec_date).days)
                if (candidate.invoice_date and rec_date)
                else 0
            )
            composite = round(
                min(0.96, 0.5 * vendor_sim + 0.3 + (0.16 if day_diff == 0 else 0.1)), 2
            )
            dup_flags.append(
                f"Possible duplicate: vendor, amount ({rec_total} within ±2%), and date "
                f"({rec_date} within ±3 days) match claim {rec_id} (Employee {rec_emp})."
            )
            near_matches.append(
                NearDuplicateMatch(
                    claim_id=rec_id,
                    employee_id=rec_emp,
                    score=composite,
                    why=f"vendor {vendor_sim:.0%}, amount ±2%, date diff {day_diff}d",
                )
            )
            continue

        # Sub-threshold near-match logging (e.g., same vendor on another trip date)
        reasons_why: list[str] = []
        partial_score = 0.0
        if vendor_sim >= 0.80 or (cand_tax and cand_tax == rec_tax):
            partial_score += 0.42
            reasons_why.append("same vendor")
        if close_amount and rec_total > 0:
            partial_score += 0.25
            reasons_why.append("amount within ±2%")
        if close_date:
            partial_score += 0.20
            reasons_why.append("date within ±3 days")
        elif reasons_why:
            reasons_why.append("other date")

        if 0.35 <= partial_score < 0.85:
            near_matches.append(
                NearDuplicateMatch(
                    claim_id=rec_id,
                    employee_id=rec_emp,
                    score=round(partial_score, 2),
                    why=", ".join(reasons_why),
                )
            )

    near_matches.sort(key=lambda nm: nm.score, reverse=True)
    return DuplicateCheckReport(
        is_duplicate=bool(dup_flags),
        near_matches=near_matches[:10],
        dup_flags=dup_flags,
    )


def detect_duplicates_against_ledger(
    candidate: BillExtraction,
    historical_records: list[dict[str, Any]],
    file_sha256: str | None = None,
    perceptual_hash: str | None = None,
    exclude_claim_id: str | None = None,
) -> list[str]:
    """Run 3-layer duplicate check against ledger returning duplicate flag strings."""
    report = analyze_duplicates_against_ledger(
        candidate=candidate,
        historical_records=historical_records,
        file_sha256=file_sha256,
        perceptual_hash=perceptual_hash,
        exclude_claim_id=exclude_claim_id,
    )
    return report.dup_flags
