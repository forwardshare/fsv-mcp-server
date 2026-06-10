"""
OTel + Sentry init.

stdio servers MUST log to stderr — stdout is the
JSON-RPC channel and `print()` will corrupt the protocol. Logging is bound to
sys.stderr here for every consumer.

Per §4.6, every `tools/call` produces an OTel span. Sentry receives traces via
its OTLP endpoint (https://docs.sentry.io/concepts/otlp/sentry-with-otel/) and
the MCP integration auto-instruments FastMCP tool dispatch
(https://docs.sentry.io/ai/monitoring/mcp/getting-started/).
"""

from __future__ import annotations

import logging
import sys
from typing import Any

_initialized = False


def configure_stderr_logging(level: str = "INFO") -> None:
    """Bind root logger to stderr. MUST be called before any logging.* in stdio mode."""
    root = logging.getLogger()
    root.handlers.clear()
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-5s [%(name)s] %(message)s")
    )
    root.addHandler(handler)
    root.setLevel(level)

    # pypdf logs noisy "wrong pointing object" warnings for malformed-but-readable
    # PDFs (xref table quirks). Harmless — text extraction still works.
    logging.getLogger("pypdf").setLevel(logging.ERROR)


def init_sentry(dsn: str | None, environment: str, traces_sample_rate: float) -> None:
    if not dsn:
        return
    import sentry_sdk

    # Sentry MCP integration auto-instruments FastMCP tool dispatch
    # https://docs.sentry.io/ai/monitoring/mcp/getting-started/
    integrations = []
    try:
        from sentry_sdk.integrations.mcp import McpIntegration  # type: ignore

        integrations.append(McpIntegration())
    except ImportError:
        # Older sentry-sdk versions — fall back to manual span instrumentation
        pass

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        traces_sample_rate=traces_sample_rate,
        send_default_pii=False,
        integrations=integrations,
    )


def init_otel(
    *,
    service_name: str,
    otlp_endpoint: str | None,
    otlp_headers: dict[str, str] | None = None,
) -> None:
    """Wire the OTel SDK with an OTLP HTTP exporter (Sentry OTLP ingest by default)."""
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import SERVICE_NAME, Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({SERVICE_NAME: service_name}))
    if otlp_endpoint:
        exporter = OTLPSpanExporter(endpoint=otlp_endpoint, headers=otlp_headers or {})
        provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)


def init_observability(settings: Any) -> None:
    """Idempotent one-shot init called from server entrypoint."""
    global _initialized
    if _initialized:
        return
    configure_stderr_logging(settings.LOG_LEVEL)
    init_sentry(
        dsn=settings.SENTRY_DSN,
        environment=settings.ENVIRONMENT,
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
    )
    init_otel(
        service_name=settings.OTEL_SERVICE_NAME,
        otlp_endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT,
        otlp_headers=_parse_otlp_headers(settings.OTEL_EXPORTER_OTLP_HEADERS),
    )
    _initialized = True


def _parse_otlp_headers(raw: str | None) -> dict[str, str]:
    """Parse `k1=v1,k2=v2` env-style header strings."""
    if not raw:
        return {}
    out: dict[str, str] = {}
    for pair in raw.split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            out[k.strip()] = v.strip()
    return out
