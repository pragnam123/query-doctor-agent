import json
import logging

from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.agent.runner import run_investigation
from app.logging_config import JsonLogFormatter, current_run_id
from app.main import app
from app.observability.telemetry import setup_telemetry


def test_trace_per_run_includes_llm_tool_and_db_spans():
    exporter = InMemorySpanExporter()
    setup_telemetry(extra_exporter=exporter)

    exporter.clear()
    res = run_investigation("SELECT id, status FROM orders WHERE id = 42")
    spans = exporter.get_finished_spans()

    assert len(spans) > 0
    trace_ids = {
        s.context.trace_id
        for s in spans
        if (s.attributes and s.attributes.get("run_id") == res["run_id"])
        or s.name.startswith(("llm.", "tool."))
    }
    # Check root span + LLM span + tool span + SQLAlchemy DB span exist in the same trace
    root_spans = [
        s
        for s in spans
        if s.name == "agent.run" and s.attributes and s.attributes.get("run_id") == res["run_id"]
    ]
    assert len(root_spans) == 1
    run_trace_id = root_spans[0].context.trace_id

    same_trace_spans = [s for s in spans if s.context.trace_id == run_trace_id]
    same_trace_names = {s.name for s in same_trace_spans}
    assert "agent.run" in same_trace_names
    assert "llm.generate" in same_trace_names
    assert "tool.list_tables" in same_trace_names
    assert "tool.explain_query" in same_trace_names

    # Verify SQLAlchemy DB spans are present in the same trace for both app and sandbox queries
    db_spans = [
        s
        for s in same_trace_spans
        if s.attributes
        and (
            "db.system" in s.attributes
            or "db.system.name" in s.attributes
            or "db.statement" in s.attributes
            or "db.query.text" in s.attributes
        )
    ]
    assert len(db_spans) >= 2, f"Expected DB spans in trace, got span names={same_trace_names}"
    assert len(trace_ids) >= 1


def test_prometheus_metrics_endpoint_exposes_required_metrics():
    client = TestClient(app)
    client.post("/api/runs", json={"sql": "SELECT id FROM orders WHERE id = 42"})

    res = client.get("/metrics")
    assert res.status_code == 200
    body = res.text
    assert "qda_agent_run_duration_seconds" in body
    assert "qda_llm_tokens_total" in body


def test_json_log_formatter_includes_run_id():
    formatter = JsonLogFormatter()
    tok = current_run_id.set("run-abc-123")
    try:
        record = logging.LogRecord(
            name="query_doctor.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello json log",
            args=(),
            exc_info=None,
        )
        raw = formatter.format(record)
        parsed = json.loads(raw)
        assert parsed["run_id"] == "run-abc-123"
        assert parsed["message"] == "hello json log"
        assert parsed["level"] == "INFO"
    finally:
        current_run_id.reset(tok)
