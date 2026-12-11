"""Thread-safe, lazy-loaded policy clause retrieval over ChromaDB (zero eager PyTorch footprint)."""

from __future__ import annotations

import os
import sqlite3
import threading
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from expense_claim_agent.config import settings  # noqa: E402
from expense_claim_agent.models.claim import ClaimSubmissionContext  # noqa: E402
from expense_claim_agent.observability import get_logger  # noqa: E402
from expense_claim_agent.services.policy_ingestion import (  # noqa: E402
    COLLECTION_NAME,
    POLICY_DIR,
    get_vector_directory,
    ingest_policies,
)

logger = get_logger("services.policy_retriever")

_INIT_LOCK = threading.Lock()
_CACHED_EMBEDDINGS: dict[str, Any] = {}
_CACHED_VECTOR_STORE: Any = None

CATEGORY_QUERY_TEMPLATES: dict[str, str] = {
    "Hotel": (
        "Section 4 Hotel & Lodging Standards. Market tier maximum nightly rate ($325/$250/$195). "
        "Conference hotel block allowance $265 CORP-TECH-04. Section 4.1 Hotel folio line-item "
        "adjudication rules: internet $20, room service meal caps, laundry 5 nights, mini-bar "
        "alcohol movies spa gym non-reimbursable. Zero-balance checkout folio $0.00 Balance Due."
    ),
    "Meals": (
        "Section 5 Business Meals, Team Dining & Client Entertainment. Individual overnight travel "
        "meals $125/day ($25 breakfast, $35 lunch, $65 dinner). Client entertainment $100/attendee "
        "standard, $135/attendee Executive QBR ($450 VP gate). Alcohol policy 25% limit. Gratuity "
        "15-20% standard, >20-25% justification, >25% deducted. IRS Section 274 attendee names. "
        "Section 5.3 Internal team meals $30/$55."
    ),
    "Airfare / Travel": (
        "Section 3 Air, Rail & Intercity Transportation. Domestic airfare $750 threshold Economy "
        "mandatory 14 days advance. International flights 6 hours Premium Economy Business VP. "
        "First Class prohibited CEO. Section 3.2 Checked baggage $35/$60 3 nights, seat selection "
        "$50, Wi-Fi $25, airport lounge non-reimbursable, 13-digit e-ticket PNR."
    ),
    "Ground Transport / Car Rental": (
        "Section 6 Ground Transportation, Car Rentals & Mileage. Ride-hail UberX standard vs Uber "
        "Black prohibited VIP. Car rental $60/day base rate cap Full-Size Sedan, Corporate ID "
        "TC-84920, decline CDW/LDW insurance, Full-to-Full fuel mandate, tolls, $0.70/mile IRS "
        "mileage, traffic parking fines excluded."
    ),
    "Conferences & Training": (
        "Section 7.1 Conferences, Summits & Professional Development. Purchase Order gate >$1,000 "
        "PO-YYYY-TC-NNNN. Full-access delegate pass, 10% corporate group discount, VIP galas and "
        "spouse tickets excluded, meal overlap, technical certifications, memberships $350."
    ),
    "SaaS / Cloud / IT": (
        "Section 7.2 IT Equipment, SaaS Subscriptions, Telecom & Home Office. SaaS & Cloud "
        "$250/month cap, Purchase Order and IT InfoSec review. Home office ergonomic stipend $500 "
        "new hires, peripherals $100, laptops and phones prohibited via expense. Telecom $65/$100."
    ),
    "Client Gifts": (
        "Section 7.3 Client Gifts, Anti-Bribery (FCPA) & International Travel. External client "
        "gifts $100 per recipient per year. Gift cards and cash equivalents strictly prohibited. "
        "Government officials FCPA Legal Compliance clearance. Section 8 Exclusions."
    ),
    "Other": (
        "Section 1.1 Core Compliance Requirements: explicit business purpose, 30-day submission "
        "window, 60-day forfeiture, itemized tax receipt standard. Section 2 Authorization "
        "Matrix. Section 8 Non-Reimbursable Exclusions & Section 9 Master Compliance Reference."
    ),
}


