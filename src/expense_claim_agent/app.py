"""Enterprise Expense Intelligence Portal — Clean FinTech Streamlit Interface."""

from __future__ import annotations

import json
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from expense_claim_agent.config import settings
from expense_claim_agent.database.repository import BASE_DIR
from expense_claim_agent.models.claim import (
    ClaimSubmissionContext,
    ReviewerDecisionRequest,
)
from expense_claim_agent.sample_invoices import generate_all_sample_invoices
from expense_claim_agent.sample_scenarios import EMPLOYEE_PERSONAS, SAMPLE_SCENARIOS
from expense_claim_agent.services.claim_service import ClaimService, get_claim_service
from expense_claim_agent.services.gstin_registry import gstin_lookup
from expense_claim_agent.services.policy_ingestion import ingest_policies
from expense_claim_agent.services.policy_retriever import (
    get_policy_chunk_count,
    retrieve_policy_clauses,
)
from expense_claim_agent.services.report_generator import generate_claim_report

st.set_page_config(
    page_title="TechCorp Expense Intelligence",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&family=Space+Grotesk:wght@600;700&display=swap');

    html, body, [class*="css"] {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    }
    h1, h2, h3, [data-testid="stMetricValue"] {
        font-family: 'Space Grotesk', 'Inter', sans-serif !important;
        letter-spacing: -0.02em;
    }
    .block-container {
        padding-top: 1.6rem !important;
        padding-bottom: 3rem !important;
        max-width: 1260px !important;
    }
    /* Top Cobalt Enterprise Header Strip */
    .tc-hero {
        background: linear-gradient(135deg, #1240e0 0%, #0d2fa8 100%);
        color: #ffffff;
        padding: 22px 26px;
        border-radius: 12px;
        margin-bottom: 20px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        box-shadow: 0 4px 18px rgba(18, 64, 224, 0.16);
    }
    .tc-hero-title {
        font-family: 'Space Grotesk', sans-serif;
        font-size: 1.45rem;
        font-weight: 700;
        margin: 0;
        color: #ffffff;
    }
    .tc-hero-sub {
        font-size: 0.86rem;
        color: #dbeafe;
        margin-top: 4px;
    }
    .tc-hero-pill {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.76rem;
        background: rgba(255, 255, 255, 0.16);
        border: 1px solid rgba(255, 255, 255, 0.28);
        padding: 5px 11px;
        border-radius: 999px;
        color: #ffffff;
        white-space: nowrap;
    }
    /* Metric Cards */
    [data-testid="stMetric"] {
        background: rgba(148, 163, 184, 0.07);
        border: 1px solid rgba(148, 163, 184, 0.22);
        border-radius: 10px;
        padding: 13px 16px;
    }
    [data-testid="stMetricLabel"] {
        font-size: 0.78rem !important;
        font-weight: 500 !important;
        opacity: 0.78;
    }
    [data-testid="stMetricValue"] {
        font-size: 1.45rem !important;
        font-weight: 700 !important;
    }
    /* Status & Risk Badges */
    .tc-badge {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 0.75rem;
        font-weight: 600;
        letter-spacing: 0.01em;
    }
    .b-green { background: #ecfdf5; color: #059669; border: 1px solid #a7f3d0; }
    .b-amber { background: #fffbeb; color: #b45309; border: 1px solid #fde68a; }
    .b-red   { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; }
    .b-blue  { background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; }

    /* Executive Verdict Banner */
    .tc-verdict {
        border-radius: 10px;
        padding: 15px 18px;
        margin: 10px 0 16px 0;
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 12px;
    }
    .v-green { background: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46; }
    .v-amber { background: #fffbeb; border: 1px solid #fde68a; color: #92400e; }
    .v-red   { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; }
    .v-blue  { background: #eff6ff; border: 1px solid #bfdbfe; color: #1e40af; }

    /* Pipeline Stepper */
    .tc-pipe-grid {
        display: grid;
        grid-template-columns: repeat(5, minmax(0, 1fr));
        gap: 8px;
        margin: 12px 0 18px 0;
    }
    .tc-pipe-node {
        border: 1px solid rgba(16, 185, 129, 0.35);
        background: rgba(16, 185, 129, 0.07);
        border-radius: 8px;
        padding: 8px 11px;
        font-size: 0.78rem;
    }
    .tc-pipe-node b {
        display: block;
        font-size: 0.8rem;
    }
    .tc-pipe-node span {
        opacity: 0.72;
        font-size: 0.72rem;
    }
    /* Primary Button Refinement */
    button[kind="primary"] {
        background-color: #1240e0 !important;
        border-color: #1240e0 !important;
        font-weight: 600 !important;
        border-radius: 8px !important;
    }
    button[kind="primary"]:hover {
        background-color: #0e32b3 !important;
        border-color: #0e32b3 !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def _load_service() -> ClaimService:
    return get_claim_service()


service = _load_service()


def _fmt_money(amount: Any, currency: str = "USD") -> str:
    try:
        dec = Decimal(str(amount or "0"))
    except Exception:
        dec = Decimal("0")
    sym = {"USD": "$", "INR": "₹", "EUR": "€", "GBP": "£"}.get(currency, f"{currency} ")
    return f"{sym}{dec:,.2f}"


def _status_badge(status_val: str) -> str:
    mapping = {
        "AUTO_APPROVAL": ("b-green", "Auto-Approved"),
        "APPROVED_BY_REVIEWER": ("b-green", "Approved (Full)"),
        "APPROVED_WITH_DEDUCTIONS": ("b-blue", "Approved w/ Deductions"),
        "PENDING_REVIEW": ("b-amber", "Pending Review"),
        "PENDING_CLARIFICATION": ("b-amber", "Clarification Hold"),
        "REJECTED_BY_REVIEWER": ("b-red", "Rejected"),
    }
    cls, label = mapping.get(status_val, ("b-blue", status_val))
    return f'<span class="tc-badge {cls}">{label}</span>'


def _risk_badge(tier: str, score: int) -> str:
    cls = {"LOW": "b-green", "MEDIUM": "b-blue", "HIGH": "b-amber", "CRITICAL": "b-red"}.get(
        tier, "b-blue"
    )
    return f'<span class="tc-badge {cls}">{tier} · {score}/100</span>'


def _render_audit_dossier(claim: dict[str, Any]) -> None:
    """Render an executive, easy-to-read visual audit dossier for a claim."""
    elig = claim.get("eligibility") or {}
    inv = claim.get("invoice") or {}
    pol = claim.get("policy_assessment") or {}
    cur = claim.get("currency", "USD")
    timings = claim.get("node_timings_ms") or {}
    status_val = claim["final_status"]

    if status_val == "AUTO_APPROVAL":
        v_cls = "v-green"
        headline = (
            f"Auto-Approved for {_fmt_money(claim['eligible_amount'], cur)} — "
            "All financial, fraud, and policy gates passed"
        )
    elif status_val in {"PENDING_REVIEW", "PENDING_CLARIFICATION"}:
        v_cls = "v-amber"
        ded = _fmt_money(elig.get("total_deductions", "0"), cur)
        headline = (
            f"Routed to {claim['required_approver']} — "
            f"Net Eligible {_fmt_money(claim['eligible_amount'], cur)} ({ded} policy deductions)"
        )
    elif status_val == "REJECTED_BY_REVIEWER":
        v_cls = "v-red"
        headline = f"Claim Rejected by {claim.get('reviewer_name') or 'Finance Reviewer'}"
    else:
        v_cls = "v-blue"
        headline = (
            f"Finalized by {claim.get('reviewer_name') or 'Finance'} — "
            f"Approved {_fmt_money(claim.get('approved_amount'), cur)}"
        )

    st.markdown(
        f"""
        <div class="tc-verdict {v_cls}">
            <div>
                <div style="font-weight:700;font-size:0.98rem;">{headline}</div>
                <div style="font-size:0.8rem;opacity:0.88;margin-top:2px;">
                    Claim <code>{claim["claim_id"]}</code> · {claim["employee_name"]}
                    ({claim["employee_id"]}) · {claim["expense_category"]}
                </div>
            </div>
            <div>
                {_risk_badge(claim["risk_tier"], int(claim["risk_score"]))}
                &nbsp;{_status_badge(status_val)}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Receipt Billed", _fmt_money(claim["invoice_total"], cur))
    k2.metric("Policy Deductions", f"-{_fmt_money(elig.get('total_deductions', 0), cur)}")
    k3.metric("Net Eligible Payout", _fmt_money(claim["eligible_amount"], cur))
    k4.metric("OCR Confidence", f"{float(claim['overall_confidence']):.0%}")

    ocr_ms = f"{round(timings['extract_invoice'])} ms" if "extract_invoice" in timings else "Done"
    math_ms = (
        f"{timings['financial_validation']} ms" if "financial_validation" in timings else "Verified"
    )
    cite_cnt = len(pol.get("citations") or [])
    r_stat = claim["routing_status"]
    st.markdown(
        f"""
        <div class="tc-pipe-grid">
            <div class="tc-pipe-node"><b>1. Vision OCR ✓</b><span>{ocr_ms}</span></div>
            <div class="tc-pipe-node"><b>2. Validation ✓</b><span>{math_ms} + GSTIN</span></div>
            <div class="tc-pipe-node"><b>3a‖3b Parallel ✓</b><span>Dup ‖ {cite_cnt} RAG</span></div>
            <div class="tc-pipe-node"><b>3c–4. Fan-In ✓</b><span>{r_stat}</span></div>
            <div class="tc-pipe-node"><b>5–6. Report ✓</b><span>SqliteSaver + PDF</span></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    rep_path_str = claim.get("report_path")
    rep_path = Path(rep_path_str) if rep_path_str else None
    if rep_path is None or not rep_path.is_file():
        gen = generate_claim_report(claim)
        rep_path = Path(gen["pdf_path"])
        claim["report_path"] = str(rep_path)
        service.repo.save_claim(claim)
    if rep_path.is_file():
        st.download_button(
            f"Download Official Audit Certificate ({claim['claim_id']}.pdf)",
            data=rep_path.read_bytes(),
            file_name=f"{claim['claim_id']}_audit_report.pdf",
            mime="application/pdf",
            key=f"dl_pdf_{claim['claim_id']}",
        )

    for dup in claim.get("duplicate_matches") or []:
        st.error(f"Duplicate Alert: {dup}")

    sub1, sub2, sub3 = st.tabs(
        ["Audit Memorandum", "Itemized Charges & Deductions", "Policy Citations & Audit Log"]
    )

    with sub1:
        st.markdown(claim.get("audit_summary") or "_No memorandum generated._")

    with sub2:
        info_c1, info_c2, info_c3, info_c4 = st.columns(4)
        info_c1.caption(f"**Vendor:** {inv.get('vendor_name') or 'N/A'}")
        info_c2.caption(f"**Invoice #:** `{inv.get('invoice_number') or 'N/A'}`")
        info_c3.caption(f"**Date:** {inv.get('invoice_date') or 'N/A'}")
        info_c4.caption(
            f"**Card / Code:** `{inv.get('payment_card_last4') or '—'}` · "
            f"`{inv.get('corporate_rate_code') or 'None'}`"
        )

        line_items = inv.get("line_items") or []
        if line_items:
            st.markdown("###### Itemized Receipt Lines")
            st.dataframe(pd.DataFrame(line_items), use_container_width=True, hide_index=True)

        ded_items = elig.get("deduction_items") or []
        if ded_items:
            st.markdown("###### Applied Policy Deductions")
            st.dataframe(pd.DataFrame(ded_items), use_container_width=True, hide_index=True)

        v_checks = claim.get("validation_checks") or []
        if v_checks:
            st.markdown("###### Deterministic Validation Rule Checklist")
            st.dataframe(pd.DataFrame(v_checks), use_container_width=True, hide_index=True)

        near_m = (claim.get("duplicate_report") or {}).get("near_matches") or []
        if near_m:
            st.markdown("###### Historical Near-Match Similarity (±2% / ±3 Days)")
            st.dataframe(pd.DataFrame(near_m), use_container_width=True, hide_index=True)

    with sub3:
        p_flags = pol.get("policy_flags") or []
        if p_flags:
            st.markdown("###### Policy Compliance Flags")
            st.dataframe(pd.DataFrame(p_flags), use_container_width=True, hide_index=True)

        citations = pol.get("citations") or []
        if citations:
            st.markdown("###### Cited Policy Clauses (`POL-FIN-2026-04`)")
            for c in citations:
                st.code(c, language=None)

        events = claim.get("audit_events") or []
        if events:
            st.markdown("###### SOX Immutable Event Log")
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Time (UTC)": e["created_at"][:19].replace("T", " "),
                            "Event": e["event_type"],
                            "Actor": e["actor"],
                            "Transition": f"{e['previous_status'] or 'START'} -> {e['new_status']}",
                        }
                        for e in events
                    ]
                ),
                use_container_width=True,
                hide_index=True,
            )

        with st.expander("Developer Inspector (Raw JSON)"):
            st.json(claim)


# --------------------------------------------------
# Sidebar: Clean Workspace Switcher & Employee Profile
# --------------------------------------------------
analytics = service.repo.get_analytics_summary()
chunk_count = get_policy_chunk_count()
pending_count = analytics["pending_review_count"]

with st.sidebar:
    st.markdown("### TechCorp Finance")
    st.caption(f"Policy Baseline · `{settings.policy_document_id}`")

    nav_options = [
        "New Expense Claim",
        f"Reviewer Queue ({pending_count})",
        "Claims & Audit Ledger",
        "Insights & Policy RAG",
    ]
    active_nav = st.radio("Workspace", nav_options, label_visibility="collapsed")

    st.divider()
    st.caption("ACTIVE EMPLOYEE PROFILE")
    persona_labels = [f"{p['employee_name']} ({p['employee_id']})" for p in EMPLOYEE_PERSONAS] + [
        "Custom Employee..."
    ]
    selected_persona_label = st.selectbox(
        "Submitting As",
        persona_labels,
        label_visibility="collapsed",
    )

    if selected_persona_label == "Custom Employee...":
        active_emp_id = st.text_input("Employee ID", value="EMP-5001")
        active_emp_name = st.text_input("Full Name", value="Alex Morgan")
        active_dept = st.text_input("Department", value="Product Engineering")
        active_title = st.text_input("Title", value="Principal Engineer")
    else:
        p_idx = persona_labels.index(selected_persona_label)
        p_obj = EMPLOYEE_PERSONAS[p_idx]
        active_emp_id = p_obj["employee_id"]
        active_emp_name = p_obj["employee_name"]
        active_dept = p_obj["department"]
        active_title = p_obj["employee_title"]
        st.caption(f"{active_title} · {active_dept}")

    st.divider()
    sb1, sb2 = st.columns(2)
    sb1.metric("Audited", analytics["total_claims"])
    sb2.metric("Auto-Rate", f"{analytics['auto_approval_rate']}%")
    st.caption(f"ChromaDB Vector Store · `{chunk_count}` indexed clauses")


# --------------------------------------------------
# Top Hero Banner
# --------------------------------------------------
st.markdown(
    f"""
    <div class="tc-hero">
        <div>
            <div class="tc-hero-title">Enterprise Expense Intelligence</div>
            <div class="tc-hero-sub">
                Automated Vision Extraction · Deterministic Tax & Cap Controls ·
                3-Layer Fraud Screening · Policy RAG
            </div>
        </div>
        <div class="tc-hero-pill">{settings.policy_document_id} · ONLINE</div>
    </div>
    """,
    unsafe_allow_html=True,
)


# ==================================================
# WORKSPACE 1: NEW EXPENSE CLAIM
# ==================================================
if active_nav == "New Expense Claim":
    st.markdown("#### Quick-Run Sample Scenarios")
    st.caption("Run a complete end-to-end AI policy audit in one click.")

    sample_cols = st.columns(4)
    triggered_sample_id: str | None = None
    for idx, (s_id, s_data) in enumerate(SAMPLE_SCENARIOS.items()):
        with sample_cols[idx]:
            with st.container(border=True):
                st.caption(f"**{s_data['expected_outcome']}** · `{s_data['amount_label']}`")
                st.markdown(f"**{s_data['title']}**")
                st.caption(s_data["subtitle"])
                if st.button(
                    "Run Sample",
                    key=f"run_sample_{s_id}",
                    use_container_width=True,
                ):
                    triggered_sample_id = s_id

    if triggered_sample_id:
        scen = SAMPLE_SCENARIOS[triggered_sample_id]
        sample_pdf = (BASE_DIR / scen["file"]).resolve()
        if not sample_pdf.is_file():
            generate_all_sample_invoices()
        ctx = ClaimSubmissionContext.model_validate(
            {**scen["context"], "submission_date": date.today()}
        )
        with st.spinner(f"Auditing '{scen['title']}' via Gemini Vision & Policy RAG..."):
            result_claim = service.submit_claim(
                source_file_path=sample_pdf,
                original_filename=sample_pdf.name,
                context=ctx,
            )
        st.session_state["last_claim_id"] = result_claim["claim_id"]

    st.markdown("#### Submit Custom Receipt")
    with st.container(border=True):
        u_col1, u_col2 = st.columns([1, 1.35])

        with u_col1:
            invoice_file = st.file_uploader(
                "1. Drop Receipt or Tax Invoice (PDF, PNG, JPG, WEBP)",
                type=["pdf", "jpg", "jpeg", "png", "webp"],
            )
            st.caption(
                f"Submitting as **{active_emp_name}** (`{active_emp_id}`) · "
                "Switch persona anytime in the left sidebar."
            )

        with u_col2:
            categories = [
                "Hotel",
                "Meals",
                "Airfare / Travel",
                "Ground Transport / Car Rental",
                "Conferences & Training",
                "SaaS / Cloud / IT",
                "Client Gifts",
            ]
            expense_category = st.selectbox("2. Expense Category", categories)

            # Minimal progressive category fields
            market_tier = 2
            nights = 2
            conference_hotel_block = False
            meal_type = "Individual Overnight"
            attendee_count = 1
            attendee_details = ""
            flight_type = "Domestic"
            cabin_class = "Economy"
            transport_mode = "Ride-Hail / Transit"
            rental_days = 1
            infosec_approved = False
            is_new_hire_ergonomic = False
            government_official_recipient = False

            if expense_category == "Hotel":
                hc1, hc2 = st.columns(2)
                market_tier = hc1.selectbox(
                    "Market Tier",
                    [1, 2, 3],
                    index=1,
                    format_func=lambda x: {
                        1: "Tier 1 ($325/night)",
                        2: "Tier 2 ($250/night)",
                        3: "Tier 3 ($195/night)",
                    }[x],
                )
                nights = int(hc2.number_input("Nights", min_value=1, value=2))
                conference_hotel_block = st.checkbox(
                    "Official Conference Block ($265/night w/ CORP-TECH-04)"
                )
            elif expense_category == "Meals":
                mc1, mc2 = st.columns(2)
                meal_type = mc1.selectbox(
                    "Meal Type",
                    [
                        "Individual Overnight",
                        "Client Entertainment",
                        "Executive QBR",
                        "Internal Team",
                    ],
                )
                attendee_count = int(mc2.number_input("Attendees", min_value=1, value=1))
                if meal_type in {"Client Entertainment", "Executive QBR"}:
                    attendee_details = st.text_input(
                        "Attendee Names & Companies",
                        placeholder="Jane Doe (TechCorp), John Smith (Acme CTO)",
                    )
            elif expense_category == "Airfare / Travel":
                ac1, ac2 = st.columns(2)
                flight_type = ac1.selectbox("Route", ["Domestic", "International"])
                cabin_class = ac2.selectbox(
                    "Cabin", ["Economy", "Premium Economy", "Business", "First"]
                )
            elif expense_category == "Ground Transport / Car Rental":
                gc1, gc2 = st.columns(2)
                transport_mode = gc1.selectbox(
                    "Mode", ["Ride-Hail / Transit", "Car Rental", "Personal Mileage"]
                )
                if transport_mode == "Car Rental":
                    rental_days = int(gc2.number_input("Rental Days", min_value=1, value=2))
            elif expense_category == "SaaS / Cloud / IT":
                sc1, sc2 = st.columns(2)
                infosec_approved = sc1.checkbox("IT InfoSec Approved")
                is_new_hire_ergonomic = sc2.checkbox("New-Hire Ergonomic Stipend")
            elif expense_category == "Client Gifts":
                gc1, gc2 = st.columns(2)
                attendee_count = int(gc1.number_input("Recipients", min_value=1, value=1))
                government_official_recipient = gc2.checkbox("Government Official (FCPA)")

            business_purpose = st.text_input(
                "3. Business Purpose",
                placeholder="e.g., Q4 Enterprise Architecture Review — Austin TX",
            )

            with st.expander("Optional Overrides & Pre-Approvals (Claimed Amount, PO #, VP)"):
                oc1, oc2 = st.columns(2)
                claimed_raw = oc1.text_input("Claimed Amount Override", placeholder="Full receipt")
                po_number = oc2.text_input("Purchase Order #", placeholder="PO-2026-TC-1042")
                vp_preapproval = st.checkbox("VP Exception / Pre-Approval Attached")

            submit_btn = st.button(
                "Validate & Submit Expense Claim",
                type="primary",
                use_container_width=True,
            )

    if submit_btn:
        if invoice_file is None:
            st.error(
                "Please drop or select a receipt file (or click a Sample Scenario card above)."
            )
        elif not business_purpose.strip():
            st.error("Please enter a concise Business Purpose.")
        else:
            temp_path: Path | None = None
            try:
                parsed_claimed = Decimal(claimed_raw.strip()) if claimed_raw.strip() else None
                suffix = Path(invoice_file.name).suffix
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                    tmp.write(invoice_file.getvalue())
                    temp_path = Path(tmp.name)

                ctx = ClaimSubmissionContext(
                    employee_id=active_emp_id.strip(),
                    employee_name=active_emp_name.strip(),
                    department=active_dept.strip(),
                    employee_title=active_title.strip(),
                    expense_category=expense_category,  # type: ignore[arg-type]
                    business_purpose=business_purpose.strip(),
                    claimed_amount=parsed_claimed,
                    submission_date=date.today(),
                    market_tier=market_tier,
                    nights=nights,
                    conference_hotel_block=conference_hotel_block,
                    meal_type=meal_type,  # type: ignore[arg-type]
                    attendee_count=attendee_count,
                    attendee_details=attendee_details or None,
                    flight_type=flight_type,  # type: ignore[arg-type]
                    cabin_class=cabin_class,  # type: ignore[arg-type]
                    transport_mode=transport_mode,  # type: ignore[arg-type]
                    rental_days=rental_days,
                    purchase_order_number=po_number.strip() or None,
                    vp_preapproval=vp_preapproval,
                    infosec_approved=infosec_approved,
                    government_official_recipient=government_official_recipient,
                    is_new_hire_ergonomic=is_new_hire_ergonomic,
                )
                with st.spinner("Running Vision OCR, Tax/Cap Rules, Fraud Check & Policy RAG..."):
                    created = service.submit_claim(temp_path, invoice_file.name, ctx)
                st.session_state["last_claim_id"] = created["claim_id"]
            except Exception as err:
                st.error(f"Claim processing failed: {err}")
            finally:
                if temp_path and temp_path.exists():
                    temp_path.unlink(missing_ok=True)

    if st.session_state.get("last_claim_id"):
        latest = service.repo.get_claim(st.session_state["last_claim_id"])
        if latest:
            _render_audit_dossier(latest)


# ==================================================
# WORKSPACE 2: FINANCE REVIEWER QUEUE (HITL)
# ==================================================
elif active_nav.startswith("Reviewer Queue"):
    pending_list = [
        c
        for c in service.repo.list_claims(limit=200)
        if c["final_status"] in {"PENDING_REVIEW", "PENDING_CLARIFICATION"}
    ]
    pending_list.sort(key=lambda c: int(c.get("risk_score", 0)), reverse=True)

    if not pending_list:
        with st.container(border=True):
            st.markdown("#### Inbox Zero — All Claims Adjudicated")
            st.caption("No expense claims are currently awaiting Finance or VP review.")
    else:
        queue_map = {
            f"{c['claim_id']} · {c['employee_name']} · "
            f"{_fmt_money(c['invoice_total'], c['currency'])} ({c['risk_tier']})": c["claim_id"]
            for c in pending_list
        }
        chosen_label = st.selectbox("Active Claim in Queue", list(queue_map.keys()))
        active_claim = service.repo.get_claim(queue_map[chosen_label])

        if active_claim:
            cur = active_claim.get("currency", "USD")
            col_dossier, col_action = st.columns([1.55, 1])

            with col_dossier:
                with st.container(border=True):
                    st.markdown(
                        f"#### {active_claim['vendor_name'] or 'Vendor'} — "
                        f"`{active_claim['claim_id']}`"
                    )
                    st.caption(
                        f"{active_claim['employee_name']} (`{active_claim['employee_id']}`) · "
                        f"{active_claim['expense_category']} · "
                        f"Approver: **{active_claim['required_approver']}**"
                    )
                    for reason in (active_claim.get("routing_result") or {}).get("reason") or []:
                        st.warning(reason)

                    stored_file = active_claim.get("stored_file_path")
                    if stored_file and Path(stored_file).is_file():
                        fpath = Path(stored_file)
                        if fpath.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                            st.image(str(fpath), caption=fpath.name, use_container_width=True)
                        else:
                            st.download_button(
                                f"Download Original Receipt ({fpath.name})",
                                data=fpath.read_bytes(),
                                file_name=fpath.name,
                                mime="application/pdf",
                            )

                    st.markdown("###### AI Audit Memorandum")
                    st.markdown(active_claim.get("audit_summary") or "")

            with col_action:
                with st.container(border=True):
                    st.markdown("#### Adjudicate Claim")
                    st.caption(
                        f"Billed: **{_fmt_money(active_claim['invoice_total'], cur)}** · "
                        f"Eligible: **{_fmt_money(active_claim['eligible_amount'], cur)}**"
                    )

                    preset_action = st.radio(
                        "Quick Action",
                        [
                            "Approve Net Eligible (Recommended)",
                            "Approve Full Billed Amount",
                            "Request Employee Clarification",
                            "Reject Claim ($0.00)",
                        ],
                    )
                    preset_map = {
                        "Approve Net Eligible (Recommended)": (
                            "APPROVED_ADJUSTED",
                            float(Decimal(str(active_claim["eligible_amount"] or "0"))),
                            "Approved net eligible amount after deducting policy exclusions "
                            f"per {settings.policy_document_id}.",
                        ),
                        "Approve Full Billed Amount": (
                            "APPROVED",
                            float(Decimal(str(active_claim["invoice_total"] or "0"))),
                            "Approved full billed amount under documented business exception.",
                        ),
                        "Request Employee Clarification": (
                            "PENDING_CLARIFICATION",
                            float(Decimal(str(active_claim["eligible_amount"] or "0"))),
                            "Placed on hold pending itemized documentation or VP approval.",
                        ),
                        "Reject Claim ($0.00)": (
                            "REJECTED",
                            0.0,
                            "Rejected claim due to policy non-compliance.",
                        ),
                    }
                    dec_code, def_amt, def_note = preset_map[preset_action]

                    with st.form(f"adj_form_{active_claim['claim_id']}"):
                        r_id = st.text_input("Reviewer ID", value="FIN-CTRL-01")
                        r_name = st.text_input(
                            "Reviewer Name", value="Ananya Desai (Senior Finance Controller)"
                        )
                        app_amt = st.number_input(
                            f"Approved Payout ({cur})",
                            min_value=0.0,
                            value=def_amt,
                            step=1.0,
                        )
                        rationale = st.text_area("SOX Audit Rationale", value=def_note)
                        confirm = st.form_submit_button(
                            "Confirm & Finalize Decision",
                            type="primary",
                            use_container_width=True,
                        )

                    if confirm:
                        req = ReviewerDecisionRequest(
                            reviewer_id=r_id.strip(),
                            reviewer_name=r_name.strip(),
                            decision=dec_code,  # type: ignore[arg-type]
                            approved_amount=Decimal(str(round(app_amt, 2))),
                            comments=rationale.strip(),
                        )
                        service.review_claim(active_claim["claim_id"], req)
                        st.success("Decision recorded and LangGraph checkpoint finalized.")
                        st.rerun()


# ==================================================
# WORKSPACE 3: CLAIMS & AUDIT LEDGER
# ==================================================
elif active_nav == "Claims & Audit Ledger":
    fc1, fc2, fc3 = st.columns([1.2, 1.2, 2])
    st_filter = fc1.selectbox(
        "Status",
        [
            "All",
            "PENDING_REVIEW",
            "AUTO_APPROVAL",
            "APPROVED_WITH_DEDUCTIONS",
            "APPROVED_BY_REVIEWER",
            "PENDING_CLARIFICATION",
            "REJECTED_BY_REVIEWER",
        ],
    )
    cat_filter = fc2.selectbox(
        "Category",
        [
            "All",
            "Hotel",
            "Meals",
            "Airfare / Travel",
            "Ground Transport / Car Rental",
            "Conferences & Training",
            "SaaS / Cloud / IT",
            "Client Gifts",
        ],
    )
    q_search = fc3.text_input("Search", placeholder="Claim ID, employee, vendor, or invoice #...")

    claims_list = service.repo.list_claims(
        status=None if st_filter == "All" else st_filter,
        category=None if cat_filter == "All" else cat_filter,
        search=q_search.strip() or None,
        limit=250,
    )

    if not claims_list:
        st.info("No claims match the current filters.")
    else:
        rows = [
            {
                "Claim ID": c["claim_id"],
                "Date": c["created_at"][:10],
                "Employee": f"{c['employee_name']} ({c['employee_id']})",
                "Category": c["expense_category"],
                "Vendor": c["vendor_name"] or "N/A",
                "Billed": _fmt_money(c["invoice_total"], c["currency"]),
                "Eligible": _fmt_money(c["eligible_amount"], c["currency"]),
                "Risk": f"{c['risk_tier']} ({c['risk_score']})",
                "Status": c["final_status"],
            }
            for c in claims_list
        ]
        df = pd.DataFrame(rows)
        st.dataframe(df, use_container_width=True, hide_index=True)

        dl1, dl2, dl3 = st.columns([1, 1, 2])
        dl1.download_button(
            "Export CSV",
            data=df.to_csv(index=False).encode("utf-8"),
            file_name="techcorp_claims_ledger.csv",
            mime="text/csv",
            use_container_width=True,
        )
        dl2.download_button(
            "Export SOX JSON",
            data=json.dumps(claims_list, indent=2, default=str).encode("utf-8"),
            file_name="techcorp_sox_audit.json",
            mime="application/json",
            use_container_width=True,
        )
        selected_id = dl3.selectbox(
            "Inspect Claim Dossier",
            [c["claim_id"] for c in claims_list],
            label_visibility="collapsed",
        )
        detail = service.repo.get_claim(selected_id)
        if detail:
            _render_audit_dossier(detail)


# ==================================================
# WORKSPACE 4: INSIGHTS & POLICY RAG
# ==================================================
else:
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Claims Audited", analytics["total_claims"])
    m2.metric("Touchless Rate", f"{analytics['auto_approval_rate']}%")
    m3.metric("Gross Claimed", f"${Decimal(analytics['total_claimed_amount']):,.2f}")
    m4.metric("Net Approved", f"${Decimal(analytics['total_approved_amount']):,.2f}")
    m5.metric("Cost Avoidance", f"${Decimal(analytics['policy_savings_amount']):,.2f}")

    if analytics["total_claims"] > 0:
        c_left, c_right = st.columns(2)
        with c_left:
            with st.container(border=True):
                st.markdown("##### Spend by Expense Category")
                cat_df = pd.DataFrame(
                    [
                        {
                            "Category": k,
                            "Claims": v["count"],
                            "Claimed ($)": float(v["claimed_amount"]),
                            "Eligible ($)": float(v["eligible_amount"]),
                        }
                        for k, v in analytics["by_category"].items()
                    ]
                )
                st.dataframe(cat_df, use_container_width=True, hide_index=True)
        with c_right:
            with st.container(border=True):
                st.markdown("##### Audit Risk Distribution")
                risk_df = pd.DataFrame(
                    [{"Risk Tier": k, "Claims": v} for k, v in analytics["by_risk_tier"].items()]
                ).set_index("Risk Tier")
                st.bar_chart(risk_df, color="#1240e0")

    with st.container(border=True):
        t_col1, t_col2 = st.columns(2)
        with t_col1:
            st.markdown("##### GSTIN Mock Taxpayer Registry")
            g_in = st.text_input("Verify 15-Char GSTIN", value="27AABCS1234F1Z5")
            if g_in.strip():
                g_res = gstin_lookup(g_in.strip(), db_path=service.repo.db_path)
                st.caption(
                    f"**Status:** `{g_res['status']}` · **Entity:** "
                    f"{g_res.get('legal_name') or 'Unlisted'} · "
                    f"**State:** {g_res.get('state_name') or 'N/A'} · "
                    f"**Checksum:** `{'Valid' if g_res['checksum_valid'] else 'Mismatch'}`"
                )
        with t_col2:
            st.markdown("##### Reviewer Feedback Memory")
            fb_rows = service.repo.list_reviewer_feedback(limit=5)
            if fb_rows:
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Claim": f["claim_id"],
                                "Decision": f["reviewer_decision"],
                                "Delta": f["amount_delta"],
                                "Notes": f["reviewer_comments"],
                            }
                            for f in fb_rows
                        ]
                    ),
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.caption("Adjudicate a claim in Reviewer Queue to populate calibration memory.")

    with st.container(border=True):
        p_head1, p_head2 = st.columns([4, 1])
        p_head1.markdown(f"#### Policy Knowledge Base (`{settings.policy_document_id}`)")
        if p_head2.button("Re-Index PDF", use_container_width=True):
            cnt = ingest_policies()
            st.success(f"Indexed {cnt} policy clauses.")

        query = st.text_input(
            "Ask or search any policy rule",
            value="What are the hotel nightly rate limits and conference rate code requirements?",
        )
        if query.strip():
            for idx, doc in enumerate(retrieve_policy_clauses(query.strip(), k=4), start=1):
                clause = doc.metadata.get("clause", "General")
                page = doc.metadata.get("page", "?")
                with st.expander(
                    f"Clause §{clause} · Page {page} ({doc.metadata.get('source', 'Policy')})",
                    expanded=(idx == 1),
                ):
                    st.text(doc.page_content)
