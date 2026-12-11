
from expense_claim_agent.services.audit_summary import generate_audit_summary
from expense_claim_agent.services.claim_router import route_claim
from expense_claim_agent.services.duplicate_detector import detect_duplicate
from expense_claim_agent.services.financial_validator import validate_invoice
from expense_claim_agent.services.invoice_extractor import extract_invoice
from expense_claim_agent.services.policy_evaluator import evaluate_policy


def validate_claim_input_node(state):
    market_tier = state["market_tier"]
    if market_tier not in (1, 2, 3):
        raise ValueError("market_tier must be 1, 2, or 3.")

    if state["nights"] < 1:
        raise ValueError("nights must be at least 1.")

    return {}


def extract_invoice_node(state):
    invoice = extract_invoice(state["invoice_path"])
    return {"invoice": invoice}


def financial_validation_node(state):
    issues = validate_invoice(state["invoice"])
    return {"validation_issues": issues}


def duplicate_detection_node(state):
    matches = detect_duplicate(
        state["invoice"],
        state.get("existing_invoices", []),
    )
    return {"duplicate_matches": matches}


def policy_evaluation_node(state):
    assessment = evaluate_policy(
        invoice=state["invoice"],
        market_tier=state["market_tier"],
        nights=state["nights"],
        conference_hotel_block=state.get(
            "conference_hotel_block", False
        ),
    )
    return {"policy_assessment": assessment}


def claim_routing_node(state):
    result = route_claim(
        validation_issues=state["validation_issues"],
        duplicate_matches=state["duplicate_matches"],
        overall_confidence=state["invoice"].overall_confidence,
        policy_assessment=state["policy_assessment"],
    )
    return {
        "routing_result": result,
        "final_status": result["status"],
    }


def audit_summary_node(state):
    summary = generate_audit_summary(
        invoice=state["invoice"],
        validation_issues=state["validation_issues"],
        duplicate_matches=state["duplicate_matches"],
        policy_assessment=state["policy_assessment"],
        routing_result=state["routing_result"],
    )
    return {"audit_summary": summary}


def human_review_node(state):
    from langgraph.types import interrupt

    review_result = interrupt({
        "message": "This expense claim requires human review.",
        "routing": state["routing_result"],
        "audit_summary": state["audit_summary"],
    })

    return {
        "reviewer_decision": review_result["decision"],
        "reviewer_comments": review_result.get("comments", ""),
    }


def finalize_claim_node(state):
    routing_status = state["routing_result"]["status"]

    if routing_status == "HUMAN_REVIEW":
        decision = state.get("reviewer_decision", "PENDING")

        if decision == "APPROVED":
            final_status = "APPROVED_BY_REVIEWER"
        elif decision == "REJECTED":
            final_status = "REJECTED_BY_REVIEWER"
        else:
            final_status = "PENDING_REVIEW"

    else:
        final_status = routing_status

    return {"final_status": final_status}
