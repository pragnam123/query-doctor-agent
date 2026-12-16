from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from prometheus_client import Counter, Histogram

from app.config import get_settings
from app.db import (
    get_app_engine,
    get_sandbox_ddl_engine,
    get_sandbox_ro_engine,
)

AGENT_RUN_DURATION = Histogram(
    "qda_agent_run_duration_seconds",
    "Total duration of a Query Doctor agent investigation run in seconds",
    ["status"],
)
TOOL_ERRORS_TOTAL = Counter(
    "qda_tool_errors_total",
    "Total tool execution errors by tool name",
    ["tool_name"],
)
LLM_TOKENS_TOTAL = Counter(
    "qda_llm_tokens_total",
    "Total LLM tokens consumed by model and token type",
    ["model", "token_type"],
)
PROPOSAL_DECISIONS_TOTAL = Counter(
    "qda_proposal_decisions_total",
    "Total human proposal decisions (approved, rejected, expired)",
    ["decision"],
)

_TELEMETRY_INITIALIZED = False
_SQLALCHEMY_INSTRUMENTED = False


def get_tracer():
    return trace.get_tracer("query-doctor-agent")


def setup_telemetry(app=None, extra_exporter: SpanExporter | None = None) -> TracerProvider:
    global _TELEMETRY_INITIALIZED, _SQLALCHEMY_INSTRUMENTED

    current_provider = trace.get_tracer_provider()
    if not _TELEMETRY_INITIALIZED:
        resource = Resource.create({"service.name": "query-doctor-agent"})
        provider = TracerProvider(resource=resource)

        endpoint = get_settings().otel_exporter_otlp_endpoint.strip()
        if endpoint:
            exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
            provider.add_span_processor(BatchSpanProcessor(exporter))

        if extra_exporter is not None:
            from opentelemetry.sdk.trace.export import SimpleSpanProcessor

            provider.add_span_processor(SimpleSpanProcessor(extra_exporter))

        trace.set_tracer_provider(provider)
        _TELEMETRY_INITIALIZED = True
    else:
        provider = current_provider  # type: ignore[assignment]
        if extra_exporter is not None and isinstance(provider, TracerProvider):
            from opentelemetry.sdk.trace.export import SimpleSpanProcessor

            provider.add_span_processor(SimpleSpanProcessor(extra_exporter))

    if not _SQLALCHEMY_INSTRUMENTED:
        SQLAlchemyInstrumentor().instrument(
            engines=[
                get_app_engine(),
                get_sandbox_ro_engine(),
                get_sandbox_ddl_engine(),
            ],
            tracer_provider=provider,
        )
        _SQLALCHEMY_INSTRUMENTED = True

    if app is not None:
        FastAPIInstrumentor.instrument_app(app)

    return provider  # type: ignore[return-value]
