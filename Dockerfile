FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src ./src
COPY data/policies ./data/policies

RUN pip install --upgrade pip && pip install .

RUN useradd -m -u 10001 appuser && \
    mkdir -p /app/data/uploads /app/data/chroma /app/data/invoices && \
    chown -R appuser:appuser /app

USER appuser

RUN python -m expense_claim_agent.sample_invoices

EXPOSE 8000 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -f http://localhost:8000/api/v1/health || exit 1

CMD ["uvicorn", "expense_claim_agent.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
