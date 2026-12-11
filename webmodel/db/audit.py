"""The audit log: append and search."""
from __future__ import annotations

import json
import time


class AuditMixin:
    """The audit log: append and search."""

    def search_audit(self, tenant: str, q: str | None = None, event: str | None = None, user: str | None = None,
                     since: float | None = None, until: float | None = None, run_id: str | None = None,
                     session_id: str | None = None, limit: int = 100, offset: int = 0) -> dict:
        where, args = "tenant=?", [tenant]
        for col, val in (("event", event), ("run_id", run_id), ("session_id", session_id)):
            if val:
                where += f" AND {col}=?"
                args.append(val)
        if user:
            where += " AND user LIKE ?"
            args.append(f"%{user}%")
        if q:
            where += " AND (detail LIKE ? OR event LIKE ? OR user LIKE ?)"
            args += [f"%{q}%"] * 3
        if since:
            where += " AND ts>=?"
            args.append(since)
        if until:
            where += " AND ts<=?"
            args.append(until)
        total = self.q(f"SELECT COUNT(*) c FROM audit WHERE {where}", tuple(args))[0]["c"]
        rows = self.q(f"SELECT * FROM audit WHERE {where} ORDER BY id DESC LIMIT ? OFFSET ?", tuple(args) + (limit, offset))
        events = [r["event"] for r in self.q("SELECT DISTINCT event FROM audit WHERE tenant=? ORDER BY event", (tenant,))]
        return {"total": total, "events": events,
                "items": [{**dict(r), "detail": json.loads(r["detail"] or "{}")} for r in rows]}

    def audit(self, tenant, user, event, detail=None, session_id=None, run_id=None):
        self.x("INSERT INTO audit (ts,tenant,user,session_id,run_id,event,detail) VALUES (?,?,?,?,?,?,?)",
               (time.time(), tenant, user, session_id, run_id, event,
                json.dumps(detail or {}, ensure_ascii=False, default=str)[:20000]))

    def list_audit(self, tenant: str, limit: int = 200, session_id: str | None = None, run_id: str | None = None,
                   since: float | None = None) -> list[dict]:
        sql, args = "SELECT * FROM audit WHERE tenant=?", [tenant]
        for col, val in (("session_id", session_id), ("run_id", run_id)):
            if val:
                sql += f" AND {col}=?"
                args.append(val)
        if since:
            sql += " AND ts>=?"
            args.append(since)
        rows = self.q(sql + " ORDER BY id DESC LIMIT ?", tuple(args) + (limit,))
        return [{**dict(r), "detail": json.loads(r["detail"] or "{}")} for r in rows]
