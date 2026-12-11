"""Approval requests and their decisions."""
from __future__ import annotations

import json
import time

from .util import new_id


class ApprovalsMixin:
    """Approval requests and their decisions."""

    def search_approvals(self, tenant: str, status: str | None = None, limit: int = 50, offset: int = 0) -> dict:
        where, args = "tenant=?", [tenant]
        if status == "decided":
            where += " AND status!='pending'"
        elif status:
            where += " AND status=?"
            args.append(status)
        total = self.q(f"SELECT COUNT(*) c FROM approvals WHERE {where}", tuple(args))[0]["c"]
        out = []
        for r in self.q("SELECT id,user,session_id,run_id,page_id,url,step,element,reason,status,decided_by,decided,note,created,"
                        f"shot IS NOT NULL AS has_shot FROM approvals WHERE {where} ORDER BY created DESC LIMIT ? OFFSET ?",
                        tuple(args) + (limit, offset)):
            d = dict(r)
            d["step"], d["element"] = json.loads(d["step"]), json.loads(d["element"])
            out.append(d)
        return {"total": total, "items": out}

    def create_approval(self, **kw) -> str:
        aid = new_id("a", 9)
        kw = {**kw, "id": aid, "status": "pending", "created": time.time()}
        for k in ("step", "element"):
            kw[k] = json.dumps(kw.get(k), ensure_ascii=False)
        cols = ",".join(kw)
        self.x(f"INSERT INTO approvals ({cols}) VALUES ({','.join('?' * len(kw))})", tuple(kw.values()))
        return aid

    def get_approval(self, tenant: str, aid: str) -> dict | None:
        r = self.q("SELECT * FROM approvals WHERE id=? AND tenant=?", (aid, tenant))
        if not r:
            return None
        d = dict(r[0])
        d["step"], d["element"] = json.loads(d["step"]), json.loads(d["element"])
        return d

    def decide_approval(self, tenant: str, aid: str, status: str, by: str, note: str = "") -> dict:
        if status not in ("approved", "rejected", "used", "expired"):
            raise ValueError("bad status")
        n = self.x("UPDATE approvals SET status=?, decided_by=COALESCE(?,decided_by), decided=?, note=COALESCE(?,note) "
                   "WHERE id=? AND tenant=? AND status IN ('pending','approved')",
                   (status, by or None, time.time(), note or None, aid, tenant))
        if not n:
            raise ValueError("approval not found or already decided")
        return self.get_approval(tenant, aid)

    def expire_session_approvals(self, tenant: str, session_id: str) -> int:
        return self.x("UPDATE approvals SET status='expired', decided=? WHERE tenant=? AND session_id=? "
                      "AND status IN ('pending','approved')", (time.time(), tenant, session_id))

    def list_approvals(self, tenant: str, status: str | None = "pending", limit: int = 100) -> list[dict]:
        sql = "SELECT id,user,session_id,run_id,page_id,url,step,element,reason,status,decided_by,created FROM approvals WHERE tenant=?"
        args: tuple = (tenant,)
        if status:
            sql += " AND status=?"
            args += (status,)
        out = []
        for r in self.q(sql + " ORDER BY created DESC LIMIT ?", args + (limit,)):
            d = dict(r)
            d["step"], d["element"] = json.loads(d["step"]), json.loads(d["element"])
            out.append(d)
        return out
