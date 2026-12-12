"""Run records: workflow runs, and the history of ad-hoc sessions (kind 'session')."""
from __future__ import annotations

import json
import time

from .util import new_id


class RunsMixin:
    """Run records: workflow runs, and the history of ad-hoc sessions (kind 'session')."""

    def create_run(self, tenant, user, kind, ref, params) -> str:
        rid = new_id("r", 9)
        self.x("INSERT INTO runs (id,tenant,user,kind,ref,status,params,created) VALUES (?,?,?,?,?,?,?,?)",
               (rid, tenant, user, kind, ref, "queued", json.dumps(params, ensure_ascii=False), time.time()))
        return rid

    def update_run(self, rid: str, **kw):
        if "result" in kw and not isinstance(kw["result"], str):
            kw["result"] = json.dumps(kw["result"], ensure_ascii=False, default=str)
        sets = ",".join(f"{k}=?" for k in kw)
        self.x(f"UPDATE runs SET {sets} WHERE id=?", (*kw.values(), rid))

    def get_run(self, tenant: str | None, rid: str) -> dict | None:
        r = self.q("SELECT * FROM runs WHERE id=?" + (" AND tenant=?" if tenant else ""),
                   (rid, tenant) if tenant else (rid,))
        if not r:
            return None
        d = dict(r[0])
        for k in ("params", "result"):
            if d.get(k):
                try:
                    d[k] = json.loads(d[k])
                except Exception:
                    pass
        return d

    def list_runs(self, tenant: str, limit: int = 50, status: str | None = None) -> list[dict]:
        sql = "SELECT id,user,kind,ref,status,error,created,started,finished,trace FROM runs WHERE tenant=? AND kind!='session'"
        args: tuple = (tenant,)
        if status:
            sql += " AND status=?"
            args += (status,)
        return [dict(r) for r in self.q(sql + " ORDER BY created DESC LIMIT ?", args + (limit,))]

    @staticmethod
    def _filters(where: str, args: list, *, user=None, site=None, since=None, until=None, status=None) -> tuple[str, list]:
        """The filters every list of runs shares: who, which site (host in the address), when, which status."""
        if user:
            where += " AND user LIKE ?"
            args.append(f"%{user}%")
        if site:
            where += " AND ref LIKE ?"
            args.append(f"%{site}%")
        if since:
            where += " AND created>=?"
            args.append(since)
        if until:
            where += " AND created<=?"
            args.append(until)
        if status == "failed_steps":
            where += " AND params LIKE '%\"failed\": %' AND params NOT LIKE '%\"failed\": 0%'"
        elif status:
            where += " AND status=?"
            args.append(status)
        return where, args

    def delete_run(self, tenant: str, rid: str) -> bool:
        self.x("DELETE FROM approvals WHERE tenant=? AND run_id=? AND status!='pending'", (tenant, rid))
        return bool(self.x("DELETE FROM runs WHERE tenant=? AND id=?", (tenant, rid)))

    def run_people(self, tenant: str, users: list[str] | None = None) -> list[str]:
        """Who has runs or sessions on record (for the 'user' filter)."""
        sql, args = "SELECT DISTINCT user FROM runs WHERE tenant=?", [tenant]
        if users is not None:
            sql += f" AND user IN ({','.join('?' * len(users)) or 'NULL'})"
            args += list(users)
        return sorted(r["user"] for r in self.q(sql, tuple(args)) if r["user"])

    def search_session_runs(self, tenant: str, users: list[str] | None, q: str | None, limit: int = 50, offset: int = 0,
                            **flt) -> dict:
        """History of ad-hoc sessions (run records of kind 'session'); users=None lists every user's,
        otherwise only those of the given requester labels. flt: user, site, since, until, status."""
        where, args = "tenant=? AND kind='session'", [tenant]
        if users is not None:
            where += f" AND user IN ({','.join('?' * len(users)) or 'NULL'})"
            args += list(users)
        where, args = self._filters(where, args, **flt)
        if q:
            where += " AND (ref LIKE ? OR user LIKE ? OR id LIKE ?)"
            args += [f"%{q}%"] * 3
        total = self.q(f"SELECT COUNT(*) c FROM runs WHERE {where}", tuple(args))[0]["c"]
        items = []
        for r in self.q(f"SELECT id,user,ref,status,error,created,finished,params FROM runs WHERE {where} "
                        "ORDER BY created DESC LIMIT ? OFFSET ?", tuple(args) + (limit, offset)):
            d = dict(r)
            try:
                meta = json.loads(d.pop("params") or "{}")
            except ValueError:
                meta = {}
            items.append({**d, "url": meta.get("url") or d["ref"], "steps": meta.get("steps", 0),
                          "failed": meta.get("failed", 0), "session_id": meta.get("session_id")})
        return {"total": total, "items": items}

    def search_runs(self, tenant: str, status: str | None = None, q: str | None = None, limit: int = 50,
                    offset: int = 0, *, user=None, since=None, until=None, kind=None, workflows: list[str] | None = None) -> dict:
        """kind: workflow | schedule. workflows: only runs of these workflows (the workflows of one site)."""
        where, args = "tenant=? AND kind!='session'", [tenant]     # workflow runs; session history has its own list
        where, args = self._filters(where, args, user=user, since=since, until=until, status=status)
        if kind:
            where += " AND kind=?"
            args.append(kind)
        if workflows is not None:
            where += " AND (" + (" OR ".join("ref LIKE ?" for _ in workflows) or "0") + ")"
            args += [f"{w}@v%" for w in workflows]
        if q:
            where += " AND (ref LIKE ? OR user LIKE ? OR id LIKE ? OR error LIKE ?)"
            args += [f"%{q}%"] * 4
        total = self.q(f"SELECT COUNT(*) c FROM runs WHERE {where}", tuple(args))[0]["c"]
        rows = self.q(f"SELECT id,user,kind,ref,status,error,created,started,finished,trace FROM runs WHERE {where} "
                      "ORDER BY created DESC LIMIT ? OFFSET ?", tuple(args) + (limit, offset))
        return {"total": total, "items": [dict(r) for r in rows]}

    def run_stats(self, tenant: str, since: float) -> list[dict]:
        return [dict(r) for r in self.q("SELECT status, created, started, finished FROM runs WHERE tenant=? AND kind!='session' AND created>=?",
                                        (tenant, since))]
