import json
import logging
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

from opentelemetry import trace

current_run_id: ContextVar[str | None] = ContextVar("current_run_id", default=None)


class JsonLogFormatter(logging.Formatter):
    """Formats every log record as single-line JSON including run_id and trace_id."""

    def format(self, record: logging.LogRecord) -> str:
        span = trace.get_current_span()
        ctx = span.get_span_context() if span else None
        trace_id = (
            format(ctx.trace_id, "032x") if ctx and ctx.is_valid else None
        )
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "run_id": getattr(record, "run_id", None) or current_run_id.get(),
            "trace_id": trace_id,
            "message": record.getMessage(),
        }
        event = getattr(record, "event", None)
        if event is not None:
            payload["event"] = event
        extra_data = getattr(record, "extra_data", None)
        if isinstance(extra_data, dict):
            payload["data"] = extra_data
        return json.dumps(payload, default=str)


def configure_json_logging(level_name: str = "INFO") -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    for noisy in ("uvicorn.access", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
