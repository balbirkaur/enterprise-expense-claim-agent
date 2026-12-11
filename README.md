# Enterprise Expense Intelligence & Validation Platform

An enterprise-grade AI expense claim adjudication, fraud screening, policy compliance (RAG), and SOX audit platform built with **LangGraph**, **Google Gemini Vision**, **Deterministic Python Financial Controls**, **ChromaDB**, **SQLite**, **FastAPI**, and **Streamlit**.

Audits employee expense submissions against **TechCorp Global Corporate Travel, Procurement & Expense Policy (`POL-FIN-2026-04`, Rev 5.0)** across all corporate spend categories.

---

## 1. Enterprise Capabilities

- **Structured Vision Extraction with Automatic Retry**: Extracts vendor identity, Indian GSTIN & US Federal EIN/VAT, line-item classifications, pre-tax subtotals, GST (`CGST`/`SGST`/`IGST`), US occupancy/sales taxes, municipal surcharges, gratuity, corporate rate codes (`CORP-TECH-04`, `TC-84920`), Purchase Orders (`PO-YYYY-TC-NNNN`), masked corporate card digits (`****4820` / `****5678`), and zero-balance confirmation (`$0.00 Balance Due`).
- **Multi-Category Deterministic Financial & Policy Engine**:
  - **Line-Item & Tax Arithmetic**: Recomputes `quantity × unit_price`, line-item subtotals, GST symmetry (`CGST == SGST`, mutually exclusive `IGST`), and total tax/tip/discount reconciliation.
  - **Temporal & Governance Gates**: Enforces explicit business purposes, 30-day submission window (31–60 day VP override, >60 day forfeiture), and zero-balance checkout folios.
  - **All 7 Corporate Spend Categories (`POL-FIN-2026-04`)**:
    1. **Hotel**: Tier 1 (`$325`), Tier 2 (`$250` or `$265` verified `CORP-TECH-04` conference block), Tier 3 (`$195`), Wi-Fi cap (`$20/day`), laundry (`≥ 5 nights`), and automatic deduction of mini-bar, alcohol, spa, gym, and movies.
    2. **Meals**: Individual overnight (`$125/day`, zero alcohol), Client Entertainment (`$100/guest` pre-tax/tip), Executive QBR (`$135/guest`, `$450` VP gate), Internal Team (`$30/$55`), IRS Sec. 274 attendee substantiation, and gratuity caps (`15–20%` standard, `20–25%` justification, `>25%` excess deducted).
    3. **Airfare / Travel**: Domestic Economy mandate (`>$750` VP gate), International cabin rules, checked baggage (`≥ 3 nights`), and airport lounge exclusions.
    4. **Ground Transport & Car Rental**: `$60/day` rental cap, mandatory `TC-84920` ID, CDW/LDW insurance & refueling penalty deductions, luxury ride-hail checks, and citation exclusions.
    5. **Conferences & Training**: `>$1,000` Purchase Order gate (`PO-YYYY-TC-NNNN`) and VIP gala/spouse exclusions.
    6. **SaaS / Cloud / IT**: `>$250/month` PO + InfoSec sign-off gate and laptop/phone expense prohibition.
    7. **Client Gifts**: `$100/recipient/year` cap, strict IRS/FCPA gift-card prohibition, and government official anti-bribery holds.
- **3-Layer Fraud & Duplicate Detection**:
  1. Cryptographic **SHA-256** document digest + **64-bit Perceptual Image Hash (aHash)** for re-uploaded or re-compressed receipts.
  2. Exact **Tax ID / GSTIN + Invoice Number** and **Vendor + Invoice Number** ledger matching.
  3. **Fuzzy Multi-Attribute Matching** (`SequenceMatcher ≥ 0.85` vendor + amount + date) across the historical SQLite ledger.
