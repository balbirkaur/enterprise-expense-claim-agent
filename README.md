# Enterprise Expense Intelligence & Validation Platform

An AI-powered expense claim validation system that automates invoice extraction, financial verification, duplicate detection, policy compliance checks, and reimbursement decisions.

The platform combines Large Language Models (LLMs), deterministic Python validation, Retrieval-Augmented Generation (RAG), and human-in-the-loop review using LangGraph.

## 1. Business Problem

Organizations process large volumes of employee expense claims. Manual review can be time-consuming and may lead to:

- Incorrect invoice amounts and GST calculations.
- Invalid or unregistered GSTIN details.
- Duplicate expense submissions.
- Claims that violate company reimbursement policies.
- Inconsistent approval decisions.
- Delays in employee reimbursements.

This project aims to automate the validation workflow while retaining human oversight for exceptions and uncertain decisions.

## 2. Project Objectives

Build an end-to-end expense intelligence platform that can:

1. Accept employee expense claims and invoice documents.
2. Extract structured invoice information using a Vision LLM.
3. Validate invoice data using deterministic Python rules.
4. Identify duplicate claims.
5. Retrieve relevant expense policy clauses using RAG.
6. Generate an AI-powered audit summary.
7. Route claims for automatic approval or human review.
8. Maintain claim history and reviewer decisions.

## 3. Core Workflow

```text
Employee Uploads Expense Claim
             |
             v
      Invoice Extraction
        (Vision LLM)
             |
             v
   Structured Data Validation
       (Python + Pydantic)
             |
             v
       Duplicate Detection
             |
             v
       Policy Compliance
          (RAG)
             |
             v
       AI Audit Summary
             |
             v
       Decision Router
          /       \
         /         \
        v           v
  Auto Approval   Human Review
        \           /
         \         /
          v       v
       Final Claim Report
             |
             v
      Notification / Status
```

## 4. Key Features

### Invoice Information Extraction

- Extract invoice details from uploaded documents.
- Convert extracted information into structured JSON.
- Validate the output against a Pydantic schema.
- Retry extraction when validation fails.

### Financial and GST Validation

- Verify line-item totals.
- Check GST calculations.
- Validate GSTIN format and registry information.
- Compare invoice dates with trip dates.
- Compare claimed amounts with invoice totals.

### Duplicate Detection

- Exact matching using vendor GSTIN and invoice number.
- Fuzzy matching using vendor, amount, and invoice date.
- Perceptual image hashing to identify potentially repeated invoice images.

### Policy Compliance using RAG

- Ingest expense policy documents.
- Split policy documents into searchable chunks.
- Generate embeddings and store them in ChromaDB.
- Retrieve relevant policy clauses.
- Evaluate claims against retrieved policy information.

### AI Audit Summary

- Summarize validation results.
- Explain duplicate and policy flags.
- Include relevant policy references.
- Provide confidence information for decision routing.

### Human-in-the-Loop Review

- Route flagged or low-confidence claims to a reviewer.
- Pause and resume workflow using LangGraph checkpoints.
- Allow reviewers to approve, reject, or modify the eligible reimbursement amount.
- Retain reviewer decisions.

## 5. Technology Stack

| Area                   | Technology           |
| ---------------------- | -------------------- |
| Programming Language   | Python               |
| Data Validation        | Pydantic             |
| Workflow Orchestration | LangGraph            |
| LLM Integration        | Vision LLM / LLM API |
| RAG Framework          | LangChain            |
| Vector Database        | ChromaDB             |
| Relational Database    | SQLite               |
| Frontend               | Streamlit            |
| Testing                | Pytest               |
| Version Control        | Git and GitHub       |

## 6. Architecture Components

| Component          | Responsibility                    |
| ------------------ | --------------------------------- |
| Claim Upload       | Accept expense claim and invoice  |
| Invoice Extraction | Extract structured invoice data   |
| Validation Engine  | Execute financial and GST checks  |
| Duplicate Detector | Identify duplicate submissions    |
| Policy Retriever   | Retrieve relevant policy clauses  |
| Policy Evaluator   | Assess policy compliance          |
| Audit Generator    | Generate claim audit summary      |
| Decision Router    | Determine approval or review path |
| Human Review       | Collect reviewer decisions        |
| Reporting          | Generate final claim report       |

## 7. Project Structure

```text
enterprise-expense-claim-agent/
│
├── config/
├── data/
│   ├── invoices/
│   ├── policies/
│   ├── uploads/
│   └── processed/
│
├── docs/
├── evals/
├── logs/
├── memory/
├── reports/
│
├── src/
│   ├── agents/
│   ├── api/
│   ├── database/
│   ├── extraction/
│   ├── graph/
│   ├── retrieval/
│   ├── validation/
│   └── main.py
│
├── tests/
│
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

## 8. Getting Started

### Prerequisites

- Python 3.11+
- Git
- VS Code
- LLM API key
- Basic understanding of Python and REST APIs

### Clone the Repository

```bash
git clone https://github.com/balbirkaur/enterprise-expense-claim-agent.git

cd enterprise-expense-claim-agent
```

### Create a Virtual Environment

```bash
python -m venv .venv
```

Activate it on Windows:

```powershell
.venv\Scripts\Activate.ps1
```

### Install Dependencies

Dependency installation instructions will be added after the project configuration is implemented.

### Configure Environment Variables

Create a `.env` file using `.env.example` as a template.

Never commit API keys or secrets to GitHub.

## 9. Testing

The project will include automated tests for:

- Invoice extraction and schema validation.
- Financial calculations.
- GSTIN validation.
- Duplicate detection.
- Policy retrieval and evaluation.
- Workflow routing.
- Human review and workflow resumption.

Run tests using:

```bash
pytest
```

## 10. Development Roadmap

- [ ] Phase 1: Project setup and Python foundations
- [ ] Phase 2: Invoice extraction and Pydantic validation
- [ ] Phase 3: Financial and GST validation engine
- [ ] Phase 4: Duplicate detection
- [ ] Phase 5: Policy ingestion and RAG
- [ ] Phase 6: LangGraph workflow orchestration
- [ ] Phase 7: Human-in-the-loop review
- [ ] Phase 8: FastAPI backend
- [ ] Phase 9: Testing and evaluation
- [ ] Phase 10: Docker, deployment, and observability
- [ ] Phase 11: Production-readiness improvements

## 11. Learning Objectives

This project is designed as an end-to-end Forward Deployed AI Engineer (FDE) portfolio project.

It provides practical experience in:

- Building AI-powered enterprise workflows.
- Integrating LLMs into business processes.
- Designing reliable agentic systems.
- Implementing RAG pipelines.
- Combining deterministic logic with probabilistic AI.
- Managing human-in-the-loop decisions.
- Building APIs and database integrations.
- Testing, debugging, evaluating, and deploying AI systems.

## 12. Important Note

This is an independent portfolio project based on an expense claim validation architecture. It uses synthetic claims and sample policy documents for development and demonstration.

It is not connected to any real company's reimbursement system or confidential employee data.
