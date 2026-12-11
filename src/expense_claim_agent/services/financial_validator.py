"""Enterprise deterministic financial, tax, compliance, and eligibility engine."""

from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from expense_claim_agent.config import settings
from expense_claim_agent.models.claim import (
    ClaimSubmissionContext,
    DeductionLine,
    EligibilityBreakdown,
    ValidationCheck,
    ValidationFinding,
)
from expense_claim_agent.models.invoice import BillExtraction, InvoiceLineItem
from expense_claim_agent.services.gstin_registry import gstin_lookup

GSTIN_REGEX = re.compile(r"^([0-9]{2})[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
VALID_GST_STATE_CODES = {f"{i:02d}" for i in range(1, 39)} | {"97", "99"}
US_EIN_REGEX = re.compile(r"^\d{2}-\d{7}$")
PO_NUMBER_REGEX = re.compile(r"^PO-\d{4}-TC-\d{4}$", re.IGNORECASE)

VAGUE_PURPOSES = {
    "travel",
    "business travel",
    "meal",
    "meals",
    "business meal",
    "dinner",
    "lunch",
    "hotel",
    "misc",
    "miscellaneous",
    "expense",
    "expenses",
    "reimbursement",
    "trip",
    "n/a",
    "na",
    "none",
}

HOTEL_PROHIBITED_KEYWORDS = (
    "mini-bar",
    "minibar",
    "pay-per-view",
    "movie",
    "spa",
    "massage",
    "gym",
    "fitness",
)
ALCOHOL_KEYWORDS = ("alcohol", "wine", "beer", "cocktail", "liquor", "whiskey", "vodka", "bar ")
GIFT_CARD_KEYWORDS = ("gift card", "giftcard", "prepaid card", "cash equivalent", "amazon voucher")

HOTEL_TIER_CAPS: dict[int, Decimal] = {
    1: Decimal("325.00"),
    2: Decimal("250.00"),
    3: Decimal("195.00"),
}


def _money(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def validate_gstin(gstin: str) -> str | None:
    """Return an error string if GSTIN is invalid, otherwise None."""
    cleaned = gstin.strip().upper()
    match = GSTIN_REGEX.match(cleaned)
    if not match:
        return (
            f"Invalid GSTIN format '{gstin}'. Expected 15-character Indian GSTIN "
            "(e.g., 29ABCDE1234F1Z5)."
        )
    state_code = match.group(1)
    if state_code not in VALID_GST_STATE_CODES:
        return f"Invalid GSTIN state code '{state_code}' in '{gstin}'."
    return None


def _matches_any(item: InvoiceLineItem, categories: set[str], keywords: tuple[str, ...]) -> bool:
    cat = (item.category or "").strip().lower()
    if cat in categories:
        return True
    desc = (item.description or "").strip().lower()
    return any(kw in desc for kw in keywords)


def evaluate_validation_checklist(
    invoice: BillExtraction,
    context: ClaimSubmissionContext | None = None,
    db_path: str | Path | None = None,
) -> tuple[
    list[str],
    list[ValidationFinding],
    EligibilityBreakdown,
    list[ValidationCheck],
    dict[str, Any] | None,
]:
    """Execute full deterministic audit, GSTIN registry lookup, and pass/fail checklist."""
    findings: list[ValidationFinding] = []
    deductions: list[DeductionLine] = []
    non_reimb_total = Decimal("0")
    cap_overage_total = Decimal("0")
    gstin_info: dict[str, Any] | None = None

    def add_finding(
        code: str,
        severity: str,
        category: str,
        message: str,
        deduction: Decimal = Decimal("0"),
        clause_ref: str = "",
    ) -> None:
        d_amt = _money(deduction) if deduction > 0 else Decimal("0")
        findings.append(
            ValidationFinding(
                code=code,
                severity=severity,  # type: ignore[arg-type]
                category=category,
                message=message,
                deduction_amount=d_amt,
            )
        )
        if d_amt > 0 and clause_ref:
            deductions.append(
                DeductionLine(
                    reason=message,
                    clause_reference=clause_ref,
                    amount=d_amt,
                )
            )

    # 1. Core Substantiation & Confidence Checks (Section 1.1)
    if not invoice.vendor_name:
        add_finding("MISSING_VENDOR", "CRITICAL", "Substantiation", "Vendor name is missing.")

    if not invoice.invoice_number:
        add_finding(
            "MISSING_INVOICE_NUM", "CRITICAL", "Substantiation", "Invoice number is missing."
        )

    ref_today = context.submission_date if context else date.today()
    if invoice.invoice_date:
        if invoice.invoice_date > ref_today:
            add_finding(
                "FUTURE_INVOICE_DATE",
                "CRITICAL",
                "Temporal",
                "Invoice date is in the future.",
            )
        elif context is not None:
            age_days = (ref_today - invoice.invoice_date).days
            if age_days > settings.max_forfeiture_days:
                add_finding(
                    "FORFEITED_OVER_60_DAYS",
                    "CRITICAL",
                    "Temporal",
                    f"Claim submitted {age_days} days after transaction date; "
                    "claims older than 60 days are permanently forfeited (Section 1.1).",
                    deduction=invoice.total,
                    clause_ref="Section 1.1 (60-Day Forfeiture)",
                )
                cap_overage_total += invoice.total
            elif age_days > settings.submission_window_days and not context.vp_preapproval:
                add_finding(
                    "LATE_SUBMISSION_31_60_DAYS",
                    "WARNING",
                    "Temporal",
                    f"Claim submitted {age_days} days after transaction date; "
                    "31–60 day submissions require Department VP override (Section 1.1).",
                )

    if context and context.trip_start_date and context.trip_end_date and invoice.invoice_date:
        if not (context.trip_start_date <= invoice.invoice_date <= context.trip_end_date):
            add_finding(
                "OUTSIDE_TRIP_WINDOW",
                "WARNING",
                "Temporal",
                f"Invoice date {invoice.invoice_date} falls outside declared trip dates "
                f"({context.trip_start_date} to {context.trip_end_date}).",
            )

    # 2. Line-Item & Tax Arithmetic Audit (Section 8.1 Stage 3)
    for idx, item in enumerate(invoice.line_items, start=1):
        if item.quantity is not None and item.unit_price is not None:
            expected_line = _money(item.quantity * item.unit_price)
            if abs(expected_line - item.amount) > Decimal("0.05"):
                add_finding(
                    "LINE_ITEM_MATH_MISMATCH",
                    "WARNING",
                    "Arithmetic",
                    f"Line item #{idx} ('{item.description or 'Item'}'): "
                    f"{item.quantity} x {item.unit_price} = {expected_line}, "
                    f"but line shows {item.amount}.",
                )

    if invoice.subtotal is not None:
        if invoice.line_items:
            non_tax_lines = [
                li for li in invoice.line_items if (li.category or "").lower() != "tax"
            ]
            line_sum = sum((li.amount for li in non_tax_lines), Decimal("0"))
            all_line_sum = sum((li.amount for li in invoice.line_items), Decimal("0"))
            if (
                abs(line_sum - invoice.subtotal) > Decimal("0.05")
                and abs(all_line_sum - invoice.subtotal) > Decimal("0.05")
                and abs(all_line_sum - invoice.total) > Decimal("0.05")
            ):
                add_finding(
                    "SUBTOTAL_LINE_MISMATCH",
                    "WARNING",
                    "Arithmetic",
                    f"Sum of itemized charges ({_money(line_sum)}) does not match "
                    f"invoice subtotal ({invoice.subtotal}).",
                )

        calculated_total = (
            invoice.subtotal
            + invoice.cgst
            + invoice.sgst
            + invoice.igst
            + invoice.sales_tax
            + invoice.surcharges
            + invoice.tip_amount
            - invoice.discount_amount
        )
        if abs(calculated_total - invoice.total) > Decimal("0.02"):
            # Maintain exact legacy message phrasing when only GST/subtotal is used
            if (
                invoice.sales_tax == 0
                and invoice.surcharges == 0
                and invoice.tip_amount == 0
                and invoice.discount_amount == 0
            ):
                msg = (
                    f"Invoice total mismatch: calculated {calculated_total}, "
                    f"but invoice shows {invoice.total}."
                )
            else:
                msg = (
                    f"Invoice total mismatch: calculated {_money(calculated_total)} "
                    f"(subtotal + taxes + surcharges + tip - discount), "
                    f"but invoice shows {invoice.total}."
                )
            add_finding("TOTAL_ARITHMETIC_MISMATCH", "CRITICAL", "Arithmetic", msg)

    # 3. Tax & GST Compliance
    if (invoice.cgst > 0 or invoice.sgst > 0) and invoice.igst > 0:
        add_finding(
            "MIXED_CGST_IGST",
            "CRITICAL",
            "Tax",
            "Both CGST and IGST are present. Verify tax treatment.",
        )

    if (invoice.cgst > 0 or invoice.sgst > 0) and abs(invoice.cgst - invoice.sgst) > Decimal(
        "0.02"
    ):
        add_finding(
            "CGST_SGST_ASYMMETRY",
            "WARNING",
            "Tax",
            f"Intra-state CGST ({invoice.cgst}) and SGST ({invoice.sgst}) should be equal.",
        )

    if invoice.gstin:
        gst_error = validate_gstin(invoice.gstin)
        gstin_info = gstin_lookup(invoice.gstin, db_path=db_path)
        if gst_error:
            add_finding("INVALID_GSTIN", "CRITICAL", "Tax", gst_error)
        elif gstin_info["status"] in {"Cancelled", "Suspended"}:
            add_finding(
                "INACTIVE_GSTIN_REGISTRY",
                "CRITICAL",
                "Tax",
                f"Vendor GSTIN '{invoice.gstin}' ({gstin_info.get('legal_name')}) is "
                f"{gstin_info['status']} in the GSTIN registry.",
            )
        elif gstin_info["in_registry"] and invoice.vendor_name and gstin_info.get("legal_name"):
            v_norm = invoice.vendor_name.strip().lower()
            l_norm = str(gstin_info["legal_name"]).strip().lower()
            sim = SequenceMatcher(None, v_norm, l_norm).ratio()
            if sim < 0.35 and v_norm not in l_norm and l_norm not in v_norm:
                add_finding(
                    "GSTIN_VENDOR_NAME_MISMATCH",
                    "WARNING",
                    "Tax",
                    f"Invoice vendor '{invoice.vendor_name}' differs from GSTIN registered "
                    f"entity '{gstin_info['legal_name']}'.",
                )

    if invoice.tax_id and "-" in invoice.tax_id and len(invoice.tax_id.strip()) == 10:
        if not US_EIN_REGEX.match(invoice.tax_id.strip()):
            add_finding(
                "INVALID_TAX_ID",
                "WARNING",
                "Tax",
                f"Tax ID '{invoice.tax_id}' does not match standard EIN format (XX-XXXXXXX).",
            )

    if invoice.overall_confidence < settings.confidence_threshold:
        pct = int(settings.confidence_threshold * 100)
        add_finding(
            "LOW_EXTRACTION_CONFIDENCE",
            "WARNING",
            "Confidence",
            f"Invoice extraction confidence is below {pct}%.",
        )

    # 4. Contextual Enterprise Governance & Multi-Category Rules
    if context is not None:
        purpose_clean = context.business_purpose.strip()
        if len(purpose_clean) < 8 or purpose_clean.casefold() in VAGUE_PURPOSES:
            add_finding(
                "VAGUE_BUSINESS_PURPOSE",
                "WARNING",
                "Governance",
                f"Business purpose '{context.business_purpose}' is too vague; Section 1.1 "
                "requires an explicit, verifiable business purpose.",
            )

        if context.claimed_amount is not None and context.claimed_amount > invoice.total + Decimal(
            "0.01"
        ):
            overclaim = context.claimed_amount - invoice.total
            add_finding(
                "CLAIMED_EXCEEDS_INVOICE",
                "CRITICAL",
                "Fraud/Arithmetic",
                f"Claimed amount ({context.claimed_amount} {invoice.currency}) exceeds "
                f"receipt total ({invoice.total} {invoice.currency}) by {_money(overclaim)}.",
            )

        if not invoice.line_items and invoice.total >= Decimal("25.00"):
            add_finding(
                "UNITEMIZED_RECEIPT",
                "WARNING",
                "Substantiation",
                "Receipt lacks itemized line items; Section 1.1 rejects summary-only slips "
                "for expenses of $25.00 or more.",
            )

        # Corporate card matching (Section 2.1)
        if invoice.payment_card_last4:
            last4 = invoice.payment_card_last4.strip()[-4:]
            if last4 not in {"4820", "5678"}:
                add_finding(
                    "PERSONAL_OR_UNKNOWN_CARD",
                    "INFO",
                    "Corporate Card",
                    f"Paid with card ending in ****{last4} instead of Corporate Visa (****4820) "
                    "or Corporate AmEx (****5678); verify merchant card acceptance (Section 1.1).",
                )

        effective_po = (
            context.purchase_order_number or invoice.purchase_order_number or ""
        ).strip()

        # Category-specific deterministic adjudication (POL-FIN-2026-04 Sections 3-8)
        cat = context.expense_category

        if cat == "Hotel":
            if invoice.balance_due is not None and invoice.balance_due > Decimal("0.00"):
                add_finding(
                    "NON_ZERO_FOLIO_BALANCE",
                    "CRITICAL",
                    "Hotel Policy",
                    f"Hotel folio shows Balance Due of {invoice.balance_due}; "
                    "Section 4.1 mandates a $0.00 Balance Due final checkout folio.",
                )
            if invoice.payment_status and any(
                w in invoice.payment_status.upper() for w in ("RESERVATION", "DEPOSIT", "UNPAID")
            ):
                add_finding(
                    "INVALID_FOLIO_STATUS",
                    "CRITICAL",
                    "Hotel Policy",
                    f"Document status is '{invoice.payment_status}'; reservation confirmations "
                    "and deposit slips are invalid (Section 4.1).",
                )

            has_corp_code = "CORP-TECH-04" in (invoice.corporate_rate_code or "").upper()
            nightly_cap = HOTEL_TIER_CAPS.get(context.market_tier, Decimal("250.00"))
            if context.market_tier == 2 and context.conference_hotel_block:
                if has_corp_code:
                    nightly_cap = Decimal("265.00")
                else:
                    add_finding(
                        "CONFERENCE_CODE_MISSING",
                        "WARNING",
                        "Hotel Policy",
                        "Conference hotel block selected, but corporate rate code CORP-TECH-04 "
                        "was not found on the folio; standard $250/night Tier 2 cap applied.",
                    )

            room_total = Decimal("0")
            for item in invoice.line_items:
                if _matches_any(
                    item,
                    {"minibar", "alcohol", "entertainment_spa"},
                    HOTEL_PROHIBITED_KEYWORDS + ALCOHOL_KEYWORDS,
                ):
                    non_reimb_total += item.amount
                    add_finding(
                        "HOTEL_NON_REIMBURSABLE_ITEM",
                        "WARNING",
                        "Hotel Policy",
                        f"Excluded personal incidental '{item.description}' ({item.amount}) "
                        "per Section 4.1 (Mini-bar, alcohol, movies, spa, gym).",
                        deduction=item.amount,
                        clause_ref="Section 4.1 (Personal Incidentals)",
                    )
                elif _matches_any(item, {"laundry"}, ("laundry", "dry clean")):
                    if context.nights < 5:
                        non_reimb_total += item.amount
                        add_finding(
                            "HOTEL_LAUNDRY_UNDER_5_NIGHTS",
                            "WARNING",
                            "Hotel Policy",
                            f"Laundry charge ({item.amount}) excluded: stay is {context.nights} "
                            "night(s), below the 5-consecutive-night minimum (Section 4.1).",
                            deduction=item.amount,
                            clause_ref="Section 4.1 (Laundry < 5 Nights)",
                        )
                elif _matches_any(item, {"internet"}, ("wi-fi", "wifi", "internet")):
                    max_wifi = Decimal("20.00") * context.nights
                    if item.amount > max_wifi and invoice.currency == "USD":
                        excess = item.amount - max_wifi
                        cap_overage_total += excess
                        add_finding(
                            "HOTEL_WIFI_OVER_CAP",
                            "WARNING",
                            "Hotel Policy",
                            f"Business internet ({item.amount}) exceeds $20.00/day cap "
                            f"(${max_wifi} for {context.nights} night(s)).",
                            deduction=excess,
                            clause_ref="Section 4.1 (Wi-Fi Cap)",
                        )
                elif _matches_any(
                    item, {"room_rate"}, ("room", "accommodation", "lodging", "stay")
                ):
                    room_total += item.amount

            if invoice.currency == "USD" and room_total > 0:
                allowed_room_total = nightly_cap * context.nights
                if room_total > allowed_room_total and not context.vp_preapproval:
                    excess_room = room_total - allowed_room_total
                    cap_overage_total += excess_room
                    add_finding(
                        "HOTEL_NIGHTLY_RATE_EXCEEDED",
                        "WARNING",
                        "Hotel Policy",
                        f"Base room charges (${_money(room_total)} across {context.nights} "
                        f"night(s) = ${_money(room_total / context.nights)}/night) exceed Tier "
                        f"{context.market_tier} cap of ${nightly_cap}/night (Section 4).",
                        deduction=excess_room,
                        clause_ref="Section 4 (Nightly Tier Cap)",
                    )

        elif cat == "Meals":
            # Alcohol check (Section 5.2)
            for item in invoice.line_items:
                if _matches_any(item, {"alcohol"}, ALCOHOL_KEYWORDS):
                    if context.meal_type in {"Individual Overnight", "Internal Team"}:
                        non_reimb_total += item.amount
                        add_finding(
                            "MEAL_PROHIBITED_ALCOHOL",
                            "WARNING",
                            "Meals Policy",
                            f"Alcohol ('{item.description}': {item.amount}) is strictly "
                            f"prohibited on {context.meal_type} meals (Section 5.2).",
                            deduction=item.amount,
                            clause_ref="Section 5.2 (Alcohol Policy)",
                        )

            # Gratuity check (Sec 5.2: 15-20% std, 20-25% VP justification, >25% deducted)
            if invoice.tip_amount > 0 and invoice.subtotal and invoice.subtotal > 0:
                tip_pct = (invoice.tip_amount / invoice.subtotal) * Decimal("100")
                if tip_pct > Decimal("25.00"):
                    max_allowed_tip = _money(invoice.subtotal * Decimal("0.20"))
                    excess_tip = max(Decimal("0"), invoice.tip_amount - max_allowed_tip)
                    cap_overage_total += excess_tip
                    add_finding(
                        "EXCESSIVE_GRATUITY_OVER_25",
                        "WARNING",
                        "Meals Policy",
                        f"Gratuity of {invoice.tip_amount} ({tip_pct:.1f}% of subtotal) exceeds "
                        "25% ceiling; excess above 20% is deducted (Section 5.2 / Section 8).",
                        deduction=excess_tip,
                        clause_ref="Section 5.2 (Gratuity > 25%)",
                    )
                elif tip_pct > Decimal("20.00") and not context.vp_preapproval:
                    add_finding(
                        "GRATUITY_20_TO_25_PCT",
                        "WARNING",
                        "Meals Policy",
                        f"Gratuity of {invoice.tip_amount} ({tip_pct:.1f}%) exceeds 20%; "
                        "requires written justification / VP review (Section 5.2).",
                    )

            # Per-attendee / daily meal caps in USD
            if invoice.currency == "USD":
                guests = max(1, context.attendee_count)
                if context.meal_type == "Individual Overnight":
                    cap = Decimal("125.00")
                    if invoice.total > cap:
                        excess = invoice.total - cap
                        cap_overage_total += excess
                        add_finding(
                            "INDIVIDUAL_MEAL_OVER_CAP",
                            "WARNING",
                            "Meals Policy",
                            f"Individual meal total (${invoice.total}) exceeds $125.00/day "
                            "limit inclusive of tax & tip (Section 5.1).",
                            deduction=excess,
                            clause_ref="Section 5.1 ($125/day Cap)",
                        )
                elif context.meal_type in {"Client Entertainment", "Executive QBR"}:
                    if not context.attendee_details or len(context.attendee_details.strip()) < 5:
                        add_finding(
                            "MISSING_ATTENDEE_SUBSTANTIATION",
                            "WARNING",
                            "Meals Policy",
                            "Client meal requires IRS Section 274 substantiation: exact guest "
                            "names, titles, and companies (Section 5.2).",
                        )
                    if context.meal_type == "Client Entertainment":
                        base_for_cap = (
                            invoice.subtotal if invoice.subtotal is not None else invoice.total
                        )
                        allowed = Decimal("100.00") * guests
                        if base_for_cap > allowed and not context.vp_preapproval:
                            excess = base_for_cap - allowed
                            cap_overage_total += excess
                            add_finding(
                                "CLIENT_MEAL_OVER_CAP",
                                "WARNING",
                                "Meals Policy",
                                f"Client meal pre-tax/tip spend (${base_for_cap} for {guests} "
                                f"attendees) exceeds $100.00/attendee cap (Section 5.2).",
                                deduction=excess,
                                clause_ref="Section 5.2 ($100/guest Cap)",
                            )
                    else:  # Executive QBR
                        allowed = Decimal("135.00") * guests
                        if invoice.total > Decimal("450.00") and not context.vp_preapproval:
                            add_finding(
                                "QBR_OVER_450_VP_GATE",
                                "WARNING",
                                "Meals Policy",
                                f"Executive QBR bill (${invoice.total}) exceeds $450.00 total "
                                "threshold requiring VP pre-approval (Section 5.2).",
                            )
                        if invoice.total > allowed and not context.vp_preapproval:
                            excess = invoice.total - allowed
                            cap_overage_total += excess
                            add_finding(
                                "QBR_MEAL_OVER_135_GUEST",
                                "WARNING",
                                "Meals Policy",
                                f"Executive QBR total (${invoice.total} for {guests} attendees) "
                                "exceeds $135.00/attendee all-in cap (Section 5.2).",
                                deduction=excess,
                                clause_ref="Section 5.2 ($135/guest QBR Cap)",
                            )
                elif context.meal_type == "Internal Team":
                    allowed = Decimal("55.00") * guests
                    if invoice.total > allowed or not context.vp_preapproval:
                        add_finding(
                            "INTERNAL_TEAM_MEAL_REVIEW",
                            "WARNING",
                            "Meals Policy",
                            "Internal team meals require approved milestone/offsite and Director "
                            "approval ($30/person lunch, $55/person dinner; Section 5.3).",
                        )

        elif cat == "Airfare / Travel":
            if context.cabin_class == "First" and not context.vp_preapproval:
                add_finding(
                    "FIRST_CLASS_PROHIBITED",
                    "CRITICAL",
                    "Airfare Policy",
                    "First Class / Private Aviation is strictly prohibited without CEO written "
                    "approval (Section 3.1).",
                )
            elif context.flight_type == "Domestic" and context.cabin_class != "Economy":
                add_finding(
                    "DOMESTIC_NON_ECONOMY",
                    "CRITICAL",
                    "Airfare Policy",
                    f"Domestic flight booked in {context.cabin_class}; Economy Class is mandatory "
                    "for all domestic travel regardless of title (Section 3.1).",
                )
            elif (
                context.flight_type == "International"
                and context.flight_duration_hours < 6
                and context.cabin_class != "Economy"
            ):
                add_finding(
                    "SHORT_INTL_NON_ECONOMY",
                    "WARNING",
                    "Airfare Policy",
                    "International flights under 6 hours require Economy Class (Section 3.1).",
                )

            if (
                invoice.currency == "USD"
                and context.flight_type == "Domestic"
                and invoice.total > Decimal("750.00")
                and not context.vp_preapproval
            ):
                add_finding(
                    "DOMESTIC_AIRFARE_OVER_750",
                    "WARNING",
                    "Airfare Policy",
                    f"Domestic airfare (${invoice.total}) exceeds $750.00 threshold; requires "
                    "Department VP approval and fare quote comparison (Section 2).",
                )

            for item in invoice.line_items:
                if _matches_any(item, {"lounge"}, ("lounge", "club pass", "day pass")):
                    non_reimb_total += item.amount
                    add_finding(
                        "AIRPORT_LOUNGE_EXCLUDED",
                        "WARNING",
                        "Airfare Policy",
                        f"Airport lounge day pass ({item.amount}) is "
                        "non-reimbursable (Section 3.2).",
                        deduction=item.amount,
                        clause_ref="Section 3.2 (Lounge Exclusion)",
                    )
                elif _matches_any(item, {"baggage"}, ("baggage", "checked bag", "luggage")):
                    if context.nights < 3:
                        non_reimb_total += item.amount
                        add_finding(
                            "BAGGAGE_UNDER_3_NIGHTS",
                            "WARNING",
                            "Airfare Policy",
                            f"Checked baggage ({item.amount}) requires a trip of 3+ nights "
                            "(Section 3.2).",
                            deduction=item.amount,
                            clause_ref="Section 3.2 (Checked Baggage)",
                        )

        elif cat == "Ground Transport / Car Rental":
            for item in invoice.line_items:
                if _matches_any(
                    item, {"insurance_cdw"}, ("cdw", "ldw", "collision damage", "insurance")
                ):
                    non_reimb_total += item.amount
                    add_finding(
                        "CAR_RENTAL_CDW_EXCLUDED",
                        "WARNING",
                        "Ground Transport Policy",
                        f"Optional rental agency CDW/LDW insurance ({item.amount}) is "
                        "non-reimbursable; covered by Corporate Card (Section 6).",
                        deduction=item.amount,
                        clause_ref="Section 6 (Redundant CDW/LDW)",
                    )
                elif _matches_any(
                    item, {"fuel"}, ("refuel", "fuel service", "fuel penalty", "gallon")
                ):
                    if item.amount > 0 and context.transport_mode == "Car Rental":
                        non_reimb_total += item.amount
                        add_finding(
                            "CAR_RENTAL_REFUEL_PENALTY",
                            "WARNING",
                            "Ground Transport Policy",
                            f"Rental agency fuel charge ({item.amount}) rejected under "
                            "Full-to-Full Fuel Mandate (Section 6).",
                            deduction=item.amount,
                            clause_ref="Section 6 (Full-to-Full Fuel Mandate)",
                        )
                elif _matches_any(
                    item, {"fine"}, ("parking fine", "speeding", "citation", "traffic")
                ):
                    non_reimb_total += item.amount
                    add_finding(
                        "TRAFFIC_PARKING_FINE",
                        "CRITICAL",
                        "Ground Transport Policy",
                        f"Traffic/parking citation ({item.amount}) is a "
                        "personal liability (Section 6).",
                        deduction=item.amount,
                        clause_ref="Section 6 (Traffic/Parking Fines)",
                    )
                elif _matches_any(
                    item, {"ride_hail"}, ("uber black", "lyft lux", "limousine", "black car")
                ):
                    if not context.vip_client_transport:
                        add_finding(
                            "LUXURY_RIDE_HAIL",
                            "WARNING",
                            "Ground Transport Policy",
                            f"Luxury ride-hail ('{item.description}') is prohibited unless "
                            "transporting VIP clients (Section 6).",
                        )

            if context.transport_mode == "Car Rental":
                if "TC-84920" not in (invoice.corporate_rate_code or "").upper():
                    add_finding(
                        "CAR_RENTAL_CORP_ID_MISSING",
                        "WARNING",
                        "Ground Transport Policy",
                        "Mandatory TechCorp Corporate Car Rental ID (TC-84920) not detected on "
                        "rental agreement (Section 6).",
                    )
                if invoice.currency == "USD":
                    rental_lines = [
                        li.amount
                        for li in invoice.line_items
                        if _matches_any(
                            li, {"car_rental"}, ("rental", "daily rate", "sedan", "vehicle")
                        )
                    ]
                    base_rental = sum(rental_lines, Decimal("0")) or (
                        invoice.subtotal if invoice.subtotal is not None else Decimal("0")
                    )
                    max_rental = Decimal("60.00") * context.rental_days
                    if base_rental > max_rental:
                        excess = base_rental - max_rental
                        cap_overage_total += excess
                        add_finding(
                            "CAR_RENTAL_RATE_OVER_60",
                            "WARNING",
                            "Ground Transport Policy",
                            f"Base car rental (${base_rental} over {context.rental_days} day(s)) "
                            "exceeds $60.00/day rate cap (Section 6).",
                            deduction=excess,
                            clause_ref="Section 6 ($60/day Rental Cap)",
                        )

        elif cat == "Conferences & Training":
            if invoice.currency == "USD" and invoice.total > Decimal("1000.00"):
                if not effective_po or not PO_NUMBER_REGEX.match(effective_po):
                    add_finding(
                        "CONFERENCE_MISSING_PO",
                        "CRITICAL",
                        "Conferences Policy",
                        f"Conference/training invoice (${invoice.total}) exceeds $1,000.00 "
                        "Purchase Order gate without valid PO "
                        "(Format: PO-YYYY-TC-NNNN; Section 7.1).",
                    )
            for item in invoice.line_items:
                if _matches_any(item, {"vip_gala"}, ("vip gala", "spouse", "companion", "golf")):
                    non_reimb_total += item.amount
                    add_finding(
                        "CONFERENCE_EXCLUDED_GALA_SPOUSE",
                        "WARNING",
                        "Conferences Policy",
                        f"Excluded VIP gala / spouse pass ('{item.description}': {item.amount}) "
                        "per Section 7.1.",
                        deduction=item.amount,
                        clause_ref="Section 7.1 (VIP Gala / Spouse Exclusion)",
                    )

        elif cat == "SaaS / Cloud / IT":
            if (
                invoice.currency == "USD"
                and invoice.total > Decimal("250.00")
                and not context.is_new_hire_ergonomic
            ):
                if not effective_po or not context.infosec_approved:
                    add_finding(
                        "SAAS_OVER_250_GATE",
                        "CRITICAL",
                        "SaaS / IT Policy",
                        f"SaaS/Cloud spend (${invoice.total}) exceeds $250.00/month cap without "
                        "both formal Purchase Order and IT InfoSec Sign-Off (Section 7.2).",
                    )
            for item in invoice.line_items:
                if _matches_any(
                    item, {"hardware"}, ("laptop", "macbook", "thinkpad", "iphone", "smartphone")
                ):
                    non_reimb_total += item.amount
                    add_finding(
                        "PROHIBITED_LAPTOP_PHONE_EXPENSE",
                        "CRITICAL",
                        "SaaS / IT Policy",
                        f"Hardware item '{item.description}' ({item.amount}) cannot be expensed; "
                        "laptops and phones must be requisitioned via "
                        "IT Asset Management (Section 7.2).",
                        deduction=item.amount,
                        clause_ref="Section 7.2 (IT Asset Requisition Rule)",
                    )

        elif cat == "Client Gifts":
            if context.government_official_recipient:
                non_reimb_total += invoice.total
                add_finding(
                    "FCPA_GOVT_OFFICIAL_GIFT",
                    "CRITICAL",
                    "FCPA / Gifts Policy",
                    "Gifts or entertainment for domestic/foreign government officials are "
                    "strictly prohibited without prior written Legal "
                    "Compliance clearance (Section 7.3).",
                    deduction=invoice.total,
                    clause_ref="Section 7.3 (FCPA Anti-Bribery)",
                )
            for item in invoice.line_items:
                if _matches_any(item, {"gift_card"}, GIFT_CARD_KEYWORDS):
                    non_reimb_total += item.amount
                    add_finding(
                        "PROHIBITED_GIFT_CARD",
                        "CRITICAL",
                        "FCPA / Gifts Policy",
                        f"Gift card / cash equivalent ('{item.description}': {item.amount}) is "
                        "strictly prohibited under IRS & FCPA controls (Section 7.3).",
                        deduction=item.amount,
                        clause_ref="Section 7.3 (Gift Card Prohibition)",
                    )
            if invoice.currency == "USD" and not context.government_official_recipient:
                recipients = max(1, context.attendee_count)
                max_gift = Decimal("100.00") * recipients
                remaining_after_non_reimb = max(Decimal("0"), invoice.total - non_reimb_total)
                if remaining_after_non_reimb > max_gift:
                    excess = remaining_after_non_reimb - max_gift
                    cap_overage_total += excess
                    add_finding(
                        "CLIENT_GIFT_OVER_100",
                        "WARNING",
                        "FCPA / Gifts Policy",
                        f"Client gift spend (${remaining_after_non_reimb} across {recipients} "
                        "recipient(s)) exceeds $100.00/recipient annual cap (Section 7.3).",
                        deduction=excess,
                        clause_ref="Section 7.3 ($100/recipient Gift Cap)",
                    )

    # 5. Compute Net Eligible Reimbursable Breakdown
    claimed = (
        context.claimed_amount
        if (context and context.claimed_amount is not None)
        else invoice.total
    )
    base_gross = min(invoice.total, claimed) if claimed < invoice.total else invoice.total
    total_deductions = min(invoice.total, _money(non_reimb_total + cap_overage_total))
    eligible = max(Decimal("0"), _money(base_gross - total_deductions))

    breakdown = EligibilityBreakdown(
        currency=invoice.currency,
        gross_invoice_amount=_money(invoice.total),
        claimed_amount=_money(claimed),
        non_reimbursable_deductions=_money(non_reimb_total),
        cap_overage_deductions=_money(cap_overage_total),
        total_deductions=total_deductions,
        eligible_reimbursable_amount=eligible,
        deduction_items=deductions,
    )

    codes = {f.code for f in findings}

    def _rule_status(fail_codes: set[str], warn_codes: set[str] | None = None) -> str:
        if codes & fail_codes:
            return "fail"
        if warn_codes and (codes & warn_codes):
            return "warn"
        return "pass"

    checks: list[ValidationCheck] = [
        ValidationCheck(
            rule="required_fields",
            status=_rule_status(
                {"MISSING_VENDOR", "MISSING_INVOICE_NUM"},
                {"UNITEMIZED_RECEIPT", "VAGUE_BUSINESS_PURPOSE"},
            ),  # type: ignore[arg-type]
            detail=(
                f"Vendor '{invoice.vendor_name or 'Missing'}', "
                f"Invoice '{invoice.invoice_number or 'Missing'}'"
            ),
        ),
        ValidationCheck(
            rule="line_items_sum",
            status=_rule_status(set(), {"LINE_ITEM_MATH_MISMATCH", "SUBTOTAL_LINE_MISMATCH"}),  # type: ignore[arg-type]
            detail=f"{len(invoice.line_items)} line item(s) reconciled against subtotal",
        ),
        ValidationCheck(
            rule="gst_and_total_math",
            status=_rule_status(
                {"TOTAL_ARITHMETIC_MISMATCH", "MIXED_CGST_IGST"},
                {"CGST_SGST_ASYMMETRY"},
            ),  # type: ignore[arg-type]
            detail=(
                f"Subtotal {invoice.subtotal or 'N/A'} + taxes/tip = "
                f"{invoice.total} {invoice.currency}"
            ),
        ),
        ValidationCheck(
            rule="gstin_or_tax_id_format",
            status=(
                _rule_status({"INVALID_GSTIN"}, {"INVALID_TAX_ID"})  # type: ignore[arg-type]
                if (invoice.gstin or invoice.tax_id)
                else "n/a"
            ),
            detail=invoice.gstin or invoice.tax_id or "No GSTIN/EIN printed on receipt",
        ),
        ValidationCheck(
            rule="gstin_registry",
            status=(
                "fail"
                if "INACTIVE_GSTIN_REGISTRY" in codes or "INVALID_GSTIN" in codes
                else (
                    "warn"
                    if (
                        "GSTIN_VENDOR_NAME_MISMATCH" in codes
                        or (gstin_info is not None and not gstin_info["in_registry"])
                    )
                    else ("pass" if gstin_info is not None else "n/a")
                )
            ),
            detail=(
                f"{gstin_info['status']}: {gstin_info.get('legal_name') or 'Unlisted'} "
                f"(State {gstin_info.get('state_code')})"
                if gstin_info
                else "Non-GST jurisdiction / US EIN receipt"
            ),
        ),
        ValidationCheck(
            rule="date_and_trip_window",
            status=_rule_status(
                {"FUTURE_INVOICE_DATE", "FORFEITED_OVER_60_DAYS"},
                {"LATE_SUBMISSION_31_60_DAYS", "OUTSIDE_TRIP_WINDOW"},
            ),  # type: ignore[arg-type]
            detail=f"Invoice date: {invoice.invoice_date or 'Unspecified'}",
        ),
        ValidationCheck(
            rule="claimed_eq_total",
            status=_rule_status({"CLAIMED_EXCEEDS_INVOICE"}),  # type: ignore[arg-type]
            detail=(
                f"Claimed {_money(claimed)} vs Receipt {_money(invoice.total)} {invoice.currency}"
            ),
        ),
        ValidationCheck(
            rule="policy_caps_and_exclusions",
            status="warn" if total_deductions > 0 else "pass",
            detail=(
                f"Deductions: {total_deductions} {invoice.currency} "
                f"(Net Eligible: {eligible} {invoice.currency})"
            ),
        ),
    ]

    issue_strings = [f.message for f in findings if f.severity in {"CRITICAL", "WARNING"}]
    return issue_strings, findings, breakdown, checks, gstin_info


def validate_claim_financials(
    invoice: BillExtraction,
    context: ClaimSubmissionContext | None = None,
    db_path: str | Path | None = None,
) -> tuple[list[str], list[ValidationFinding], EligibilityBreakdown]:
    """Execute full deterministic audit across arithmetic, taxes, dates, cards, and caps."""
    issues, findings, breakdown, _, _ = evaluate_validation_checklist(
        invoice=invoice,
        context=context,
        db_path=db_path,
    )
    return issues, findings, breakdown


def validate_invoice(invoice: BillExtraction) -> list[str]:
    """Backward-compatible invoice-only validation returning issue messages."""
    issues, _, _ = validate_claim_financials(invoice=invoice, context=None)
    return issues
