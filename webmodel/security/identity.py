"""Who is calling: principals, roles, API-key authentication."""
from __future__ import annotations

import contextvars
from dataclasses import dataclass

from ..config import settings

ROLE_RANK = {"viewer": 0, "operator": 1, "admin": 2}


@dataclass(frozen=True)
class Principal:
    user_id: str
    name: str
    tenant: str
    role: str

    def require(self, role: str):
        if ROLE_RANK.get(self.role, -1) < ROLE_RANK[role]:
            raise PermissionError(f"requires role {role}; you are {self.role}")

    @property
    def label(self) -> str:
        return f"{self.name}({self.user_id})"

LOCAL_ADMIN = Principal("local", "local", "default", "admin")

_current: contextvars.ContextVar[Principal | None] = contextvars.ContextVar("wm_principal", default=None)


def set_principal(p: Principal | None):
    return _current.set(p)


def reset_principal(token) -> None:
    """Undo a set_principal(): pass the token it returned."""
    _current.reset(token)


def current() -> Principal:
    p = _current.get()
    if p is None:
        raise PermissionError("not authenticated")
    return p


def authenticate(db, authorization: str | None) -> Principal | None:
    """Bearer key -> Principal. Legacy WM_API_TOKEN maps to an admin of tenant 'default'."""
    s = settings()
    if authorization and authorization.lower().startswith("bearer "):
        key = authorization[7:].strip()
        if s.legacy_token and _const_eq(key, s.legacy_token):
            return Principal("legacy", "api-token", "default", "admin")
        u = db.user_by_key(key)
        if u:
            return Principal(u["id"], u["name"], u["tenant"], u["role"])
        return None
    if s.dev_mode and not s.legacy_token and db.count_users() == 0:
        return LOCAL_ADMIN  # explicit dev mode only
    return None


def _const_eq(a: str, b: str) -> bool:
    import hmac
    return hmac.compare_digest(a.encode(), b.encode())
