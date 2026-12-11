"""Scheduled jobs."""
from __future__ import annotations

import json
import time

from .util import new_id


class SchedulesMixin:
    """Scheduled jobs."""

    def put_schedule(self, tenant, name, kind, target, params, cron, user, next_run) -> str:
        sid = new_id("sch", 6)
        self.x("INSERT INTO schedules VALUES (?,?,?,?,?,?,?,1,NULL,?,NULL,?,?)",
               (sid, tenant, name, kind, target, json.dumps(params or {}, ensure_ascii=False), cron, next_run, user, time.time()))
        return sid

    def list_schedules(self, tenant: str | None = None) -> list[dict]:
        rows = self.q("SELECT * FROM schedules" + (" WHERE tenant=?" if tenant else ""), (tenant,) if tenant else ())
        return [{**dict(r), "params": json.loads(r["params"] or "{}")} for r in rows]

    def update_schedule(self, sid: str, **kw):
        sets = ",".join(f"{k}=?" for k in kw)
        self.x(f"UPDATE schedules SET {sets} WHERE id=?", (*kw.values(), sid))

    def delete_schedule(self, tenant: str, sid: str) -> bool:
        return self.x("DELETE FROM schedules WHERE id=? AND tenant=?", (sid, tenant)) > 0