def get_embeddings(model_name: str | None = None) -> Any:
    """Thread-safely lazy-load HuggingFace embeddings on first RAG query."""
    resolved = model_name or settings.embedding_model
    if resolved in _CACHED_EMBEDDINGS:
        return _CACHED_EMBEDDINGS[resolved]

    with _INIT_LOCK:
        if resolved in _CACHED_EMBEDDINGS:
            return _CACHED_EMBEDDINGS[resolved]

        try:
            import torch

            torch.set_num_threads(2)
        except Exception:
            pass

        from langchain_huggingface import HuggingFaceEmbeddings

        logger.info(f"Loading cached HuggingFaceEmbeddings ({resolved})")
        try:
            emb = HuggingFaceEmbeddings(
                model_name=resolved,
                model_kwargs={"local_files_only": True},
            )
        except Exception:
            emb = HuggingFaceEmbeddings(model_name=resolved)

        _CACHED_EMBEDDINGS[resolved] = emb
        return emb


def get_vector_store() -> Any:
    """Return singleton Chroma vector store, auto-ingesting policy PDFs if empty."""
    global _CACHED_VECTOR_STORE
    if _CACHED_VECTOR_STORE is not None:
        return _CACHED_VECTOR_STORE

    with _INIT_LOCK:
        if _CACHED_VECTOR_STORE is not None:
            return _CACHED_VECTOR_STORE

        from langchain_chroma import Chroma

        embeddings = get_embeddings(settings.embedding_model)
        vector_dir = get_vector_directory()
        vector_dir.mkdir(parents=True, exist_ok=True)

        store = Chroma(
            collection_name=COLLECTION_NAME,
            embedding_function=embeddings,
            persist_directory=str(vector_dir),
        )

        try:
            count = store._collection.count()
        except Exception:
            count = 0

        if count == 0 and any(POLICY_DIR.glob("*.pdf")):
            logger.info("Policy vector store empty; bootstrapping policy ingestion.")
            ingest_policies(embeddings=embeddings)
            store = Chroma(
                collection_name=COLLECTION_NAME,
                embedding_function=embeddings,
                persist_directory=str(vector_dir),
            )

        _CACHED_VECTOR_STORE = store
        return store


def get_policy_chunk_count() -> int:
    """Fast, zero-PyTorch chunk count lookup directly from Chroma's SQLite index."""
    sqlite_file = get_vector_directory() / "chroma.sqlite3"
    if not sqlite_file.is_file():
        return 0
    try:
        with sqlite3.connect(str(sqlite_file), timeout=5.0) as conn:
            row = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()
            return int(row[0]) if row else 0
    except Exception:
        return 0


def build_policy_query(
    category: str = "Hotel",
    context: ClaimSubmissionContext | None = None,
    market_tier: int = 2,
    nights: int = 1,
) -> str:
    """Build a targeted multi-clause semantic retrieval query for the given expense category."""
    base = CATEGORY_QUERY_TEMPLATES.get(category, CATEGORY_QUERY_TEMPLATES["Other"])
    governance = (
        "Section 1.1 30-day submission window itemized receipt business purpose. "
        "Section 2 Enterprise Authorization Matrix required approver. "
        "Section 9 Master Compliance Reference."
    )
    if category == "Hotel":
        tier = context.market_tier if context else market_tier
        stay_nights = context.nights if context else nights
        return f"{base} Market tier {tier}, {stay_nights} nights. {governance}"
    if context:
        return (
            f"{base} Category: {context.expense_category}. "
            f"Purpose: {context.business_purpose}. {governance}"
        )
    return f"{base} {governance}"


def retrieve_policy_clauses(query: str, k: int = 5) -> list[Any]:
    """Retrieve top-k relevant policy clauses from ChromaDB."""
    vector_store = get_vector_store()
    retriever = vector_store.as_retriever(search_kwargs={"k": k})
    return retriever.invoke(query)
