
from langgraph.types import Command
from expense_claim_agent.graph.workflow import build_claim_workflow

# Rebuild the workflow
workflow = build_claim_workflow()

# Use the SAME thread_id as the paused workflow
config = {
    "configurable": {
        "thread_id": "claim-001"
    }
}

# Resume with the reviewer's decision
review_result = {
    "decision": "APPROVED",
    "comments": "Reviewed invoice and supporting documents."
}

result = workflow.invoke(
    Command(resume=review_result),
    config=config,
)

print("Final status:", result["final_status"])
