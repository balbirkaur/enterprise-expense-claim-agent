"""FastAPI REST API & Enterprise Web Application host for expense validation and HITL review."""

from __future__ import annotations

import secrets
import tempfile
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from expense_claim_agent.config import settings
from expense_claim_agent.database.repository import BASE_DIR
from expense_claim_agent.models.claim import (
    ClaimSubmissionContext,
    ExpenseCategoryType,
    MealType,
    ReviewerDecisionRequest,
)
from expense_claim_agent.observability import get_logger, set_correlation_id
from expense_claim_agent.sample_invoices import generate_all_sample_invoices
from expense_claim_agent.sample_scenarios import EMPLOYEE_PERSONAS, SAMPLE_SCENARIOS
from expense_claim_agent.services.claim_service import ClaimService, get_claim_service
from expense_claim_agent.services.gstin_registry import gstin_lookup
from expense_claim_agent.services.invoice_extractor import SUPPORTED_MIME_TYPES
from expense_claim_agent.services.policy_ingestion import ingest_policies
from expense_claim_agent.services.policy_retriever import (
    get_policy_chunk_count,
    retrieve_policy_clauses,
)
from expense_claim_agent.services.report_generator import generate_claim_report

logger = get_logger("api")
STATIC_DIR = Path(__file__).resolve().parent / "static"


def verify_api_key(
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> None:
    """Enforce X-API-Key header when API_KEY is configured in environment settings."""
    configured = (
        settings.api_key.get_secret_value()
        if settings.api_key and settings.api_key.get_secret_value()
        else None
    )
    if not configured:
        return
    if not x_api_key or not secrets.compare_digest(x_api_key, configured):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )


def get_api_claim_service() -> ClaimService:
    """FastAPI dependency provider for ClaimService."""
    return get_claim_service()


