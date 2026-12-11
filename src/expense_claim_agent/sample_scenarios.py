"""Canonical demo scenarios and employee personas shared across Web and Streamlit UIs."""

from __future__ import annotations

from typing import Any

EMPLOYEE_PERSONAS: list[dict[str, str]] = [
    {
        "employee_id": "EMP-1042",
        "employee_name": "Priya Sharma",
        "department": "AI Platform Engineering",
        "employee_title": "Staff ML Engineer",
    },
    {
        "employee_id": "EMP-2089",
        "employee_name": "Marcus Vance",
        "department": "Enterprise Sales",
        "employee_title": "Account Executive",
    },
    {
        "employee_id": "EMP-3110",
        "employee_name": "Elena Rostova",
        "department": "Strategic Partnerships",
        "employee_title": "Director of Partnerships",
    },
    {
        "employee_id": "EMP-4015",
        "employee_name": "Rohan Mehta",
        "department": "Cloud Infrastructure",
        "employee_title": "Senior SRE",
    },
]

SAMPLE_SCENARIOS: dict[str, dict[str, Any]] = {
    "hotel_compliant": {
        "id": "hotel_compliant",
        "title": "Compliant Conference Hotel",
        "subtitle": "Austin Marriott · 2 Nights · CORP-TECH-04",
        "amount_label": "$598.00",
        "expected_outcome": "Auto-Approval",
        "outcome_tone": "success",
        "description": (
            "Tier-2 official summit hotel block at $260/night with verified "
            "CORP-TECH-04 rate code and $0.00 checkout folio balance."
        ),
        "file": "data/invoices/sample_hotel_compliant.pdf",
        "context": {
            "employee_id": "EMP-1042",
            "employee_name": "Priya Sharma",
            "department": "AI Platform Engineering",
            "employee_title": "Staff ML Engineer",
            "expense_category": "Hotel",
            "business_purpose": "Speaker at Global Enterprise AI Summit 2026 — Austin TX",
            "market_tier": 2,
            "nights": 2,
            "conference_hotel_block": True,
        },
    },
    "hotel_minibar": {
        "id": "hotel_minibar",
        "title": "Hotel w/ Mini-Bar, Spa & Over-Cap",
        "subtitle": "Chicago Hilton · 2 Nights · $293 Deductions",
        "amount_label": "$888.16",
        "expected_outcome": "HITL Review ($595.16 Eligible)",
        "outcome_tone": "warning",
        "description": (
            "Exceeds $250/night Tier-2 cap ($295/night) and includes prohibited "
            "mini-bar ($48), spa ($120), and <5-night laundry ($35)."
        ),
        "file": "data/invoices/sample_hotel_flagged_minibar.pdf",
        "context": {
            "employee_id": "EMP-2089",
            "employee_name": "Marcus Vance",
            "department": "Enterprise Sales",
            "employee_title": "Account Executive",
            "expense_category": "Hotel",
            "business_purpose": "Q4 Enterprise Customer Onsite Meetings — Chicago",
            "market_tier": 2,
            "nights": 2,
            "conference_hotel_block": False,
        },
    },
    "client_dinner": {
        "id": "client_dinner",
        "title": "Client Dinner w/ 28% Gratuity",
        "subtitle": "The Capital Grille SF · 3 Attendees",
        "amount_label": "$388.12",
        "expected_outcome": "HITL Tip Deduction",
        "outcome_tone": "warning",
        "description": (
            "Valid IRS Sec. 274 attendee list and permitted wine (<25%), "
            "but 28% tip exceeds the 25% ceiling and auto-deducts excess above 20%."
        ),
        "file": "data/invoices/sample_meals_client_dinner.pdf",
        "context": {
            "employee_id": "EMP-3110",
            "employee_name": "Elena Rostova",
            "department": "Strategic Partnerships",
            "employee_title": "Director of Partnerships",
            "expense_category": "Meals",
            "business_purpose": "Client Dinner — Q4 Enterprise Architecture Review with Acme Corp",
            "meal_type": "Client Entertainment",
            "attendee_count": 3,
            "attendee_details": (
                "Elena Rostova (TechCorp Director), David Chen (Acme VP Eng), Sarah Lin (Acme CTO)"
            ),
        },
    },
    "conference_no_po": {
        "id": "conference_no_po",
        "title": "Conference > $1,000 Missing PO",
        "subtitle": "KubeCon + CloudNativeCon · VIP Gala Add-on",
        "amount_label": "$1,600.00",
        "expected_outcome": "PO Hold + $250 Gala Excluded",
        "outcome_tone": "danger",
        "description": (
            "Exceeds the $1,000 Purchase Order gate without a PO-YYYY-TC-NNNN "
            "reference and includes a prohibited $250 VIP Gala ticket."
        ),
        "file": "data/invoices/sample_conference_no_po.pdf",
        "context": {
            "employee_id": "EMP-4015",
            "employee_name": "Rohan Mehta",
            "department": "Cloud Infrastructure",
            "employee_title": "Senior SRE",
            "expense_category": "Conferences & Training",
            "business_purpose": "KubeCon + CloudNativeCon 2026 Full Delegate Registration",
            "purchase_order_number": None,
        },
    },
}
