"""Thread-safe SQLite repository for expense claims, duplicate lookup, and audit logs."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from expense_claim_agent.config import settings
from expense_claim_agent.observability import get_logger

logger = get_logger("database.repository")

BASE_DIR = Path(__file__).resolve().parents[3]


def _resolve_sqlite_path(database_url: str) -> Path:
    prefix = "sqlite:///"
    raw = database_url[len(prefix) :] if database_url.startswith(prefix) else database_url
    path = Path(raw)
    if not path.is_absolute():
        path = (BASE_DIR / path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _json_dumps(value: Any) -> str:
    return json.dumps(value, default=str)


def _json_loads(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


class ClaimRepository:
    """Manages SQLite persistence for processed claims and immutable audit trails."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else _resolve_sqlite_path(settings.database_url)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _initialize_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS claims (
                    claim_id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    employee_id TEXT NOT NULL,
                    employee_name TEXT NOT NULL,
                    department TEXT NOT NULL DEFAULT 'Engineering',
                    expense_category TEXT NOT NULL,
                    business_purpose TEXT NOT NULL DEFAULT '',
                    claimed_amount TEXT NOT NULL DEFAULT '0.00',
                    eligible_amount TEXT NOT NULL DEFAULT '0.00',
                    approved_amount TEXT,
                    currency TEXT NOT NULL DEFAULT 'USD',
                    vendor_name TEXT,
                    tax_id_or_gstin TEXT,
                    invoice_number TEXT,
                    invoice_date TEXT,
                    invoice_total TEXT NOT NULL DEFAULT '0.00',
                    overall_confidence REAL NOT NULL DEFAULT 0.0,
                    risk_score INTEGER NOT NULL DEFAULT 0,
                    risk_tier TEXT NOT NULL DEFAULT 'LOW',
                    required_approver TEXT NOT NULL DEFAULT 'Direct Manager',
                    routing_status TEXT NOT NULL,
                    final_status TEXT NOT NULL,
                    file_name TEXT,
                    file_sha256 TEXT,
                    perceptual_hash TEXT,
                    stored_file_path TEXT,
                    claim_context_json TEXT NOT NULL DEFAULT '{}',
                    invoice_json TEXT NOT NULL DEFAULT '{}',
                    validation_issues_json TEXT NOT NULL DEFAULT '[]',
                    validation_findings_json TEXT NOT NULL DEFAULT '[]',
                    eligibility_json TEXT NOT NULL DEFAULT '{}',
                    duplicate_matches_json TEXT NOT NULL DEFAULT '[]',
                    policy_assessment_json TEXT NOT NULL DEFAULT '{}',
                    routing_result_json TEXT NOT NULL DEFAULT '{}',
                    audit_summary TEXT NOT NULL DEFAULT '',
                    reviewer_id TEXT,
                    reviewer_name TEXT,
                    reviewer_decision TEXT,
                    reviewer_comments TEXT,
                    reviewed_at TEXT,
                    node_timings_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_claims_status ON claims(final_status);
                CREATE INDEX IF NOT EXISTS idx_claims_employee ON claims(employee_id);
                CREATE INDEX IF NOT EXISTS idx_claims_category ON claims(expense_category);
                CREATE INDEX IF NOT EXISTS idx_claims_sha256 ON claims(file_sha256);

                CREATE TABLE IF NOT EXISTS claim_audit_events (
                    event_id TEXT PRIMARY KEY,
                    claim_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    previous_status TEXT,
                    new_status TEXT,
                    details_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_audit_claim_id ON claim_audit_events(claim_id);

                CREATE TABLE IF NOT EXISTS reviewer_feedback (
                    feedback_id TEXT PRIMARY KEY,
                    claim_id TEXT NOT NULL,
                    expense_category TEXT NOT NULL,
                    routing_status TEXT NOT NULL,
                    overall_confidence REAL NOT NULL DEFAULT 0.0,
                    risk_score INTEGER NOT NULL DEFAULT 0,
                    system_eligible_amount TEXT NOT NULL DEFAULT '0.00',
                    reviewer_approved_amount TEXT,
                    amount_delta TEXT NOT NULL DEFAULT '0.00',
                    reviewer_id TEXT NOT NULL,
                    reviewer_decision TEXT NOT NULL,
                    reviewer_comments TEXT NOT NULL DEFAULT '',
                    policy_flags_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_feedback_category
                    ON reviewer_feedback(expense_category);
                """
            )
            # Non-destructive column upgrades for existing databases
            existing_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(claims)").fetchall()
            }
            migrations = [
                ("validation_checks_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("gstin_registry_json", "TEXT NOT NULL DEFAULT 'null'"),
                ("duplicate_report_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("report_path", "TEXT"),
            ]
            for col_name, col_def in migrations:
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE claims ADD COLUMN {col_name} {col_def}")

    def save_claim(self, record: dict[str, Any]) -> dict[str, Any]:
        """Insert or update a claim record."""
        now = datetime.now(UTC).isoformat()
        created_at = record.get("created_at") or now
        payload = {
            "claim_id": record["claim_id"],
            "thread_id": record["thread_id"],
            "employee_id": record["employee_id"],
            "employee_name": record["employee_name"],
            "department": record.get("department", "Engineering"),
            "expense_category": record.get("expense_category", "Hotel"),
            "business_purpose": record.get("business_purpose", ""),
            "claimed_amount": str(record.get("claimed_amount", "0.00")),
            "eligible_amount": str(record.get("eligible_amount", "0.00")),
            "approved_amount": (
                str(record["approved_amount"])
                if record.get("approved_amount") is not None
                else None
            ),
            "currency": record.get("currency", "USD"),
            "vendor_name": record.get("vendor_name"),
            "tax_id_or_gstin": record.get("tax_id_or_gstin"),
            "invoice_number": record.get("invoice_number"),
            "invoice_date": record.get("invoice_date"),
            "invoice_total": str(record.get("invoice_total", "0.00")),
            "overall_confidence": float(record.get("overall_confidence", 0.0)),
            "risk_score": int(record.get("risk_score", 0)),
            "risk_tier": record.get("risk_tier", "LOW"),
            "required_approver": record.get("required_approver", "Direct Manager"),
            "routing_status": record["routing_status"],
            "final_status": record["final_status"],
            "file_name": record.get("file_name"),
            "file_sha256": record.get("file_sha256"),
            "perceptual_hash": record.get("perceptual_hash"),
            "stored_file_path": record.get("stored_file_path"),
            "claim_context_json": _json_dumps(record.get("claim_context", {})),
            "invoice_json": _json_dumps(record.get("invoice", {})),
            "validation_issues_json": _json_dumps(record.get("validation_issues", [])),
            "validation_findings_json": _json_dumps(record.get("validation_findings", [])),
            "validation_checks_json": _json_dumps(record.get("validation_checks", [])),
            "gstin_registry_json": _json_dumps(record.get("gstin_registry")),
            "eligibility_json": _json_dumps(record.get("eligibility", {})),
            "duplicate_matches_json": _json_dumps(record.get("duplicate_matches", [])),
            "duplicate_report_json": _json_dumps(record.get("duplicate_report", {})),
            "policy_assessment_json": _json_dumps(record.get("policy_assessment", {})),
            "routing_result_json": _json_dumps(record.get("routing_result", {})),
            "audit_summary": record.get("audit_summary", ""),
            "report_path": record.get("report_path"),
            "reviewer_id": record.get("reviewer_id"),
            "reviewer_name": record.get("reviewer_name"),
            "reviewer_decision": record.get("reviewer_decision"),
            "reviewer_comments": record.get("reviewer_comments"),
            "reviewed_at": record.get("reviewed_at"),
            "node_timings_json": _json_dumps(record.get("node_timings_ms", {})),
            "created_at": created_at,
            "updated_at": now,
        }

        columns = ", ".join(payload.keys())
        placeholders = ", ".join(f":{k}" for k in payload)
        update_clause = ", ".join(
            f"{k}=excluded.{k}" for k in payload if k not in {"claim_id", "created_at"}
        )

        with self._connect() as conn:
            conn.execute(
                f"""
                INSERT INTO claims ({columns})
                VALUES ({placeholders})
                ON CONFLICT(claim_id) DO UPDATE SET {update_clause}
                """,
                payload,
            )
        return self.get_claim(record["claim_id"])  # type: ignore[return-value]

    def append_audit_event(
        self,
        claim_id: str,
        event_type: str,
        actor: str,
        previous_status: str | None = None,
        new_status: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append an immutable SOX audit event for a claim."""
        event = {
            "event_id": f"EVT-{uuid.uuid4().hex[:12].upper()}",
            "claim_id": claim_id,
            "event_type": event_type,
            "actor": actor,
            "previous_status": previous_status,
            "new_status": new_status,
            "details_json": _json_dumps(details or {}),
            "created_at": datetime.now(UTC).isoformat(),
        }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO claim_audit_events (
                    event_id, claim_id, event_type, actor,
                    previous_status, new_status, details_json, created_at
                ) VALUES (
                    :event_id, :claim_id, :event_type, :actor,
                    :previous_status, :new_status, :details_json, :created_at
                )
                """,
                event,
            )
        return {
            **event,
            "details": details or {},
        }

    def record_reviewer_feedback(
        self,
        claim_record: dict[str, Any],
        reviewer_id: str,
        reviewer_decision: str,
        reviewer_approved_amount: Decimal | None,
        reviewer_comments: str,
    ) -> dict[str, Any]:
        """Record human reviewer adjudication delta for threshold tuning and few-shot prompts."""
        sys_elig = Decimal(str(claim_record.get("eligible_amount") or "0.00"))
        delta = (
            (reviewer_approved_amount - sys_elig).quantize(Decimal("0.01"))
            if reviewer_approved_amount is not None
            else Decimal("0.00")
        )
        policy_flags = (claim_record.get("policy_assessment") or {}).get("policy_flags") or []
        entry = {
            "feedback_id": f"FBK-{uuid.uuid4().hex[:10].upper()}",
            "claim_id": claim_record["claim_id"],
            "expense_category": claim_record.get("expense_category", "Hotel"),
            "routing_status": claim_record.get("routing_status", "HUMAN_REVIEW"),
            "overall_confidence": float(claim_record.get("overall_confidence") or 0.0),
            "risk_score": int(claim_record.get("risk_score") or 0),
            "system_eligible_amount": str(sys_elig),
            "reviewer_approved_amount": (
                str(reviewer_approved_amount) if reviewer_approved_amount is not None else None
            ),
            "amount_delta": str(delta),
            "reviewer_id": reviewer_id,
            "reviewer_decision": reviewer_decision,
            "reviewer_comments": reviewer_comments,
            "policy_flags_json": _json_dumps(policy_flags),
            "created_at": datetime.now(UTC).isoformat(),
        }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reviewer_feedback (
                    feedback_id, claim_id, expense_category, routing_status,
                    overall_confidence, risk_score, system_eligible_amount,
                    reviewer_approved_amount, amount_delta, reviewer_id,
                    reviewer_decision, reviewer_comments, policy_flags_json, created_at
                ) VALUES (
                    :feedback_id, :claim_id, :expense_category, :routing_status,
                    :overall_confidence, :risk_score, :system_eligible_amount,
                    :reviewer_approved_amount, :amount_delta, :reviewer_id,
                    :reviewer_decision, :reviewer_comments, :policy_flags_json, :created_at
                )
                """,
                entry,
            )
        return {**entry, "policy_flags": policy_flags}

    def list_reviewer_feedback(
        self, category: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Return historical reviewer decisions for threshold tuning and few-shot calibration."""
        where_sql = "WHERE expense_category = ?" if category else ""
        params: list[Any] = [category, limit] if category else [limit]
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM reviewer_feedback {where_sql} ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall()
            return [
                {
                    **dict(r),
                    "policy_flags": _json_loads(r["policy_flags_json"], []),
                }
                for r in rows
            ]

    def _hydrate_row(self, row: sqlite3.Row) -> dict[str, Any]:
        raw = dict(row)
        return {
            "claim_id": raw["claim_id"],
            "thread_id": raw["thread_id"],
            "employee_id": raw["employee_id"],
            "employee_name": raw["employee_name"],
            "department": raw["department"],
            "expense_category": raw["expense_category"],
            "business_purpose": raw["business_purpose"],
            "claimed_amount": raw["claimed_amount"],
            "eligible_amount": raw["eligible_amount"],
            "approved_amount": raw["approved_amount"],
            "currency": raw["currency"],
            "vendor_name": raw["vendor_name"],
            "tax_id_or_gstin": raw["tax_id_or_gstin"],
            "invoice_number": raw["invoice_number"],
            "invoice_date": raw["invoice_date"],
            "invoice_total": raw["invoice_total"],
            "overall_confidence": raw["overall_confidence"],
            "risk_score": raw["risk_score"],
            "risk_tier": raw["risk_tier"],
            "required_approver": raw["required_approver"],
            "routing_status": raw["routing_status"],
            "final_status": raw["final_status"],
            "file_name": raw["file_name"],
            "file_sha256": raw["file_sha256"],
            "perceptual_hash": raw["perceptual_hash"],
            "stored_file_path": raw["stored_file_path"],
            "claim_context": _json_loads(raw["claim_context_json"], {}),
            "invoice": _json_loads(raw["invoice_json"], {}),
            "validation_issues": _json_loads(raw["validation_issues_json"], []),
            "validation_findings": _json_loads(raw["validation_findings_json"], []),
            "validation_checks": _json_loads(raw.get("validation_checks_json"), []),
            "gstin_registry": _json_loads(raw.get("gstin_registry_json"), None),
            "eligibility": _json_loads(raw["eligibility_json"], {}),
            "duplicate_matches": _json_loads(raw["duplicate_matches_json"], []),
            "duplicate_report": _json_loads(raw.get("duplicate_report_json"), {}),
            "policy_assessment": _json_loads(raw["policy_assessment_json"], {}),
            "routing_result": _json_loads(raw["routing_result_json"], {}),
            "audit_summary": raw["audit_summary"],
            "report_path": raw.get("report_path"),
            "reviewer_id": raw["reviewer_id"],
            "reviewer_name": raw["reviewer_name"],
            "reviewer_decision": raw["reviewer_decision"],
            "reviewer_comments": raw["reviewer_comments"],
            "reviewed_at": raw["reviewed_at"],
            "node_timings_ms": _json_loads(raw["node_timings_json"], {}),
            "created_at": raw["created_at"],
            "updated_at": raw["updated_at"],
        }

    def get_claim(self, claim_id: str) -> dict[str, Any] | None:
        """Fetch a single hydrated claim record with its audit event history."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM claims WHERE claim_id = ?", (claim_id,)).fetchone()
            if row is None:
                return None
            claim = self._hydrate_row(row)
            events = conn.execute(
                "SELECT * FROM claim_audit_events WHERE claim_id = ? ORDER BY created_at ASC",
                (claim_id,),
            ).fetchall()
            claim["audit_events"] = [
                {
                    "event_id": e["event_id"],
                    "claim_id": e["claim_id"],
                    "event_type": e["event_type"],
                    "actor": e["actor"],
                    "previous_status": e["previous_status"],
                    "new_status": e["new_status"],
                    "details": _json_loads(e["details_json"], {}),
                    "created_at": e["created_at"],
                }
                for e in events
            ]
            return claim

    def list_claims(
        self,
        status: str | None = None,
        category: str | None = None,
        employee_id: str | None = None,
        risk_tier: str | None = None,
        search: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Query claims ledger with optional filters."""
        clauses: list[str] = []
        params: list[Any] = []

        if status:
            clauses.append("final_status = ?")
            params.append(status)
        if category:
            clauses.append("expense_category = ?")
            params.append(category)
        if employee_id:
            clauses.append("LOWER(employee_id) = LOWER(?)")
            params.append(employee_id)
        if risk_tier:
            clauses.append("risk_tier = ?")
            params.append(risk_tier)
        if search:
            clauses.append(
                "(LOWER(claim_id) LIKE ? OR LOWER(employee_name) LIKE ? "
                "OR LOWER(COALESCE(vendor_name, '')) LIKE ? "
                "OR LOWER(COALESCE(invoice_number, '')) LIKE ?)"
            )
            pattern = f"%{search.strip().lower()}%"
            params.extend([pattern, pattern, pattern, pattern])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.extend([limit, offset])

        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM claims {where_sql} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                params,
            ).fetchall()
            return [self._hydrate_row(r) for r in rows]

    def list_duplicate_fingerprints(self) -> list[dict[str, Any]]:
        """Fetch lightweight historical invoice attributes for 3-layer duplicate checks."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT claim_id, employee_id, vendor_name, tax_id_or_gstin,
                       invoice_number, invoice_date, invoice_total, currency,
                       file_sha256, perceptual_hash, final_status
                FROM claims
                WHERE final_status != 'REJECTED_BY_REVIEWER'
                ORDER BY created_at DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_analytics_summary(self) -> dict[str, Any]:
        """Compute executive KPIs across all claims in the ledger."""
        claims = self.list_claims(limit=5000)
        total_claims = len(claims)

        total_claimed = Decimal("0")
        total_eligible = Decimal("0")
        total_approved = Decimal("0")
        total_savings = Decimal("0")
        confidence_sum = 0.0
        risk_sum = 0

        by_status: dict[str, int] = {}
        by_category: dict[str, dict[str, Any]] = {}
        by_risk: dict[str, int] = {"LOW": 0, "MEDIUM": 0, "HIGH": 0, "CRITICAL": 0}

        auto_approved_count = 0
        pending_review_count = 0

        for c in claims:
            st = c["final_status"]
            cat = c["expense_category"]
            rt = c["risk_tier"]

            by_status[st] = by_status.get(st, 0) + 1
            by_risk[rt] = by_risk.get(rt, 0) + 1

            if st == "AUTO_APPROVAL":
                auto_approved_count += 1
            elif st in {"PENDING_REVIEW", "PENDING_CLARIFICATION"}:
                pending_review_count += 1

            claimed_dec = Decimal(str(c["claimed_amount"] or "0"))
            eligible_dec = Decimal(str(c["eligible_amount"] or "0"))
            gross_dec = Decimal(str(c["invoice_total"] or "0"))

            total_claimed += claimed_dec
            total_eligible += eligible_dec

            if c.get("approved_amount") is not None:
                approved_dec = Decimal(str(c["approved_amount"]))
                total_approved += approved_dec
                total_savings += max(Decimal("0"), max(claimed_dec, gross_dec) - approved_dec)
            elif st == "AUTO_APPROVAL":
                total_approved += eligible_dec
                total_savings += max(Decimal("0"), max(claimed_dec, gross_dec) - eligible_dec)
            elif st == "REJECTED_BY_REVIEWER":
                total_savings += max(claimed_dec, gross_dec)
            else:
                total_savings += max(Decimal("0"), max(claimed_dec, gross_dec) - eligible_dec)

            confidence_sum += float(c["overall_confidence"] or 0.0)
            risk_sum += int(c["risk_score"] or 0)

            cat_bucket = by_category.setdefault(
                cat, {"count": 0, "claimed_amount": Decimal("0"), "eligible_amount": Decimal("0")}
            )
            cat_bucket["count"] += 1
            cat_bucket["claimed_amount"] += claimed_dec
            cat_bucket["eligible_amount"] += eligible_dec

        return {
            "total_claims": total_claims,
            "auto_approval_count": auto_approved_count,
            "auto_approval_rate": (
                round((auto_approved_count / total_claims) * 100.0, 1) if total_claims else 0.0
            ),
            "pending_review_count": pending_review_count,
            "total_claimed_amount": str(total_claimed.quantize(Decimal("0.01"))),
            "total_eligible_amount": str(total_eligible.quantize(Decimal("0.01"))),
            "total_approved_amount": str(total_approved.quantize(Decimal("0.01"))),
            "policy_savings_amount": str(total_savings.quantize(Decimal("0.01"))),
            "average_confidence": (
                round(confidence_sum / total_claims, 3) if total_claims else 0.0
            ),
            "average_risk_score": round(risk_sum / total_claims, 1) if total_claims else 0.0,
            "by_status": by_status,
            "by_risk_tier": by_risk,
            "by_category": {
                k: {
                    "count": v["count"],
                    "claimed_amount": str(v["claimed_amount"].quantize(Decimal("0.01"))),
                    "eligible_amount": str(v["eligible_amount"].quantize(Decimal("0.01"))),
                }
                for k, v in by_category.items()
            },
        }


@lru_cache(maxsize=2)
def get_repository(db_path: str | None = None) -> ClaimRepository:
    """Return cached singleton ClaimRepository."""
    return ClaimRepository(db_path=db_path)
