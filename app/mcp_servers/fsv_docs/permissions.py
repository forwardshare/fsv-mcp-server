"""
Tool-permissions framework — stub for Phase 0.

Per IMPLEMENTATION_PLAN §4.3a, every tool declares a permission class. In v1
(stdio) the principal is the local OS user; in v2 (HTTP) it'll be the JWT
`sub` + group claims. This stub records the class on the tool and exposes a
`check_permission()` hook that's a pass-through in v1 — the real ACL eval
slots in here in Phase 5.
"""

from __future__ import annotations

import functools
import os
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable


class PermissionClass(str, Enum):
    READ_PUBLIC = "read.public"
    READ_USER_SCOPED = "read.user-scoped"
    SYNTHESIS = "synthesis"
    ADMIN_READ = "admin.read"
    ADMIN_WRITE = "admin.write"


@dataclass(frozen=True)
class Principal:
    """Caller identity. In v1 stdio this is the OS user; in v2 HTTP it's a JWT sub."""

    id: str
    groups: tuple[str, ...] = ()

    @classmethod
    def local(cls) -> "Principal":
        return cls(id=os.environ.get("USER", "stdio-local"), groups=("local",))


TOOL_PERMISSIONS: dict[str, PermissionClass] = {}


def requires_permission(perm: PermissionClass) -> Callable:
    """Decorator: tag a tool with its required permission class.

    Records the binding in TOOL_PERMISSIONS and (in v1) is a pass-through.
    In v2 this will JWT-check the caller against the tool's permission class.
    """

    def decorator(fn: Callable) -> Callable:
        TOOL_PERMISSIONS[fn.__name__] = perm

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            check_permission(Principal.local(), perm, fn.__name__)
            return fn(*args, **kwargs)

        wrapper.__permission_class__ = perm  # type: ignore[attr-defined]
        return wrapper

    return decorator


def check_permission(principal: Principal, perm: PermissionClass, tool_name: str) -> None:
    """Permission check hook. v1 stub: always allow. Real ACL logic lands in Phase 5."""
    # TODO(phase-5): JWT scope check + per-principal rate limits per §4.3a
    return
