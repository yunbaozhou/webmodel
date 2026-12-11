"""Users and their API keys (stored hashed)."""
from __future__ import annotations

import secrets
import time

from .schema import ROLES
from .util import hash_key, new_id


class UsersMixin:
    """Users and their API keys (stored hashed)."""

    def create_user(self, name: str, role: str, tenant: str = "default") -> tuple[dict, str]:
        if role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        key = "wm_" + secrets.token_urlsafe(32)
        uid = new_id("u", 8)
        self.x("INSERT INTO users VALUES (?,?,?,?,?,?,0)", (uid, name, tenant, role, hash_key(key), time.time()))
        return {"id": uid, "name": name, "tenant": tenant, "role": role}, key

    def user_by_key(self, key: str) -> dict | None:
        r = self.q("SELECT * FROM users WHERE key_hash=? AND disabled=0", (hash_key(key),))
        return dict(r[0]) if r else None

    def list_users(self, tenant: str | None = None) -> list[dict]:
        rows = self.q("SELECT id,name,tenant,role,created,disabled FROM users" +
                      (" WHERE tenant=?" if tenant else ""), (tenant,) if tenant else ())
        return [dict(r) for r in rows]

    def disable_user(self, uid: str, tenant: str | None = None) -> bool:
        if tenant:
            return self.x("UPDATE users SET disabled=1 WHERE id=? AND tenant=?", (uid, tenant)) > 0
        return self.x("UPDATE users SET disabled=1 WHERE id=?", (uid,)) > 0

    def rotate_key(self, uid: str, tenant: str | None = None) -> str:
        key = "wm_" + secrets.token_urlsafe(32)
        sql, args = "UPDATE users SET key_hash=? WHERE id=?", [hash_key(key), uid]
        if tenant:
            sql, args = sql + " AND tenant=?", args + [tenant]
        if not self.x(sql, tuple(args)):
            raise ValueError("no such user")
        return key

    def count_users(self) -> int:
        return self.q("SELECT COUNT(*) c FROM users")[0]["c"]
