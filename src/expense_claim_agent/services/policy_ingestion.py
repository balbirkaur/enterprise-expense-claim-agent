"""Idempotent policy PDF ingestion and clause-aware chunking into ChromaDB."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

from expense_claim_agent.config import settings
from expense_claim_agent.observability import get_logger

logger = get_logger("services.policy_ingestion")

BASE_DIR = Path(__file__).resolve().parents[3]
POLICY_DIR = BASE_DIR / "data" / "policies"
VECTOR_DIR = BASE_DIR / "data" / "chroma"

COLLECTION_NAME = "expense_policies"

SECTION_CLAUSE_REGEX = re.compile(
    r"^\s*(?:clause|section)?\s*(\d+(?:\.\d+)*)\.?\s+[A-Z]",
    re.MULTILINE,
)


def extract_clause_label(text: str) -> str:
    """Identify all section/clause numbers present in a policy text chunk."""
    matches = SECTION_CLAUSE_REGEX.findall(text)
    if not matches:
        return "General Governance"
    seen: list[str] = []
    for m in matches:
        if m not in seen:
            seen.append(m)
    return ", ".join(seen[:3])


def get_vector_directory() -> Path:
    """Resolve configured Chroma persistence directory relative to project root."""
    configured = Path(settings.chroma_persist_directory)
    if configured.is_absolute():
        return configured
    return (BASE_DIR / configured).resolve()


def ingest_policies(embeddings: Any | None = None) -> int:
    """Parse policy PDFs, extract section metadata, and upsert deterministically into Chroma."""
    from langchain_chroma import Chroma
    from langchain_huggingface import HuggingFaceEmbeddings

    pdf_files = sorted(POLICY_DIR.glob("*.pdf"))

    if not pdf_files:
        raise FileNotFoundError(f"No policy PDFs found in {POLICY_DIR}")

    documents: list[Document] = []
    for pdf_file in pdf_files:
        reader = PdfReader(str(pdf_file))
        for page_idx, pdf_page in enumerate(reader.pages, start=1):
            text = pdf_page.extract_text() or ""
            documents.append(
                Document(
                    page_content=text,
                    metadata={
                        "page": page_idx,
                        "source": pdf_file.name,
                        "policy_id": settings.policy_document_id,
                    },
                )
            )

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1400,
        chunk_overlap=250,
        separators=["\n\n", "\n", ". ", " "],
    )

    chunks = splitter.split_documents(documents)
    chunk_ids: list[str] = []
    for idx, chunk in enumerate(chunks):
        chunk.metadata["clause"] = extract_clause_label(chunk.page_content)
        digest_input = (
            f"{chunk.metadata.get('source')}|"
            f"p{chunk.metadata.get('page')}|"
            f"i{idx}|"
            f"{chunk.page_content}"
        )
        chunk_id = hashlib.sha256(digest_input.encode("utf-8")).hexdigest()[:32]
        chunk_ids.append(chunk_id)

    active_embeddings = embeddings or HuggingFaceEmbeddings(model_name=settings.embedding_model)
    vector_dir = get_vector_directory()
    vector_dir.mkdir(parents=True, exist_ok=True)

    vector_store = Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=active_embeddings,
        persist_directory=str(vector_dir),
    )

    try:
        existing = vector_store.get()
        existing_ids = existing.get("ids", [])
        if existing_ids:
            vector_store.delete(ids=existing_ids)
    except Exception as exc:
        logger.debug(f"Skipping collection clear prior to upsert: {exc}")

    vector_store.add_documents(documents=chunks, ids=chunk_ids)
    logger.info(
        f"Indexed {len(chunks)} policy chunks from {len(pdf_files)} PDF(s) into {vector_dir}"
    )
    return len(chunks)
