
from expense_claim_agent.graph.workflow import build_claim_workflow


workflow = build_claim_workflow()

initial_state = {
    "invoice_path": "data/invoices/sample_hotel_invoice.pdf",
    "market_tier": 2,
    "nights": 2,
    "conference_hotel_block": False,
    "existing_invoices": [],
}

config = {
    "configurable": {
        "thread_id": "claim-001"
    }
}

result = workflow.invoke(initial_state, config=config)

print("\nFINAL STATUS:")
print(result["final_status"])

print("\nAUDIT SUMMARY:")
print(result["audit_summary"])
