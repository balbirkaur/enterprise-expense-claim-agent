
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from expense_claim_agent.graph.nodes import (
    audit_summary_node,
    claim_routing_node,
    duplicate_detection_node,
    extract_invoice_node,
    finalize_claim_node,
    financial_validation_node,
    human_review_node,
    policy_evaluation_node,
    validate_claim_input_node,
)
from expense_claim_agent.graph.state import ClaimState


def review_required(state: ClaimState) -> str:
    if state["routing_result"]["status"] == "HUMAN_REVIEW":
        return "human_review"

    return "finalize"


def build_claim_workflow():

    graph = StateGraph(ClaimState)

    graph.add_node("validate_claim_input", validate_claim_input_node)
    graph.add_node("extract_invoice", extract_invoice_node)
    graph.add_node("financial_validation", financial_validation_node)
    graph.add_node("duplicate_detection", duplicate_detection_node)
    graph.add_node("policy_evaluation", policy_evaluation_node)
    graph.add_node("claim_routing", claim_routing_node)
    graph.add_node("audit_summary", audit_summary_node)
    graph.add_node("human_review", human_review_node)
    graph.add_node("finalize", finalize_claim_node)

    graph.add_edge(START, "validate_claim_input")
    graph.add_edge("validate_claim_input", "extract_invoice")
    graph.add_edge("extract_invoice", "financial_validation")
    graph.add_edge("financial_validation", "duplicate_detection")
    graph.add_edge("duplicate_detection", "policy_evaluation")
    graph.add_edge("policy_evaluation", "claim_routing")
    graph.add_edge("claim_routing", "audit_summary")

    graph.add_conditional_edges(
        "audit_summary",
        review_required,
        {
            "human_review": "human_review",
            "finalize": "finalize",
        },
    )

    graph.add_edge("human_review", "finalize")
    graph.add_edge("finalize", END)

    memory = MemorySaver()

    return graph.compile(checkpointer=memory)
