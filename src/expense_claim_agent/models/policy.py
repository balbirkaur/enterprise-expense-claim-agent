
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class PolicyFlag(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause: str
    page: int
    rule: str
    observed: str
    excess_amount: Decimal | None = None
    severity: str


class PolicyAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    compliant: bool
    evidence_sufficient: bool
    evidence_reason: str
    policy_flags: list[PolicyFlag] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
