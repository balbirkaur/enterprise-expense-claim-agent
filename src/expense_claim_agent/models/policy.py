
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
    policy_evidence_sufficient: bool
    policy_evidence_reason: str
    policy_flags: list[PolicyFlag] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    claim_evidence_sufficient: bool = True
    claim_evidence_issues: list[str] = Field(default_factory=list)
    citation_issues: list[str] = Field(default_factory=list)
