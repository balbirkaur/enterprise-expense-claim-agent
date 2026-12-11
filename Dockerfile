
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TOKENIZERS_PARALLELISM=false \
    OMP_NUM_THREADS=2 \
    MKL_NUM_THREADS=2

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src ./src
COPY data/policies ./data/policies

RUN python -m pip install --upgrade pip \
    && python -m pip install .

# Create application user and writable directories.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data/uploads \
    /app/data/chroma \
    /app/data/invoices \
    /app/reports \
    && chown -R appuser:appuser /app

ENV DATA_DIR=/app/data
ENV INVOICE_DIR=/app/data/invoices

USER appuser

# Generate synthetic sample invoices as the application user.
RUN python -m expense_claim_agent.sample_invoices

EXPOSE 8000 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 \
    CMD curl --fail --silent http://127.0.0.1:8000/api/v1/health || exit 1

CMD ["sh", "-c", "uvicorn expense_claim_agent.api.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
