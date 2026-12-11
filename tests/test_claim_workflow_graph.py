from types import SimpleNamespace

import pytest

from expense_claim_agent.graph import nodes as graph_nodes
from expense_claim_agent.graph.workflow import build_claim_workflow

claim_workflow = build_claim_workflow()


@pytest.mark.parametrize(
    ("market_tier", "nights", "message"),
    [
        (4, 1, "market_tier must be 1, 2, or 3."),
        (1, 0, "nights must be at least 1."),
    ],
)
def test_workflow_rejects_invalid_claim_inputs(market_tier, nights, message):
    with pytest.raises(ValueError, match=message):
        claim_workflow.invoke(
            {
                "invoice_path": "unused.pdf",
                "market_tier": market_tier,
                "nights": nights,
            },
            config={"configurable": {"thread_id": f"invalid-{market_tier}-{nights}"}},
        )


def test_routing_node_publishes_human_review_status(monkeypatch):
    monkeypatch.setattr(
        graph_nodes,
        "route_claim",
        lambda **kwargs: {
            "status": "HUMAN_REVIEW",
            "reason": ["Financial validation requires review."],
        },
    )

    result = graph_nodes.claim_routing_node(
        {
            "validation_issues": ["Unexplained invoice difference."],
            "duplicate_matches": [],
            "invoice": SimpleNamespace(overall_confidence=0.95),
            "policy_assessment": None,
        }
    )

    assert result["final_status"] == "HUMAN_REVIEW"
