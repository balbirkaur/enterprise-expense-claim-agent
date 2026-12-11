"""Structured logging, correlation IDs, and execution timing utilities."""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from expense_claim_agent.config import settings

correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="-")


def set_correlation_id(cid: str | None = None) -> str:
    """Set or generate a correlation ID for the current execution context."""
    value = cid or str(uuid.uuid4())
    correlation_id_ctx.set(value)
    return value


def get_correlation_id() -> str:
    """Retrieve the active correlation ID."""
    return correlation_id_ctx.get()


class EnterpriseFormatter(logging.Formatter):
    """Formats logs either as structured JSON or readable key-value lines."""

    def __init__(self, json_output: bool = False) -> None:
        super().__init__()
        self.json_output = json_output

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.now(UTC).isoformat()
        cid = get_correlation_id()
        extra_data: dict[str, Any] = getattr(record, "structured", {})

        if self.json_output:
            payload: dict[str, Any] = {
                "timestamp": ts,
                "level": record.levelname,
                "logger": record.name,
                "correlation_id": cid,
                "message": record.getMessage(),
                **extra_data,
            }
            if record.exc_info:
                payload["exception"] = self.formatException(record.exc_info)
            return json.dumps(payload, default=str)

        extra_str = ""
        if extra_data:
            pairs = " ".join(f"{k}={v}" for k, v in extra_data.items())
            extra_str = f" | {pairs}"
        base = f"{ts} [{record.levelname}] [{cid}] {record.name}: {record.getMessage()}{extra_str}"
        if record.exc_info:
            base = f"{base}\n{self.formatException(record.exc_info)}"
        return base


_configured = False


def configure_logging() -> None:
    """Configure root package logger once."""
    global _configured
    if _configured:
        return
    root_logger = logging.getLogger("expense_claim_agent")
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    root_logger.setLevel(level)
    if not root_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(EnterpriseFormatter(json_output=settings.log_json))
        root_logger.addHandler(handler)
    root_logger.propagate = False
    _configured = True


def get_logger(name: str) -> logging.Logger:
    """Return a configured enterprise logger."""
    configure_logging()
    if not name.startswith("expense_claim_agent"):
        name = f"expense_claim_agent.{name}"
    return logging.getLogger(name)


@contextmanager
def timed_stage(
    stage_name: str,
    timings: dict[str, float] | None = None,
    logger: logging.Logger | None = None,
) -> Generator[None, None, None]:
    """Measure elapsed milliseconds for a workflow stage and log completion."""
    start = time.perf_counter()
    active_logger = logger or get_logger("workflow")
    try:
        yield
    finally:
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        if timings is not None:
            timings[stage_name] = elapsed_ms
        active_logger.info(
            f"Completed stage '{stage_name}' in {elapsed_ms}ms",
            extra={"structured": {"stage": stage_name, "duration_ms": elapsed_ms}},
        )
