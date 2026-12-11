import json
from types import SimpleNamespace

import expense_claim_agent.services.policy_evaluator as policy_evaluator
from expense_claim_agent.models.invoice import BillExtraction

POLICY_TEXT = """\
4. Hotel & Lodging Standards
Tier 1 (High-Cost Global) maximum nightly base rate $325.00 / night
4.1 Hotel Folio Line-Item Adjudication Rules
Employees must submit the final checkout Guest Folio.
"""


def make_invoice(**overrides):
    values = {
        "vendor_name": "Example Hotel",
        "invoice_number": "INV-100",
        "line_items": [
            {
                "description": f"Room Charge - {index}",
                "quantity": "1",
                "unit_price": "249.00",
                "amount": "249.00",
            }
            for index in range(1, 4)
        ]
        + [{"description": "Other lodging charge", "amount": "174.02"}],
        "subtotal": "921.02",
        "taxes_fees_total": "92.11",
        "total": "1013.13",
        "balance_due": None,
        "currency": "USD",
        "overall_confidence": 0.95,
    }
    values.update(overrides)
    return BillExtraction(**values)


def configure_policy_evaluation(monkeypatch, response_data):
    document = SimpleNamespace(
        page_content=POLICY_TEXT,
        metadata={
            "clause": "50.00",
            "clause_refs": "4,4.1",
            "page": 4,
            "source": "expense_policy.pdf",
        },
    )
    monkeypatch.setattr(
        policy_evaluator,
        "retrieve_policy_clauses",
        lambda query: [document],
    )

    class FakeModels:
        def generate_content(self, **kwargs):
            return SimpleNamespace(text=json.dumps(response_data))

    monkeypatch.setattr(
        policy_evaluator,
        "client",
        SimpleNamespace(models=FakeModels()),
    )
    monkeypatch.setattr(
        policy_evaluator,
        "settings",
        SimpleNamespace(gemini_model="test-model"),
    )


def test_policy_eval_separates_claim_gaps_and_rejects_bad_citations(
    monkeypatch,
):
    configure_policy_evaluation(
        monkeypatch,
        {
            "compliant": False,
            "policy_evidence_sufficient": True,
            "policy_evidence_reason": "Tier cap found in policy.",
            "policy_flags": [
                {
                    "clause": "50.00",
                    "page": 4,
                    "rule": "Nightly room rate exceeds limit.",
                    "observed": "$249 per night",
                    "excess_amount": "1.00",
                    "severity": "high",
                }
            ],
            "citations": ["50.00", "0.00"],
        },
    )

    assessment = policy_evaluator.evaluate_policy(
        invoice=make_invoice(),
        market_tier=1,
        nights=1,
    )

    assert assessment.compliant is True
    assert assessment.policy_evidence_sufficient is True
    assert assessment.claim_evidence_sufficient is False
    assert assessment.citations == []
    assert assessment.policy_flags == []
    assert any("unsupported policy clause" in issue
               for issue in assessment.citation_issues)
    assert any("3 room-charge entries" in issue
               for issue in assessment.claim_evidence_issues)
    assert any("Balance due is missing" in issue
               for issue in assessment.claim_evidence_issues)


def test_policy_eval_flags_only_an_explicit_rate_over_the_retrieved_cap(
    monkeypatch,
):
    configure_policy_evaluation(
        monkeypatch,
        {
            "compliant": True,
            "policy_evidence_sufficient": True,
            "policy_evidence_reason": "Tier cap found in policy.",
            "policy_flags": [],
            "citations": ["4"],
        },
    )
    invoice = make_invoice(
        line_items=[
            {
                "description": "Room Charge",
                "quantity": "1",
                "unit_price": "350.00",
                "amount": "350.00",
            }
        ],
        subtotal="350.00",
        taxes_fees_total="0",
        total="350.00",
        balance_due="0",
    )

    assessment = policy_evaluator.evaluate_policy(
        invoice=invoice,
        market_tier=1,
        nights=1,
    )

    assert assessment.compliant is False
    assert len(assessment.policy_flags) == 1
    assert assessment.policy_flags[0].clause == "4"
    assert assessment.policy_flags[0].excess_amount == 25
