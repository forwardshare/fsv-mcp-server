"""
FSV Context MCP server — stdio entrypoint.

Same retrieval pattern as fsv-mcp-demo (SKLearnVectorStore over an ingested
parquet), with three additions:
  - per-user OAuth (refresh token in OS keychain) instead of service account
  - OTel + Sentry tracing on every tool call (4.6)
  - tool-permissions framework stub (4.3a)

stdio only: logs go to stderr (4.1), JSON-RPC owns stdout.

Run:
  1. python -m app.mcp_servers.fsv_docs.oauth     # one-shot consent
  2. python -m app.mcp_servers.fsv_docs.ingest    # build vectorstore
  3. python -m app.mcp_servers.fsv_docs.server    # serve over stdio
"""

from __future__ import annotations

import json
import logging

import sentry_sdk
from langchain_community.vectorstores import SKLearnVectorStore
from langchain_openai import OpenAIEmbeddings
from mcp.server.fastmcp import FastMCP
from opentelemetry import trace

from app.config import get_settings
from app.mcp_servers.fsv_docs.cache import build_cache, make_cache_key
from app.mcp_servers.fsv_docs.observability import init_observability
from app.mcp_servers.fsv_docs.permissions import (
    PermissionClass,
    Principal,
    requires_permission,
)

settings = get_settings()
init_observability(settings)
log = logging.getLogger("fsv_context")
tracer = trace.get_tracer("fsv_context")

mcp = FastMCP("FSV-Docs-MCP")

_vectorstore = SKLearnVectorStore(
    embedding=OpenAIEmbeddings(
        model=settings.EMBEDDING_MODEL,
        api_key=settings.OPENAI_API_KEY,
    ),
    persist_path=settings.FSV_VECTORSTORE_PATH,
    serializer="parquet",
)
_retriever = _vectorstore.as_retriever(search_kwargs={"k": settings.FSV_SEARCH_K})

_cache = build_cache(
    settings.FSV_CACHE_BACKEND,
    sqlite_path=settings.FSV_CACHE_SQLITE_PATH,
    redis_url=settings.FSV_CACHE_REDIS_URL,
)


def _principal_scope() -> str:
    return Principal.local().id


@mcp.tool()
@requires_permission(PermissionClass.READ_PUBLIC)
def search_fsv_docs(query: str) -> str:
    """
    Search FSV internal documentation from Google Drive.

    ALWAYS use this tool before answering any question about:
    - Forward Share Ventures (FSV), its ventures, team, or strategy
    - FSV Network, FSV Achieve, FSV Studio, FSV Capital
    - ICPs (N1-N6, A1-A9), the Flywheel model, pricing, onboarding
    - Any FSV process, playbook, or internal terminology

    Do NOT answer FSV questions from memory — always search first.
    """
    with sentry_sdk.start_transaction(
        op="mcp.tool", name="tool.search_fsv_docs"
    ) as txn, tracer.start_as_current_span("tool.search_fsv_docs") as span:
        txn.set_tag("tool.name", "search_fsv_docs")
        txn.set_tag("mcp.principal", _principal_scope())
        span.set_attribute("tool.name", "search_fsv_docs")
        span.set_attribute("mcp.principal", _principal_scope())

        key = make_cache_key(
            "search_fsv_docs",
            {"query": query, "k": settings.FSV_SEARCH_K},
            principal_scope=_principal_scope(),
            policy_version=settings.FSV_POLICY_VERSION,
        )

        cached = _cache.get(key)
        if cached is not None:
            span.set_attribute("cache.tier", "exact")
            span.set_attribute("cache.hit", True)
            txn.set_data("cache.hit", True)
            return cached

        span.set_attribute("cache.tier", "exact")
        span.set_attribute("cache.hit", False)
        txn.set_data("cache.hit", False)

        docs = _retriever.invoke(query)
        span.set_attribute("retriever.result_count", len(docs))
        txn.set_data("retriever.result_count", len(docs))

        if not docs:
            result = "No relevant FSV documentation found for that query."
        else:
            result = "\n\n".join(
                f"==DOC {i + 1}: {d.metadata.get('title', 'Untitled')}==\n{d.page_content}"
                for i, d in enumerate(docs)
            )

        _cache.set(key, result, ttl_seconds=settings.FSV_CACHE_TTL_SECONDS)
        return result


@mcp.resource("docs://fsv/index")
def list_fsv_docs() -> str:
    """List all indexed FSV documentation titles."""
    titles = {
        (m or {}).get("title", "Untitled")
        for m in (_vectorstore._metadatas or [])
    }
    return "\n".join(sorted(titles))


@mcp.resource("docs://fsv/permissions")
def list_tool_permissions() -> str:
    """Inspect tool → permission-class bindings (debug surface for §4.3a stub)."""
    from app.mcp_servers.fsv_docs.permissions import TOOL_PERMISSIONS

    return json.dumps({k: v.value for k, v in TOOL_PERMISSIONS.items()}, indent=2)


if __name__ == "__main__":
    log.info("Starting FSV-Docs-MCP (stdio)")
    mcp.run(transport="stdio")