def create_app(service_override: ClaimService | None = None) -> FastAPI:
    """Construct the FastAPI application with web UI, middleware, and v1 routes."""
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Enterprise AI-powered Expense Claim Validation, Multi-Category Policy RAG "
            f"({settings.policy_document_id}), 3-Layer Fraud Detection & Human-in-the-Loop API."
        ),
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if STATIC_DIR.is_dir():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    if service_override is not None:
        application.dependency_overrides[get_api_claim_service] = lambda: service_override

    @application.middleware("http")
    async def correlation_and_timing_middleware(request: Request, call_next):
        incoming_cid = request.headers.get("X-Request-ID")
        cid = set_correlation_id(incoming_cid)
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        response.headers["X-Request-ID"] = cid
        response.headers["X-Process-Time-Ms"] = str(elapsed_ms)
        logger.info(
            f"{request.method} {request.url.path} -> {response.status_code} ({elapsed_ms}ms)"
        )
        return response

    @application.get("/", include_in_schema=False)
    def serve_enterprise_web_ui():
        """Serve the Enterprise Expense Intelligence single-page web application."""
        index_file = STATIC_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(index_file, media_type="text/html")
        return HTMLResponse("<h1>Enterprise Expense Intelligence API</h1><p>Visit /docs</p>")

    @application.get("/api/v1/health", tags=["System"])
    def health_check(
        svc: Annotated[ClaimService, Depends(get_api_claim_service)],
    ) -> dict[str, Any]:
        """Return operational status of API, SQLite ledger, and ChromaDB policy index."""
        db_ok = svc.repo.db_path.exists()
        chunks = get_policy_chunk_count()
        return {
            "status": "healthy" if db_ok else "degraded",
            "app_name": settings.app_name,
            "version": settings.app_version,
            "environment": settings.environment,
            "policy_baseline": settings.policy_document_id,
            "database_ready": db_ok,
            "policy_chunks_indexed": chunks,
        }

    @application.get("/api/v1/samples", tags=["Demo & Personas"])
    def list_samples_and_personas() -> dict[str, Any]:
        """Return pre-configured employee personas and 1-click demo receipt scenarios."""
        return {
            "personas": EMPLOYEE_PERSONAS,
            "samples": list(SAMPLE_SCENARIOS.values()),
        }

    @application.post(
        "/api/v1/claims/sample/{sample_id}",
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(verify_api_key)],
        tags=["Demo & Personas"],
    )
    def run_sample_claim(
        sample_id: str,
        svc: Annotated[ClaimService, Depends(get_api_claim_service)],
    ) -> dict[str, Any]:
        """Execute a built-in demo claim scenario in one click."""
        scenario = SAMPLE_SCENARIOS.get(sample_id)
        if scenario is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Unknown sample scenario '{sample_id}'.",
            )
        sample_path = (BASE_DIR / scenario["file"]).resolve()
        if not sample_path.is_file():
            generate_all_sample_invoices()
        if not sample_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Sample PDF not found at {scenario['file']}.",
            )
        context = ClaimSubmissionContext.model_validate(
            {**scenario["context"], "submission_date": date.today()}
        )
        return svc.submit_claim(
            source_file_path=sample_path,
            original_filename=sample_path.name,
            context=context,
        )

    @application.post(
        "/api/v1/claims",
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(verify_api_key)],
        tags=["Claims"],
    )
    async def submit_expense_claim(
        svc: Annotated[ClaimService, Depends(get_api_claim_service)],
        file: Annotated[UploadFile, File(description="Invoice or receipt (PDF, PNG, JPG, WEBP)")],
        employee_id: Annotated[str, Form()] = "EMP001",
        employee_name: Annotated[str, Form()] = "Employee",
        department: Annotated[str, Form()] = "Engineering",
        employee_title: Annotated[str, Form()] = "Senior Engineer",
        expense_category: Annotated[ExpenseCategoryType, Form()] = "Hotel",
        business_purpose: Annotated[str, Form()] = "Authorized business travel",
        claimed_amount: Annotated[str | None, Form()] = None,
        market_tier: Annotated[int, Form()] = 2,
        nights: Annotated[int, Form()] = 1,
        conference_hotel_block: Annotated[bool, Form()] = False,
        meal_type: Annotated[MealType, Form()] = "Individual Overnight",
        attendee_count: Annotated[int, Form()] = 1,
        attendee_details: Annotated[str | None, Form()] = None,
        flight_type: Annotated[Literal["Domestic", "International"], Form()] = "Domestic",
        flight_duration_hours: Annotated[float, Form()] = 3.5,
        cabin_class: Annotated[
            Literal["Economy", "Premium Economy", "Business", "First"], Form()
        ] = "Economy",
        transport_mode: Annotated[
            Literal["Ride-Hail / Transit", "Car Rental", "Personal Mileage"], Form()
        ] = "Ride-Hail / Transit",
        rental_days: Annotated[int, Form()] = 1,
        vip_client_transport: Annotated[bool, Form()] = False,
        purchase_order_number: Annotated[str | None, Form()] = None,
        vp_preapproval: Annotated[bool, Form()] = False,
        infosec_approved: Annotated[bool, Form()] = False,
        government_official_recipient: Annotated[bool, Form()] = False,
        is_new_hire_ergonomic: Annotated[bool, Form()] = False,
    ) -> dict[str, Any]:
        """Upload an invoice/receipt and execute the full LangGraph audit workflow."""
        filename = file.filename or "invoice.pdf"
        suffix = Path(filename).suffix.lower()
        if suffix not in SUPPORTED_MIME_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file format '{suffix}'. Allowed: {list(SUPPORTED_MIME_TYPES)}",
            )

        content = await file.read()
        if not content:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded receipt file is empty.",
            )
        max_bytes = settings.max_upload_size_mb * 1024 * 1024
        if len(content) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Receipt exceeds {settings.max_upload_size_mb} MB upload limit.",
            )

        parsed_claimed = Decimal(claimed_amount) if claimed_amount else None
        context = ClaimSubmissionContext(
            employee_id=employee_id,
            employee_name=employee_name,
            department=department,
            employee_title=employee_title,
            expense_category=expense_category,
            business_purpose=business_purpose,
            claimed_amount=parsed_claimed,
            submission_date=date.today(),
            market_tier=market_tier,
            nights=nights,
            conference_hotel_block=conference_hotel_block,
            meal_type=meal_type,
            attendee_count=attendee_count,
            attendee_details=attendee_details,
            flight_type=flight_type,
            flight_duration_hours=flight_duration_hours,
            cabin_class=cabin_class,
            transport_mode=transport_mode,
            rental_days=rental_days,
            vip_client_transport=vip_client_transport,
            purchase_order_number=purchase_order_number,
            vp_preapproval=vp_preapproval,
            infosec_approved=infosec_approved,
            government_official_recipient=government_official_recipient,
            is_new_hire_ergonomic=is_new_hire_ergonomic,
        )

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(content)
                temp_path = Path(tmp.name)

            return svc.submit_claim(
                source_file_path=temp_path,
                original_filename=filename,
                context=context,
            )
        except ValueError as val_err:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(val_err),
            ) from val_err
        finally:
            if temp_path and temp_path.exists():
                temp_path.unlink(missing_ok=True)

    @application.get(
        "/api/v1/claims",
        dependencies=[Depends(verify_api_key)],
        tags=["Claims"],
    )
    def list_claims(
        svc: Annotated[ClaimService, Depends(get_api_claim_service)],
        status_filter: Annotated[str | None, Query(alias="status")] = None,
        category: Annotated[str | None, Query()] = None,
        employee_id: Annotated[str | None, Query()] = None,
        risk_tier: Annotated[str | None, Query()] = None,
        search: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """List processed expense claims with optional status, category, risk, or search."""
        items = svc.repo.list_claims(
            status=status_filter,
            category=category,
            employee_id=employee_id,
            risk_tier=risk_tier,
            search=search,
            limit=limit,
            offset=offset,
        )
        return {"count": len(items), "items": items}

    @application.get(
        "/api/v1/claims/{claim_id}",
        dependencies=[Depends(verify_api_key)],
        tags=["Claims"],
    )
    def get_claim_detail(
        claim_id: str,
        svc: Annotated[ClaimService, Depends(get_api_claim_service)],
    ) -> dict[str, Any]:
        """Retrieve complete claim details, eligibility breakdown, and immutable audit events."""
        claim = svc.repo.get_claim(claim_id)
        if claim is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Claim '{claim_id}' not found.",
            )
        return claim

    @application.get(
        "/api/v1/claims/{claim_id}/document",
        dependencies=[Depends(verify_api_key)],
        tags=["Claims"],
    )
    def get_claim_document(
        claim_id: str,
        svc: Annotated[ClaimService, Depends(get_api_claim_service)],
    ):
        """Stream the stored receipt PDF or image inline for side-by-side reviewer inspection."""
        claim = svc.repo.get_claim(claim_id)
        if claim is None or not claim.get("stored_file_path"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Document for claim '{claim_id}' not found.",
            )
        doc_path = Path(claim["stored_file_path"])
        if not doc_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Stored receipt file is missing on disk.",
            )
        media_type = SUPPORTED_MIME_TYPES.get(doc_path.suffix.lower(), "application/octet-stream")
        return FileResponse(
            doc_path,
            media_type=media_type,
            filename=claim.get("file_name") or doc_path.name,
            content_disposition_type="inline",
        )

    @application.get(
        "/api/v1/claims/{claim_id}/report",
        dependencies=[Depends(verify_api_key)],
        tags=["Claims"],
    )
    def download_claim_audit_report(
        claim_id: str,
        svc: Annotated[ClaimService, Depends(get_api_claim_service)],
    ):
        """Stream or generate on-demand the official PDF audit report (reports/<claim_id>.pdf)."""
        claim = svc.repo.get_claim(claim_id)
        if claim is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Claim '{claim_id}' not found.",
            )
        rep_path_str = claim.get("report_path")
        rep_path = Path(rep_path_str) if rep_path_str else None
        if rep_path is None or not rep_path.is_file():
            generated = generate_claim_report(claim, reports_dir=svc.reports_dir)
            rep_path = Path(generated["pdf_path"])
            claim["report_path"] = str(rep_path)
            svc.repo.save_claim(claim)
        return FileResponse(
            rep_path,
            media_type="application/pdf",
            filename=f"{claim_id}_audit_report.pdf",
            content_disposition_type="inline",
        )

    @application.get(
        "/api/v1/gstin/{gstin}",
        dependencies=[Depends(verify_api_key)],
        tags=["Tools & Memory"],
    )
    def lookup_gstin_endpoint(
        gstin: str,
        svc: Annotated[ClaimService, Depends(get_api_claim_service)],
    ) -> dict[str, Any]:
        """Lookup a 15-character Indian GSTIN against checksum rules and the mock registry."""
        return gstin_lookup(gstin, db_path=svc.repo.db_path)

    @application.get(
        "/api/v1/feedback",
        dependencies=[Depends(verify_api_key)],
        tags=["Tools & Memory"],
    )
    def list_feedback_memory(
        svc: Annotated[ClaimService, Depends(get_api_claim_service)],
        category: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        """Return reviewer feedback records stored for threshold tuning and few-shot prompts."""
        items = svc.repo.list_reviewer_feedback(category=category, limit=limit)
        return {"count": len(items), "items": items}

    @application.post(
        "/api/v1/claims/{claim_id}/review",
        dependencies=[Depends(verify_api_key)],
        tags=["Human-in-the-Loop Review"],
    )
    def review_claim(
        claim_id: str,
        payload: ReviewerDecisionRequest,
        svc: Annotated[ClaimService, Depends(get_api_claim_service)],
    ) -> dict[str, Any]:
        """Submit a Finance/VP reviewer decision to resume and finalize a paused claim."""
        try:
            return svc.review_claim(claim_id=claim_id, review=payload)
        except KeyError as key_err:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Claim '{claim_id}' not found.",
            ) from key_err

    @application.get(
        "/api/v1/analytics/summary",
        dependencies=[Depends(verify_api_key)],
        tags=["Analytics"],
    )
    def get_analytics(
        svc: Annotated[ClaimService, Depends(get_api_claim_service)],
    ) -> dict[str, Any]:
        """Return executive KPIs, spend totals, policy savings, and distributions."""
        return svc.repo.get_analytics_summary()

    @application.post(
        "/api/v1/policies/ingest",
        dependencies=[Depends(verify_api_key)],
        tags=["Policy RAG"],
    )
    def trigger_policy_ingestion() -> dict[str, Any]:
        """Re-index policy PDFs from data/policies into ChromaDB."""
        chunks = ingest_policies()
        return {
            "policy_baseline": settings.policy_document_id,
            "chunks_indexed": chunks,
            "status": "indexed",
        }

    @application.get(
        "/api/v1/policies/search",
        dependencies=[Depends(verify_api_key)],
        tags=["Policy RAG"],
    )
    def search_policies(
        q: Annotated[str, Query(min_length=2, description="Semantic policy query")],
        k: Annotated[int, Query(ge=1, le=15)] = 4,
    ) -> dict[str, Any]:
        """Perform semantic clause retrieval against the indexed expense policy knowledge base."""
        docs = retrieve_policy_clauses(query=q, k=k)
        return {
            "query": q,
            "policy_baseline": settings.policy_document_id,
            "results": [
                {
                    "clause": doc.metadata.get("clause", "General Governance"),
                    "page": doc.metadata.get("page", 1),
                    "source": doc.metadata.get("source", "expense_policy.pdf"),
                    "content": doc.page_content,
                }
                for doc in docs
            ],
        }

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception(f"Unhandled error processing {request.method} {request.url.path}: {exc}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error while processing request."},
        )

    return application


app = create_app()