- **Cached, Auto-Bootstrapping Policy RAG**: Clause-aware PDF chunking into ChromaDB (`all-MiniLM-L6-v2`) with deterministic chunk IDs and in-memory model caching.
- **Risk-Scored Routing & Resumable Human-in-the-Loop (HITL)**: Computes a `0–100` Risk Score (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`), maps required approvers per Section 2 Authorization Matrix, pauses flagged claims via LangGraph `interrupt()`, and resumes via `Command(resume=...)` with partial deduction adjustments.
- **SOX Immutable Audit Trail**: Append-only `claim_audit_events` SQLite ledger tracking every state transition, actor, and rationale, exportable to CSV and JSON.

---

## 2. Architecture

```text
Employee / API Client
         │
         ▼
FastAPI (/api/v1/*)  ◄───────►  Streamlit 4-Workspace Portal
         │                      (Submit · HITL Queue · SOX Ledger · Analytics)
         ▼
   ClaimService  ──► SHA-256 & Perceptual Hashing + SQLite Ledger Lookup
         │
         ▼
LangGraph State Machine (Checkpointed)
  ├── 1. validate_claim_input
  ├── 2. extract_invoice         (Gemini Vision + Pydantic Retry)
  ├── 3. financial_validation    (Arithmetic, GST/EIN, Caps & Eligible Breakdown)
  ├── 4. duplicate_detection     (3-Layer Ledger & Hash Screening)
  ├── 5. policy_evaluation       (Cached ChromaDB RAG over POL-FIN-2026-04)
  ├── 6. claim_routing           (0-100 Risk Score & Authorization Matrix)
  ├── 7. audit_summary           (Executive SOX Audit Memorandum)
  ├── 8. human_review [HITL]     (LangGraph interrupt / Command(resume=...))
  └── 9. finalize                (Persist Claim & Append SOX Audit Events)
```

---

## 3. Quick Start

### Prerequisites
- Python 3.11 or 3.12 (`uv` recommended)
- Google Cloud project with Vertex AI enabled (`gcloud auth application-default login`) **or** a `GEMINI_API_KEY`

### Setup

```powershell
uv venv --python 3.12 .venv
.\.venv\Scripts\Activate.ps1
uv pip install -e ".[dev]"

Copy-Item .env.example .env
# Edit .env to set GOOGLE_CLOUD_PROJECT (or GEMINI_API_KEY)

# Generate synthetic test invoices & index policy PDF into ChromaDB
python -m expense_claim_agent.sample_invoices
python -c "from expense_claim_agent.services.policy_ingestion import ingest_policies; print(ingest_policies())"
```

### Run the Enterprise Streamlit Portal

```powershell
streamlit run src\expense_claim_agent\app.py
```

### Run the FastAPI REST Backend

```powershell
uvicorn expense_claim_agent.api.main:app --reload --port 8000
```
Interactive OpenAPI documentation is available at `http://localhost:8000/docs`.

### Run with Docker Compose

```bash
docker compose up --build
```
- FastAPI Backend: `http://localhost:8000/docs`
- Streamlit Portal: `http://localhost:8501`

---

## 4. REST API Reference (`/api/v1`)

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/health` | Service, SQLite ledger, and ChromaDB index health |
| `POST` | `/api/v1/claims` | Upload receipt & execute full LangGraph validation |
| `GET` | `/api/v1/claims` | List/filter claims by status, category, risk tier, employee, or search |
| `GET` | `/api/v1/claims/{claim_id}` | Fetch hydrated claim, eligibility breakdown & SOX audit events |
| `POST` | `/api/v1/claims/{claim_id}/review` | Submit HITL reviewer decision (`APPROVED`, `APPROVED_ADJUSTED`, `PENDING_CLARIFICATION`, `REJECTED`) |
| `GET` | `/api/v1/analytics/summary` | Executive KPIs, touchless rate, category spend & policy cost avoidance |
| `POST` | `/api/v1/policies/ingest` | Re-index policy PDFs into ChromaDB |
| `GET` | `/api/v1/policies/search?q=...` | Semantic search over `POL-FIN-2026-04` policy clauses |

---

## 5. Testing & Code Quality

```powershell
pytest
ruff check src tests
```
