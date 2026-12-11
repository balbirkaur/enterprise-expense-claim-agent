"""Standalone per-claim PDF and HTML audit decision report generator (Step 6: Report & Notify)."""

from __future__ import annotations

import html
import textwrap
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from expense_claim_agent.config import settings

BASE_DIR = Path(__file__).resolve().parents[3]
DEFAULT_REPORTS_DIR = BASE_DIR / "reports"


def _escape_pdf_str(text: str) -> str:
    safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _write_paginated_pdf(output_path: Path, title: str, subtitle: str, lines: list[str]) -> None:
    """Write a standards-compliant multi-page PDF 1.4 audit report with Courier typography."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    wrapped_lines: list[str] = []
    for raw_line in lines:
        is_heading = raw_line.startswith("[H]")
        body = raw_line[3:].strip() if is_heading else raw_line
        if not body:
            wrapped_lines.append("")
            continue
        chunks = textwrap.wrap(body, width=82) or [""]
        for idx, ch in enumerate(chunks):
            wrapped_lines.append(f"[H]{ch}" if (is_heading and idx == 0) else ch)

    per_page = 42
    page_chunks = [
        wrapped_lines[i : i + per_page] for i in range(0, max(1, len(wrapped_lines)), per_page)
    ]

    # Object numbering:
    # 1: Catalog, 2: Pages, 3: Font Regular, 4: Font Bold
    # Then for each page p (0..N-1): Page obj = 5 + 2*p, Content stream obj = 6 + 2*p
    num_pages = len(page_chunks)
    kids_refs = " ".join(f"{5 + 2 * p} 0 R" for p in range(num_pages))

    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        f"2 0 obj\n<< /Type /Pages /Kids [{kids_refs}] /Count {num_pages} >>\nendobj\n".encode(
            "ascii"
        ),
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold >>\nendobj\n",
    ]

    for p_idx, p_lines in enumerate(page_chunks):
        page_obj_id = 5 + 2 * p_idx
        content_obj_id = 6 + 2 * p_idx
        page_header = title if p_idx == 0 else f"{title} (Page {p_idx + 1}/{num_pages})"

        ops: list[str] = [
            "BT",
            "/F2 13 Tf",
            "44 756 Td",
            f"({_escape_pdf_str(page_header)}) Tj",
            "/F1 9 Tf",
            "0 -15 Td",
            f"({_escape_pdf_str(subtitle)}) Tj",
            "0 -12 Td",
            "(" + ("=" * 82) + ") Tj",
        ]

        for ln in p_lines:
            if ln.startswith("[H]"):
                ops.extend(["/F2 9.5 Tf", "0 -14 Td", f"({_escape_pdf_str(ln[3:])}) Tj"])
            else:
                ops.extend(["/F1 9 Tf", "0 -13.5 Td", f"({_escape_pdf_str(ln)}) Tj"])

        ops.append("ET")
        stream_data = "\n".join(ops).encode("latin-1", errors="replace")

        page_obj = (
            f"{page_obj_id} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {content_obj_id} 0 R >>\nendobj\n"
        ).encode("ascii")
        content_obj = (
            f"{content_obj_id} 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"\nendstream\nendobj\n"
        )
        objects.extend([page_obj, content_obj])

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


def generate_claim_report(
    claim_data: dict[str, Any],
    reports_dir: str | Path | None = None,
) -> dict[str, str]:
    """Generate standalone PDF and HTML audit decision reports under reports/<claim_id>.pdf."""
    out_dir = Path(reports_dir) if reports_dir else DEFAULT_REPORTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    claim_id = str(claim_data.get("claim_id") or "CLM-REPORT")
    cur = str(claim_data.get("currency") or "USD")
    final_status = str(claim_data.get("final_status") or "PENDING_REVIEW")
    inv = claim_data.get("invoice") or {}
    elig = claim_data.get("eligibility") or {}
    pol = claim_data.get("policy_assessment") or {}
    checks = claim_data.get("validation_checks") or []
    dup_rep = claim_data.get("duplicate_report") or {}
    generated_ts = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    approved_val = claim_data.get("approved_amount")
    approved_str = f"{approved_val} {cur}" if approved_val is not None else "Pending Adjudication"

    lines: list[str] = [
        f"[H]CLAIM DECISION CERTIFICATE: {claim_id}          STATUS: {final_status}",
        f"Employee: {claim_data.get('employee_name', 'N/A')} "
        f"({claim_data.get('employee_id', 'N/A')}) "
        f"| Dept: {claim_data.get('department', 'N/A')}",
        f"Category: {claim_data.get('expense_category', 'Hotel')} "
        f"| Risk: {claim_data.get('risk_tier', 'LOW')} ({claim_data.get('risk_score', 0)}/100)",
        f"Purpose:  {claim_data.get('business_purpose', 'N/A')}",
        "-" * 82,
        "[H]1. EXTRACTED RECEIPT & FINANCIAL RECONCILIATION",
        f"Vendor: {inv.get('vendor_name') or claim_data.get('vendor_name') or 'N/A'} "
        f"| Invoice #: {inv.get('invoice_number') or claim_data.get('invoice_number') or 'N/A'}",
        f"Date:   {inv.get('invoice_date') or claim_data.get('invoice_date') or 'N/A'} "
        f"| Tax ID/GSTIN: {inv.get('gstin') or inv.get('tax_id') or 'N/A'}",
        f"Gross Billed:    {claim_data.get('invoice_total', '0.00')} {cur} "
        f"| Claimed: {claim_data.get('claimed_amount', '0.00')} {cur}",
        f"Deductions:     -{elig.get('total_deductions', '0.00')} {cur} "
        f"| Net Eligible: {claim_data.get('eligible_amount', '0.00')} {cur}",
        f"[H]Approved Payout: {approved_str} (OCR Confidence: "
        f"{float(claim_data.get('overall_confidence', 0.0)):.0%})",
        "-" * 82,
        "[H]2. DETERMINISTIC VALIDATION CHECKLIST",
    ]

    if checks:
        for chk in checks:
            st_tag = str(chk.get("status", "pass")).upper()
            lines.append(f"[{st_tag:<4}] {chk.get('rule', 'rule'):<28} {chk.get('detail', '')}")
    else:
        issues = claim_data.get("validation_issues") or []
        if issues:
            for iss in issues:
                lines.append(f"[FLAG] {iss}")
        else:
            lines.append("[PASS] All deterministic arithmetic and tax checks passed.")

    lines.extend(["-" * 82, "[H]3. DUPLICATE SCREENING & POLICY RAG CITATIONS"])
    dups = claim_data.get("duplicate_matches") or []
    if dups:
        for d in dups:
            lines.append(f"[DUP ] {d}")
    else:
        near_cnt = len(dup_rep.get("near_matches") or [])
        lines.append(f"[PASS] No duplicate submission found ({near_cnt} near-match(es) logged).")

    lines.append(
        f"Policy Baseline: {settings.policy_document_id} | Compliant: {pol.get('compliant', True)} "
        f"| Approver: {claim_data.get('required_approver', 'Direct Manager')}"
    )
    for cite in pol.get("citations") or []:
        lines.append(f"  * Citation: {cite}")

    if claim_data.get("reviewer_decision"):
        lines.extend(
            [
                "-" * 82,
                "[H]4. HUMAN-IN-THE-LOOP REVIEWER SIGN-OFF",
                f"Reviewer: {claim_data.get('reviewer_name')} ({claim_data.get('reviewer_id')}) "
                f"| Decision: {claim_data.get('reviewer_decision')}",
                f"Comments: {claim_data.get('reviewer_comments') or 'N/A'}",
            ]
        )

    memo_text = str(claim_data.get("audit_summary") or "").strip()
    if memo_text:
        lines.extend(["-" * 82, "[H]5. AI AUDIT MEMORANDUM"])
        for m_line in memo_text.splitlines()[:18]:
            cleaned_md = m_line.replace("#", "").replace("**", "").strip()
            if cleaned_md:
                lines.append(cleaned_md)

    pdf_path = out_dir / f"{claim_id}.pdf"
    html_path = out_dir / f"{claim_id}.html"

    _write_paginated_pdf(
        output_path=pdf_path,
        title="TECHCORP ENTERPRISE EXPENSE AUDIT REPORT",
        subtitle=f"Policy Baseline: {settings.policy_document_id} | Generated: {generated_ts}",
        lines=lines,
    )

    escaped_lines = "\n".join(html.escape(ln.replace("[H]", "")) for ln in lines)
    e_cid = html.escape(claim_id)
    e_st = html.escape(final_status)
    e_app = html.escape(approved_str)
    html_doc = (
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f"<title>Audit Report {e_cid}</title><style>"
        "body{font-family:Inter,system-ui,sans-serif;max-width:860px;margin:28px auto;"
        "padding:0 20px;color:#0f172a;background:#f8fafc}"
        ".box{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:24px}"
        ".hdr{background:#1240e0;color:#fff;padding:16px 20px;border-radius:10px;"
        "margin-bottom:18px}"
        "pre{font:12.5px/1.55 'JetBrains Mono',monospace;white-space:pre-wrap;"
        "background:#f8fafc;padding:14px;border-radius:8px;border:1px solid #e2e8f0}"
        f'</style></head><body><div class="box"><div class="hdr">'
        f'<h2 style="margin:0">Expense Claim Audit Certificate — {e_cid}</h2>'
        f'<div style="font-size:13px;opacity:.88;margin-top:4px">'
        f"Status: {e_st} · Approved: {e_app} · Generated {generated_ts}</div></div>"
        f"<pre>{escaped_lines}</pre></div></body></html>"
    )
    html_path.write_text(html_doc, encoding="utf-8")

    notification = (
        f"Employee {claim_data.get('employee_id', 'EMP')} notified: Claim {claim_id} "
        f"status is {final_status} (Approved: {approved_str})."
    )
    return {
        "pdf_path": str(pdf_path),
        "html_path": str(html_path),
        "notification": notification,
    }
