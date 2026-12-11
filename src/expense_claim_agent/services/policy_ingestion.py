
import re
from pathlib import Path

from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_chroma import Chroma

from expense_claim_agent.config import settings


BASE_DIR = Path(__file__).resolve().parents[3]
POLICY_DIR = BASE_DIR / "data" / "policies"
VECTOR_DIR = BASE_DIR / "data" / "chroma"

COLLECTION_NAME = "expense_policies"


def ingest_policies() -> int:
    pdf_files = list(POLICY_DIR.glob("*.pdf"))

    if not pdf_files:
        raise FileNotFoundError(
            f"No policy PDFs found in {POLICY_DIR}"
        )

    documents = []

    for pdf_file in pdf_files:
        pages = PyPDFLoader(str(pdf_file)).load()

        for page in pages:
            page.metadata["page"] = (
                page.metadata.get("page", 0) + 1
            )
            page.metadata["source"] = pdf_file.name

            match = re.search(
            r"^\s*(?:clause|section)?\s*(\d+(?:\.\d+)+)\s+\S",
            page.page_content,
            re.IGNORECASE | re.MULTILINE,
            )

            page.metadata["clause"] = (
                match.group(1) if match else "Not identified"
            )

        documents.extend(pages)

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=2000,
        chunk_overlap=300,
    )

    chunks = splitter.split_documents(documents)

    embeddings = HuggingFaceEmbeddings(
        model_name=settings.embedding_model
    )

    vector_store = Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(VECTOR_DIR),
    )

    vector_store.add_documents(chunks)

    return len(chunks)
