"""Enterprise expense claim submission, validation, eligibility, and review models."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ExpenseCategoryType = Literal[
    "Hotel",
    "Meals",
    "Airfare / Travel",
    "Ground Transport / Car Rental",
    "Conferences & Training",
    "SaaS / Cloud / IT",
    "Client Gifts",
    "Other",
]

MealType = Literal[
    "Individual Overnight",
    "Client Entertainment",
    "Executive QBR",
    "Internal Team",
]

ReviewerDecisionType = Literal[
    "APPROVED",
    "APPROVED_ADJUSTED",
    "PENDING_CLARIFICATION",
    "REJECTED",
]


class ClaimSubmissionContext(BaseModel):
    """Rich metadata submitted alongside an employee's expense receipt."""

    model_config = ConfigDict(extra="ignore")

    employee_id: str = Field(default="EMP001", min_length=1)
    employee_name: str = Field(default="Employee", min_length=1)
    department: str = "Engineering"
    employee_title: str = "Senior Engineer"
    expense_category: ExpenseCategoryType = "Hotel"
    business_purpose: str = "Authorized business travel and client engagement"
    claimed_amount: Decimal | None = Field(default=None, ge=0)
    submission_date: date = Field(default_factory=date.today)
    trip_start_date: date | None = None
    trip_end_date: date | None = None

    # Hotel fields
    market_tier: int = Field(default=2, ge=1, le=3)
    nights: int = Field(default=1, ge=1)
    conference_hotel_block: bool = False

    # Meals & Client Entertainment fields
    meal_type: MealType = "Individual Overnight"
    attendee_count: int = Field(default=1, ge=1)
    attendee_details: str | None = None

    # Airfare / Travel fields
    flight_type: Literal["Domestic", "International"] = "Domestic"
    flight_duration_hours: float = Field(default=3.0, ge=0)
    cabin_class: Literal["Economy", "Premium Economy", "Business", "First"] = "Economy"
    advance_booking_days: int = Field(default=14, ge=0)

    # Ground Transport / Car Rental fields
    transport_mode: Literal["Ride-Hail / Transit", "Car Rental", "Personal Mileage"] = (
        "Ride-Hail / Transit"
    )
    rental_days: int = Field(default=1, ge=1)
    mileage_miles: Decimal = Field(default=Decimal("0"), ge=0)
    vip_client_transport: bool = False
    colleagues_count: int = Field(default=1, ge=1)

    # Procurement / Governance overrides
    purchase_order_number: str | None = None
    vp_preapproval: bool = False
    infosec_approved: bool = False
    government_official_recipient: bool = False
    is_new_hire_ergonomic: bool = False


class ValidationFinding(BaseModel):
    """Structured deterministic financial, tax, or compliance rule finding."""

    code: str
    severity: Literal["CRITICAL", "WARNING", "INFO"]
    category: str
    message: str
    deduction_amount: Decimal = Field(default=Decimal("0"), ge=0)


class ValidationCheck(BaseModel):
    """Explicit pass/fail/warn outcome for each deterministic audit rule."""

    rule: str
    status: Literal["pass", "fail", "warn", "n/a"]
    detail: str = ""


class NearDuplicateMatch(BaseModel):
    """Sub-threshold or flagged historical similarity match from SQLite ledger."""

    claim_id: str
    employee_id: str = "unknown"
    score: float
    why: str


class DuplicateCheckReport(BaseModel):
    """Structured duplicate screening output with near-matches and flags."""

    is_duplicate: bool = False
    near_matches: list[NearDuplicateMatch] = Field(default_factory=list)
    dup_flags: list[str] = Field(default_factory=list)


class DeductionLine(BaseModel):
    """Single deduction applied when computing net eligible reimbursement."""

    reason: str
    clause_reference: str
    amount: Decimal = Field(ge=0)


class EligibilityBreakdown(BaseModel):
    """Deterministic calculation of gross vs. net reimbursable amount."""

    currency: str = "USD"
    gross_invoice_amount: Decimal = Field(default=Decimal("0"), ge=0)
    claimed_amount: Decimal = Field(default=Decimal("0"), ge=0)
    non_reimbursable_deductions: Decimal = Field(default=Decimal("0"), ge=0)
    cap_overage_deductions: Decimal = Field(default=Decimal("0"), ge=0)
    total_deductions: Decimal = Field(default=Decimal("0"), ge=0)
    eligible_reimbursable_amount: Decimal = Field(default=Decimal("0"), ge=0)
    deduction_items: list[DeductionLine] = Field(default_factory=list)


class ReviewerDecisionRequest(BaseModel):
    """Payload submitted by a Finance / VP reviewer to resolve a paused claim."""

    reviewer_id: str = Field(min_length=1)
    reviewer_name: str = Field(min_length=1)
    decision: ReviewerDecisionType
    approved_amount: Decimal | None = Field(default=None, ge=0)
    comments: str = Field(default="", max_length=2000)
