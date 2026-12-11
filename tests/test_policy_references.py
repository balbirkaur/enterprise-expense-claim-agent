from expense_claim_agent.services.policy_references import (
    clause_reference_at,
    extract_clause_references,
)


def test_extraction_ignores_amounts_and_numbered_prose():
    policy_text = """\
4. Hotel & Lodging Standards
Tier 1 maximum nightly rate: $325.00 / night
0.00 Balance Due
4.1 Hotel Folio Line-Item Adjudication Rules
1. Identity & Entity Resolution: verifies employee details.
"""

    assert extract_clause_references(policy_text) == ["4", "4.1"]
    assert clause_reference_at(policy_text, policy_text.index("$325")) == "4"
