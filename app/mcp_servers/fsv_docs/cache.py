"""
CacheBackend interface + v1 implementations.

Per IMPLEMENTATION_PLAN §4.3, the cache key includes principal scope, allowed
source scopes, policy version, redaction policy hash, and source revision id —
so the same query from different principals never collides. v1 ships exact-match
only; semantic cache is deferred to v2 (§Phase 8).

Two backends:
  - SqliteCache: v1b power-user mode, zero infra
  - RedisCache: v1a dev mode, shared Docker Compose service
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


def make_cache_key(
    tool_name: str,
    args: dict[str, Any],
    *,
    principal_scope: str,
    allowed_source_scopes: tuple[str, ...] = (),
    policy_version: str = "v0",
    redaction_policy_hash: str = "",
    source_revision_id: str = "",
) -> str:
    """Compose a permission-aware cache key per §4.3."""
    canonical = json.dumps(
        {
            "tool": tool_name,
            "args": args,
            "principal": principal_scope,
            "scopes": sorted(allowed_source_scopes),
            "policy_version": policy_version,
            "redaction_hash": redaction_policy_hash,
            "rev": source_revision_id,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class CacheBackend(ABC):
    """Abstract cache backend — both tiers (exact and, later, semantic) implement this."""

    @abstractmethod
    def get(self, key: str) -> str | None: ...

    @abstractmethod
    def set(self, key: str, value: str, *, ttl_seconds: int) -> None: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...


class SqliteCache(CacheBackend):
    """v1b power-user backend — single-file SQLite, no infra."""

    def __init__(self, db_path: str | Path) -> None:
        self._path = str(db_path)
        Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS cache "
                "(key TEXT PRIMARY KEY, value TEXT NOT NULL, expires_at REAL NOT NULL)"
            )

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path, isolation_level=None)

    def get(self, key: str) -> str | None:
        with self._conn() as c:
            row = c.execute(
                "SELECT value, expires_at FROM cache WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return None
        value, expires_at = row
        if expires_at < time.time():
            self.delete(key)
            return None
        return value

    def set(self, key: str, value: str, *, ttl_seconds: int) -> None:
        expires_at = time.time() + ttl_seconds
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO cache (key, value, expires_at) VALUES (?, ?, ?)",
                (key, value, expires_at),
            )

    def delete(self, key: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM cache WHERE key = ?", (key,))


class RedisCache(CacheBackend):
    """v1a dev-mode backend — shared Redis from docker-compose."""

    def __init__(self, url: str) -> None:
        import redis  # lazy import — v1b doesn't need redis installed

        self._client = redis.Redis.from_url(url, decode_responses=True)

    def get(self, key: str) -> str | None:
        return self._client.get(key)

    def set(self, key: str, value: str, *, ttl_seconds: int) -> None:
        self._client.setex(key, ttl_seconds, value)

    def delete(self, key: str) -> None:
        self._client.delete(key)


def build_cache(backend: str, *, sqlite_path: str, redis_url: str) -> CacheBackend:
    """Factory — `FSV_CACHE_BACKEND=sqlite|redis` selects v1b vs v1a."""
    if backend == "redis":
        return RedisCache(redis_url)
    if backend == "sqlite":
        return SqliteCache(sqlite_path)
    raise ValueError(f"Unknown cache backend: {backend!r}")
