"""Deterministic GSTIN validation, Modulo-36 checksum, and SQLite mock taxpayer registry tool."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from expense_claim_agent.config import settings

GSTIN_REGEX = re.compile(r"^([0-9]{2})[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z([0-9A-Z]{1})$")
CHARSET_36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

INDIAN_STATE_CODES: dict[str, str] = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "25": "Daman & Diu",
    "26": "Dadra & Nagar Haveli",
    "27": "Maharashtra",
    "28": "Andhra Pradesh (Old)",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman & Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
    "99": "Centre Jurisdiction",
}

BASE_DIR = Path(__file__).resolve().parents[3]


def compute_gstin_check_digit(first_14: str) -> str:
    """Compute official Indian GSTIN 15th character using Modulo-36 weighted Luhn algorithm."""
    cleaned = first_14.strip().upper()[:14]
    factor = 1
    total = 0
    for ch in cleaned:
        code_point = CHARSET_36.index(ch)
        addend = factor * code_point
        factor = 2 if factor == 1 else 1
        addend = (addend // 36) + (addend % 36)
        total += addend
    remainder = total % 36
    check_code_point = (36 - remainder) % 36
    return CHARSET_36[check_code_point]


def _make_valid_gstin(prefix_14: str) -> str:
    return prefix_14 + compute_gstin_check_digit(prefix_14)


SEED_GSTIN_RECORDS: list[tuple[str, str, str, str]] = [
    # Datasheet worked example + canonical test fixtures
    ("27AABCS1234F1Z5", "Hotel Sunrise Pvt Ltd", "Active", "27"),
    (_make_valid_gstin("27AABCS1234F1Z"), "Hotel Sunrise Pvt Ltd", "Active", "27"),
    ("29ABCDE1234F1Z5", "Taj Residency Hospitality Pvt Ltd", "Active", "29"),
    ("22AAAAA0000A1Z5", "ABC Hotel & Suites Pvt Ltd", "Active", "22"),
    (_make_valid_gstin("29AAACB5343E1Z"), "ITC Hotels Limited", "Active", "29"),
    (_make_valid_gstin("27AAACI1195H1Z"), "InterGlobe Aviation Ltd", "Active", "27"),
    # Inactive / fraudulent vendor fixtures for compliance testing
    ("07AABCF9999K1Z2", "Metro Grand Hospitality Pvt Ltd", "Cancelled", "07"),
    ("36AABCS8888M1Z9", "Deccan Suites Pvt Ltd", "Suspended", "36"),
]


def _resolve_db_path(db_path: str | Path | None = None) -> Path:
    if db_path is not None:
        resolved = Path(db_path)
    else:
        url = settings.database_url
        raw = url[len("sqlite:///") :] if url.startswith("sqlite:///") else url
        resolved = Path(raw)
        if not resolved.is_absolute():
            resolved = (BASE_DIR / resolved).resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    return resolved


def ensure_gstin_registry(db_path: str | Path | None = None) -> Path:
    """Create and seed the SQLite mock GSTIN taxpayer registry table if needed."""
    target = _resolve_db_path(db_path)
    with sqlite3.connect(str(target), timeout=20.0) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS gstin_registry (
                gstin TEXT PRIMARY KEY,
                legal_name TEXT NOT NULL,
                status TEXT NOT NULL,
                state_code TEXT NOT NULL,
                state_name TEXT NOT NULL
            )
            """
        )
        count = conn.execute("SELECT COUNT(*) FROM gstin_registry").fetchone()[0]
        if count == 0:
            conn.executemany(
                """
                INSERT OR IGNORE INTO gstin_registry
                (gstin, legal_name, status, state_code, state_name)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (g, name, st, sc, INDIAN_STATE_CODES.get(sc, "Unknown"))
                    for g, name, st, sc in SEED_GSTIN_RECORDS
                ],
            )
    return target


def register_mock_gstin(
    gstin: str,
    legal_name: str,
    status: str = "Active",
    db_path: str | Path | None = None,
) -> None:
    """Upsert a taxpayer entry into the mock GSTIN registry (useful for admin & tests)."""
    cleaned = gstin.strip().upper()
    sc = cleaned[:2]
    target = ensure_gstin_registry(db_path)
    with sqlite3.connect(str(target), timeout=20.0) as conn:
        conn.execute(
            """
            INSERT INTO gstin_registry (gstin, legal_name, status, state_code, state_name)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(gstin) DO UPDATE SET
                legal_name=excluded.legal_name,
                status=excluded.status,
                state_code=excluded.state_code,
                state_name=excluded.state_name
            """,
            (cleaned, legal_name, status, sc, INDIAN_STATE_CODES.get(sc, "Unknown")),
        )


def gstin_lookup(gstin: str, db_path: str | Path | None = None) -> dict[str, Any]:
    """Deterministic tool looking up a GSTIN's format, checksum, and mock registry status."""
    cleaned = gstin.strip().upper()
    match = GSTIN_REGEX.match(cleaned)
    if not match:
        return {
            "gstin": cleaned,
            "valid": False,
            "format_valid": False,
            "checksum_valid": False,
            "in_registry": False,
            "status": "Invalid Format",
            "legal_name": None,
            "state_code": cleaned[:2] if len(cleaned) >= 2 else None,
            "state_name": None,
        }

    state_code = match.group(1)
    if state_code not in INDIAN_STATE_CODES:
        return {
            "gstin": cleaned,
            "valid": False,
            "format_valid": False,
            "checksum_valid": False,
            "in_registry": False,
            "status": "Invalid State Code",
            "legal_name": None,
            "state_code": state_code,
            "state_name": None,
        }

    expected_check = compute_gstin_check_digit(cleaned[:14])
    checksum_valid = cleaned[14] == expected_check

    target = ensure_gstin_registry(db_path)
    with sqlite3.connect(str(target), timeout=20.0) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM gstin_registry WHERE gstin = ?", (cleaned,)).fetchone()

    if row is not None:
        reg_status = row["status"]
        return {
            "gstin": cleaned,
            "valid": reg_status == "Active",
            "format_valid": True,
            "checksum_valid": checksum_valid,
            "in_registry": True,
            "status": reg_status,
            "legal_name": row["legal_name"],
            "state_code": row["state_code"],
            "state_name": row["state_name"],
        }

    return {
        "gstin": cleaned,
        "valid": checksum_valid,
        "format_valid": True,
        "checksum_valid": checksum_valid,
        "in_registry": False,
        "status": "Unregistered" if checksum_valid else "Checksum Mismatch",
        "legal_name": None,
        "state_code": state_code,
        "state_name": INDIAN_STATE_CODES[state_code],
    }
