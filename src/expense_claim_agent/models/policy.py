"""Pydantic models for RAG policy compliance evaluation."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PolicyFlag(BaseModel):
    """Individual policy violation or ambiguity flagged during evaluation."""

    model_config = ConfigDict(extra="forbid")

    clause: str
    page: int
    rule: str
    observed: str
    excess_amount: Decimal | None = None
    severity: str


class PolicyAssessment(BaseModel):
    """Structured policy compliance evaluation grounded in retrieved clauses."""

    model_config = ConfigDict(extra="forbid")

    compliant: bool
    evidence_sufficient: bool
    evidence_reason: str
    policy_flags: list[PolicyFlag] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    required_approver: str = "Direct Manager"
    deductible_amount: Decimal = Field(default=Decimal("0"), ge=0)
    recommended_eligible_amount: Decimal | None = Field(default=None, ge=0)

    @field_validator("deductible_amount", mode="before")
    @classmethod
    def normalize_deductible(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and value.strip().casefold() in {"", "null"}):
            return Decimal("0")
        return value
