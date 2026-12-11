
from pathlib import Path

from langchain_chroma import Chroma
from langchain_huggingface import HuggingFaceEmbeddings

from expense_claim_agent.config import settings

BASE_DIR = Path(__file__).resolve().parents[3]
VECTOR_DIR = BASE_DIR / "data" / "chroma"

COLLECTION_NAME = "expense_policies_v2"


def retrieve_policy_clauses(query: str) -> list:
    embeddings = HuggingFaceEmbeddings(
        model_name=settings.embedding_model
    )

    vector_store = Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(VECTOR_DIR),
    )

    retriever = vector_store.as_retriever(
        search_kwargs={"k": 4}
    )

    return retriever.invoke(query)
