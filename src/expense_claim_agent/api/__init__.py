"""Production FastAPI backend for Enterprise Expense Intelligence."""

from expense_claim_agent.api.main import app, create_app

__all__ = ["app", "create_app"]
