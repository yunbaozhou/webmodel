"""Who is calling: principals, roles, API-key authentication."""
from __future__ import annotations

import contextvars
from dataclasses import dataclass

from ..config import settings

# An agent key does an operator's work for the person who owns it; it can never approve or change settings.
ROLE_RANK = {"viewer": 0, "agent": 1, "operator": 1, "admin": 2}


@dataclass(frozen=True)
class Principal:
    user_id: str
    name: str
    tenant: str
    role: str
    owner: str | None = None        # agent keys: the user id of the person this agent works for

    def require(self, role: str):
        if ROLE_RANK.get(self.role, -1) < ROLE_RANK[role]:
            raise PermissionError(f"requires role {role}; you are {self.role}")

    @property
    def is_agent(self) -> bool:
        return self.role == "agent"

    @property
    def account(self) -> str:
        """The person behind this key: the owner for an agent key, the user itself otherwise."""
        return self.owner or self.user_id

    def require_person(self, what: str = "this"):
        if self.is_agent:
            raise PermissionError(f"an agent key cannot do {what}; its owner does it in the console")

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
            return Principal(u["id"], u["name"], u["tenant"], u["role"], u.get("owner"))
        return None
    if s.dev_mode and not s.legacy_token and db.count_users() == 0:
        return LOCAL_ADMIN  # explicit dev mode only
    return None


def _const_eq(a: str, b: str) -> bool:
    import hmac
    return hmac.compare_digest(a.encode(), b.encode())
