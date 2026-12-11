"""Encrypted secrets and per-site login configuration."""
from __future__ import annotations

import json
import time


class CredentialsMixin:
    """Encrypted secrets and per-site login configuration."""

    def put_secret(self, tenant, name, blob: bytes, user):
        self.x("INSERT OR REPLACE INTO secrets VALUES (?,?,?,?,?)", (tenant, name, blob, user, time.time()))

    def get_secret(self, tenant, name) -> bytes | None:
        r = self.q("SELECT value FROM secrets WHERE tenant=? AND name=?", (tenant, name))
        return r[0]["value"] if r else None

    def list_secrets(self, tenant) -> list[dict]:
        return [dict(r) for r in self.q("SELECT name, created_by, created FROM secrets WHERE tenant=?", (tenant,))]

    def delete_secret(self, tenant, name) -> bool:
        return self.x("DELETE FROM secrets WHERE tenant=? AND name=?", (tenant, name)) > 0

    def put_site(self, tenant, host, config: dict):
        self.x("INSERT OR REPLACE INTO sites VALUES (?,?,?)", (tenant, host.lower(), json.dumps(config, ensure_ascii=False)))

    def get_site(self, tenant, host) -> dict | None:
        r = self.q("SELECT config FROM sites WHERE tenant=? AND host=?", (tenant, host.lower()))
        return json.loads(r[0]["config"]) if r else None

    def list_sites(self, tenant) -> list[dict]:
        return [{"host": r["host"], **json.loads(r["config"])} for r in self.q("SELECT * FROM sites WHERE tenant=?", (tenant,))]
