
"""Pure-Python vector PDF generator for realistic synthetic sample invoices and folios."""

from __future__ import annotations

import os
import shutil
from datetime import date, timedelta
from pathlib import Path

from expense_claim_agent.database.repository import BASE_DIR

# Cloud Run uses INVOICE_DIR; local development retains the original default.
INVOICES_DIR = Path(
    os.getenv("INVOICE_DIR", str(BASE_DIR / "data" / "invoices"))
)


def _escape_pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_simple_pdf(output_path: Path, title: str, subtitle: str, lines: list[str]) -> None:
    """Write a standards-compliant single-page PDF 1.4 document with Helvetica typography."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    ops: list[str] = [
        "BT",
        "/F2 16 Tf",
        "50 755 Td",
        f"({_escape_pdf_text(title)}) Tj",
        "/F1 10 Tf",
        "0 -18 Td",
        f"({_escape_pdf_text(subtitle)}) Tj",
        "0 -14 Td",
        "(" + ("=" * 78) + ") Tj",
    ]

    for line in lines:
        font = "/F2 10 Tf" if line.startswith("[H]") else "/F1 10 Tf"
        clean_line = line[3:].strip() if line.startswith("[H]") else line
        ops.extend([font, "0 -15 Td", f"({_escape_pdf_text(clean_line)}) Tj"])

    ops.append("ET")
    stream_bytes = "\n".join(ops).encode("latin-1", errors="replace")

    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold >>\nendobj\n",
        (
            f"6 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        ),
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    pdf.extend(
        (f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n").encode(
            "ascii"
        )
    )
    output_path.write_bytes(bytes(pdf))


def generate_all_sample_invoices(reference_date: date | None = None) -> list[Path]:
    """Generate 4 canonical test invoices aligned with Policy POL-FIN-2026-04."""
    ref = reference_date or date.today()
    tx_date = (ref - timedelta(days=5)).isoformat()
    checkin_date = (ref - timedelta(days=7)).isoformat()

    created: list[Path] = []

    # 1. Compliant Tier-2 Conference Hotel Folio
    p1 = INVOICES_DIR / "sample_hotel_compliant.pdf"
    write_simple_pdf(
        p1,
        title="AUSTIN GRAND MARRIOTT DOWNTOWN - FINAL GUEST FOLIO",
        subtitle="304 E Cesar Chavez St, Austin, TX 78701 | Federal Tax ID (EIN): 74-2891044",
        lines=[
            f"[H]Invoice / Folio Number: FOL-2026-88412        Checkout Date: {tx_date}",
            f"Guest Name: Priya Sharma                      Check-In Date: {checkin_date}",
            "Billed Entity: TechCorp Inc., 100 Innovation Way, San Jose, CA 95110",
            "Corporate Rate Code: CORP-TECH-04 (Official Global Enterprise AI Summit Block)",
            "Room Type: Standard Single-Occupancy King (2 Consecutive Nights)",
            "-" * 78,
            "[H]QTY   DESCRIPTION                                    UNIT PRICE      AMOUNT",
            "2     Conference Block Room Rate (CORP-TECH-04)         260.00 USD   520.00 USD",
            "-" * 78,
            "Subtotal (Pre-Tax):                                                  520.00 USD",
            "Texas State Occupancy Tax (6.0%) + Austin Lodging Tax (9.0%):         78.00 USD",
            "[H]Total Billed Amount:                                                 598.00 USD",
            "Payment Method: TechCorp Corporate American Express ****5678",
            "[H]Payment Status: PAID IN FULL                        Balance Due:       0.00 USD",
        ],
    )
    created.append(p1)

    # Keep legacy sample filename available for run_workflow.py
    legacy_path = INVOICES_DIR / "sample_hotel_invoice.pdf"
    shutil.copy2(p1, legacy_path)
    created.append(legacy_path)

    # 2. Flagged Hotel Folio (Over Tier-2 Cap + Mini-Bar + Spa + Laundry < 5 nights)
    p2 = INVOICES_DIR / "sample_hotel_flagged_minibar.pdf"
    write_simple_pdf(
        p2,
        title="CHICAGO MAGNIFICENT MILE HILTON - GUEST CHECKOUT FOLIO",
        subtitle="720 S Michigan Ave, Chicago, IL 60605 | Federal Tax ID (EIN): 36-4192831",
        lines=[
            f"[H]Invoice / Folio Number: FOL-2026-99104        Checkout Date: {tx_date}",
            f"Guest Name: Marcus Vance                      Check-In Date: {checkin_date}",
            "Billed Entity: TechCorp Inc., 100 Innovation Way, San Jose, CA 95110",
            "Corporate Rate Code: NONE (Standard Rack Rate - 2 Nights)",
            "-" * 78,
            "[H]QTY   DESCRIPTION                                    UNIT PRICE      AMOUNT",
            "2     Executive King Room Rate                          295.00 USD   590.00 USD",
            "1     In-Room Mini-Bar Spirits & Snacks                  48.00 USD    48.00 USD",
            "1     Serenity Spa Deep Tissue Massage                  120.00 USD   120.00 USD",
            "1     Same-Day Guest Laundry Service                     35.00 USD    35.00 USD",
            "-" * 78,
            "Subtotal (Pre-Tax):                                                  793.00 USD",
            "State & City Hotel Occupancy Taxes:                                   95.16 USD",
            "[H]Total Billed Amount:                                                 888.16 USD",
            "Payment Method: TechCorp Corporate American Express ****5678",
            "[H]Payment Status: PAID IN FULL                        Balance Due:       0.00 USD",
        ],
    )
    created.append(p2)

    # 3. Client Entertainment Dinner with Excessive 28% Tip
    p3 = INVOICES_DIR / "sample_meals_client_dinner.pdf"
    write_simple_pdf(
        p3,
        title="THE CAPITAL GRILLE SAN FRANCISCO - ITEMIZED TAX RECEIPT",
        subtitle="101 California St, San Francisco, CA 94111 | Federal Tax ID (EIN): 94-3310928",
        lines=[
            f"[H]Receipt / Check Number: CHK-40921             Transaction Date: {tx_date}",
            "Host: Elena Rostova (TechCorp Inc.)           Guests: 3 Attendees",
            "Purpose: Q4 Enterprise Architecture Review Dinner with Acme Corp",
            "-" * 78,
            "[H]QTY   DESCRIPTION                                    UNIT PRICE      AMOUNT",
            "3     Chef Tasting Dinner Entree & Sides                 80.00 USD   240.00 USD",
            "2     Sommelier Cabernet Wine Glass                      18.00 USD    36.00 USD",
            "-" * 78,
            "Food & Beverage Subtotal:                                            276.00 USD",
            "California & SF Sales Tax (8.625%):                                   23.80 USD",
            "SF Municipal Health Care Security Mandate (4.0%):                     11.04 USD",
            "Gratuity / Tip Added (28.0% of Subtotal):                             77.28 USD",
            "[H]Total Charged:                                                       388.12 USD",
            "Payment Method: TechCorp Corporate Visa ****4820",
            "[H]Payment Status: PAID IN FULL                        Balance Due:       0.00 USD",
        ],
    )
    created.append(p3)

    # 4. Conference > $1,000 Missing Purchase Order + VIP Gala Exclusion
    p4 = INVOICES_DIR / "sample_conference_no_po.pdf"
    write_simple_pdf(
        p4,
        title="CLOUD NATIVE COMPUTING FOUNDATION - TAX INVOICE & REGISTRATION",
        subtitle="548 Market St, San Francisco, CA 94104 | Federal Tax ID (EIN): 47-5019283",
        lines=[
            f"[H]Invoice Number: INV-CNCF-2026-7712            Invoice Date: {tx_date}",
            "Registrant: Rohan Mehta (TechCorp Inc.)",
            "Purchase Order Number: NONE PROVIDED",
            "Event: KubeCon + CloudNativeCon North America 2026",
            "-" * 78,
            "[H]QTY   DESCRIPTION                                    UNIT PRICE      AMOUNT",
            "1     Full-Access Corporate Delegate Pass (10% Corp)  1350.00 USD  1350.00 USD",
            "1     VIP Executive Awards Gala Dinner Ticket          250.00 USD   250.00 USD",
            "-" * 78,
            "Subtotal:                                                           1600.00 USD",
            "Sales Tax:                                                             0.00 USD",
            "[H]Total Paid:                                                         1600.00 USD",
            "Payment Method: TechCorp Corporate Visa ****4820",
            "[H]Payment Status: PAID IN FULL                        Balance Due:       0.00 USD",
        ],
    )
    created.append(p4)

    return created


if __name__ == "__main__":
    paths = generate_all_sample_invoices()
    for p in paths:
        print(f"Generated: {p}")
