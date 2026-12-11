"""Service-wide settings changed at runtime (for example the network policy)."""
from __future__ import annotations

import json
import time


class ServiceSettingsMixin:
    """Service-wide settings changed at runtime (for example the network policy)."""

    def get_setting(self, key: str) -> dict | None:
        r = self.q("SELECT * FROM settings WHERE key=?", (key,))
        return {"value": json.loads(r[0]["value"]), "updated": r[0]["updated"], "updated_by": r[0]["updated_by"]} if r else None

    def put_setting(self, key: str, value, by: str) -> None:
        self.x("INSERT INTO settings(key,value,updated,updated_by) VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
               "value=excluded.value, updated=excluded.updated, updated_by=excluded.updated_by",
               (key, json.dumps(value, ensure_ascii=False), time.time(), by))

    def delete_setting(self, key: str) -> bool:
        return self.x("DELETE FROM settings WHERE key=?", (key,)) > 0
