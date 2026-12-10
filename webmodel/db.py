"""Persistence (SQLite, WAL). One file: <WM_DATA>/webmodel.db.

Everything is tenant-scoped. Page models and workflows keep full version history.
All methods are synchronous and short; a process-wide lock serialises writers.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, tenant TEXT NOT NULL, role TEXT NOT NULL,
  key_hash TEXT UNIQUE NOT NULL, created REAL, disabled INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS pages (
  tenant TEXT, page_id TEXT, version INTEGER, data TEXT, updated REAL, PRIMARY KEY (tenant, page_id));
CREATE TABLE IF NOT EXISTS page_versions (
  tenant TEXT, page_id TEXT, version INTEGER, data TEXT, reason TEXT, created REAL,
  PRIMARY KEY (tenant, page_id, version));
CREATE TABLE IF NOT EXISTS workflows (
  tenant TEXT, name TEXT, version INTEGER, status TEXT, data TEXT, created_by TEXT, updated REAL,
  PRIMARY KEY (tenant, name));
CREATE TABLE IF NOT EXISTS workflow_versions (
  tenant TEXT, name TEXT, version INTEGER, status TEXT, data TEXT, created_by TEXT, created REAL,
  PRIMARY KEY (tenant, name, version));
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, tenant TEXT, user TEXT, kind TEXT, ref TEXT, status TEXT, params TEXT,
  result TEXT, error TEXT, trace TEXT, created REAL, started REAL, finished REAL);
CREATE INDEX IF NOT EXISTS runs_t ON runs(tenant, created);
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY, tenant TEXT, user TEXT, session_id TEXT, run_id TEXT, page_id TEXT, url TEXT,
  step TEXT, element TEXT, reason TEXT, shot TEXT, status TEXT, decided_by TEXT, decided REAL,
  note TEXT, created REAL);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, tenant TEXT, user TEXT, session_id TEXT, run_id TEXT,
  event TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS audit_t ON audit(tenant, ts);
CREATE TABLE IF NOT EXISTS schedules (
  id TEXT PRIMARY KEY, tenant TEXT, name TEXT, kind TEXT, target TEXT, params TEXT, cron TEXT,
  enabled INTEGER, last_run REAL, next_run REAL, last_status TEXT, created_by TEXT, created REAL);
CREATE TABLE IF NOT EXISTS secrets (
  tenant TEXT, name TEXT, value BLOB, created_by TEXT, created REAL, PRIMARY KEY (tenant, name));
CREATE TABLE IF NOT EXISTS changes (
  id TEXT PRIMARY KEY, tenant TEXT, page_id TEXT, detected REAL, summary TEXT);
CREATE TABLE IF NOT EXISTS sites (
  tenant TEXT, host TEXT, config TEXT, PRIMARY KEY (tenant, host));
"""

ROLES = ("admin", "operator", "viewer")


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_id(prefix: str, nbytes: int = 12) -> str:
    return f"{prefix}_{secrets.token_urlsafe(nbytes)}"


class DB:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)

    # -------------------------------------------------------------- helpers
    def q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, args).fetchall()

    def x(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            return self.conn.execute(sql, args).rowcount

    def tx(self):
        db = self

        class _T:
            def __enter__(self):
                db._lock.acquire()
                db.conn.execute("BEGIN IMMEDIATE")
                return db.conn

            def __exit__(self, et, ev, tb):
                try:
                    db.conn.execute("ROLLBACK" if et else "COMMIT")
                finally:
                    db._lock.release()
        return _T()

    # -------------------------------------------------------------- users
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

    def disable_user(self, uid: str) -> bool:
        return self.x("UPDATE users SET disabled=1 WHERE id=?", (uid,)) > 0

    def rotate_key(self, uid: str) -> str:
        key = "wm_" + secrets.token_urlsafe(32)
        if not self.x("UPDATE users SET key_hash=? WHERE id=?", (hash_key(key), uid)):
            raise ValueError("no such user")
        return key

    def count_users(self) -> int:
        return self.q("SELECT COUNT(*) c FROM users")[0]["c"]

    # -------------------------------------------------------------- pages (versioned)
    def get_page(self, tenant: str, page_id: str) -> dict | None:
        r = self.q("SELECT data, version FROM pages WHERE tenant=? AND page_id=?", (tenant, page_id))
        if not r:
            return None
        d = json.loads(r[0]["data"])
        d["_version"] = r[0]["version"]
        return d

    def put_page(self, tenant: str, kb: dict, reason: str = "update", snapshot: bool = False) -> int:
        data = json.dumps({k: v for k, v in kb.items() if k != "_version"}, ensure_ascii=False)
        now = time.time()
        with self.tx() as c:
            r = c.execute("SELECT version FROM pages WHERE tenant=? AND page_id=?", (tenant, kb["page_id"])).fetchone()
            ver = (r["version"] if r else 0) + (1 if snapshot or not r else 0)
            c.execute("INSERT OR REPLACE INTO pages VALUES (?,?,?,?,?)", (tenant, kb["page_id"], ver, data, now))
            if snapshot or not r:
                c.execute("INSERT OR REPLACE INTO page_versions VALUES (?,?,?,?,?,?)",
                          (tenant, kb["page_id"], ver, data, reason, now))
        kb["_version"] = ver
        return ver

    def list_pages(self, tenant: str) -> list[dict]:
        out = []
        for r in self.q("SELECT page_id, version, data, updated FROM pages WHERE tenant=? ORDER BY page_id", (tenant,)):
            d = json.loads(r["data"])
            out.append({"page_id": r["page_id"], "version": r["version"], "title": d.get("title"),
                        "url": d.get("final_url"), "elements": len(d.get("elements", {})),
                        "states": len([s for s in d.get("states", []) if s.get("elements")]),
                        "explored": bool(d.get("explored")), "updated": r["updated"]})
        return out

    def page_versions(self, tenant: str, page_id: str) -> list[dict]:
        return [dict(r) for r in self.q("SELECT version, reason, created FROM page_versions WHERE tenant=? AND page_id=? "
                                         "ORDER BY version DESC", (tenant, page_id))]

    def get_page_version(self, tenant: str, page_id: str, version: int) -> dict | None:
        r = self.q("SELECT data FROM page_versions WHERE tenant=? AND page_id=? AND version=?", (tenant, page_id, version))
        return json.loads(r[0]["data"]) if r else None

    # -------------------------------------------------------------- workflows (versioned, draft/published)
    def put_workflow(self, tenant: str, wf: dict, user: str, status: str = "draft") -> int:
        now = time.time()
        with self.tx() as c:
            r = c.execute("SELECT version FROM workflows WHERE tenant=? AND name=?", (tenant, wf["name"])).fetchone()
            ver = (r["version"] if r else 0) + 1
            wf = {**wf, "version": ver, "status": status}
            data = json.dumps(wf, ensure_ascii=False)
            c.execute("INSERT OR REPLACE INTO workflows VALUES (?,?,?,?,?,?,?)",
                      (tenant, wf["name"], ver, status, data, user, now))
            c.execute("INSERT INTO workflow_versions VALUES (?,?,?,?,?,?,?)",
                      (tenant, wf["name"], ver, status, data, user, now))
        return ver

    def get_workflow(self, tenant: str, name: str, version: int | None = None) -> dict | None:
        if version:
            r = self.q("SELECT data, status FROM workflow_versions WHERE tenant=? AND name=? AND version=?",
                       (tenant, name, version))
        else:
            r = self.q("SELECT data, status FROM workflows WHERE tenant=? AND name=?", (tenant, name))
        if not r:
            return None
        d = json.loads(r[0]["data"])
        d["status"] = r[0]["status"]
        return d

    def set_workflow_status(self, tenant: str, name: str, status: str, version: int | None = None) -> dict:
        wf = self.get_workflow(tenant, name, version)
        if not wf:
            raise ValueError(f"no workflow {name}" + (f" v{version}" if version else ""))
        with self.tx() as c:
            if version and version != self.get_workflow(tenant, name)["version"]:
                # re-publishing an older version makes it current
                wf["status"] = status
                c.execute("INSERT OR REPLACE INTO workflows VALUES (?,?,?,?,?,?,?)",
                          (tenant, name, wf["version"], status, json.dumps(wf, ensure_ascii=False), "", time.time()))
            else:
                c.execute("UPDATE workflows SET status=?, updated=? WHERE tenant=? AND name=?",
                          (status, time.time(), tenant, name))
            c.execute("UPDATE workflow_versions SET status=? WHERE tenant=? AND name=? AND version=?",
                      (status, tenant, name, wf["version"]))
        return {"name": name, "version": wf["version"], "status": status}

    def list_workflows(self, tenant: str) -> list[dict]:
        out = []
        for r in self.q("SELECT data, status, created_by, updated FROM workflows WHERE tenant=? ORDER BY name", (tenant,)):
            d = json.loads(r["data"])
            out.append({"name": d["name"], "version": d.get("version"), "status": r["status"],
                        "description": d.get("description"), "params": d.get("params"),
                        "secret_params": d.get("secret_params", []), "start_url": d.get("start_url"),
                        "risky_steps": d.get("risky_steps", 0), "created_by": r["created_by"], "updated": r["updated"]})
        return out

    def workflow_versions(self, tenant: str, name: str) -> list[dict]:
        return [dict(r) for r in self.q("SELECT version, status, created_by, created FROM workflow_versions "
                                         "WHERE tenant=? AND name=? ORDER BY version DESC", (tenant, name))]

    def delete_workflow(self, tenant: str, name: str) -> bool:
        # versions are kept for audit; only the head is removed
        return self.x("DELETE FROM workflows WHERE tenant=? AND name=?", (tenant, name)) > 0

    # -------------------------------------------------------------- runs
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
        sql = "SELECT id,user,kind,ref,status,error,created,started,finished,trace FROM runs WHERE tenant=?"
        args: tuple = (tenant,)
        if status:
            sql += " AND status=?"
            args += (status,)
        return [dict(r) for r in self.q(sql + " ORDER BY created DESC LIMIT ?", args + (limit,))]

    # -------------------------------------------------------------- approvals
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

    # -------------------------------------------------------------- audit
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

    # -------------------------------------------------------------- schedules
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

    # -------------------------------------------------------------- secrets (values encrypted by security.Vault)
    def put_secret(self, tenant, name, blob: bytes, user):
        self.x("INSERT OR REPLACE INTO secrets VALUES (?,?,?,?,?)", (tenant, name, blob, user, time.time()))

    def get_secret(self, tenant, name) -> bytes | None:
        r = self.q("SELECT value FROM secrets WHERE tenant=? AND name=?", (tenant, name))
        return r[0]["value"] if r else None

    def list_secrets(self, tenant) -> list[dict]:
        return [dict(r) for r in self.q("SELECT name, created_by, created FROM secrets WHERE tenant=?", (tenant,))]

    def delete_secret(self, tenant, name) -> bool:
        return self.x("DELETE FROM secrets WHERE tenant=? AND name=?", (tenant, name)) > 0

    # -------------------------------------------------------------- page change events
    def add_change(self, tenant, page_id, summary) -> str:
        cid = new_id("c", 6)
        self.x("INSERT INTO changes VALUES (?,?,?,?,?)", (cid, tenant, page_id, time.time(),
                                                           json.dumps(summary, ensure_ascii=False)))
        return cid

    def list_changes(self, tenant, limit=50) -> list[dict]:
        return [{**dict(r), "summary": json.loads(r["summary"])} for r in
                self.q("SELECT * FROM changes WHERE tenant=? ORDER BY detected DESC LIMIT ?", (tenant, limit))]

    # -------------------------------------------------------------- site configs (auto re-login etc.)
    def put_site(self, tenant, host, config: dict):
        self.x("INSERT OR REPLACE INTO sites VALUES (?,?,?)", (tenant, host.lower(), json.dumps(config, ensure_ascii=False)))

    def get_site(self, tenant, host) -> dict | None:
        r = self.q("SELECT config FROM sites WHERE tenant=? AND host=?", (tenant, host.lower()))
        return json.loads(r[0]["config"]) if r else None

    def list_sites(self, tenant) -> list[dict]:
        return [{"host": r["host"], **json.loads(r["config"])} for r in self.q("SELECT * FROM sites WHERE tenant=?", (tenant,))]

    # -------------------------------------------------------------- retention
    def purge(self, older_than_s: float) -> dict[str, int]:
        cut = time.time() - older_than_s
        return {
            "runs": self.x("DELETE FROM runs WHERE created < ? AND status NOT IN ('queued','running')", (cut,)),
            "audit": self.x("DELETE FROM audit WHERE ts < ?", (cut,)),
            "approvals": self.x("DELETE FROM approvals WHERE created < ? AND status != 'pending'", (cut,)),
        }

    def traces_in_use(self) -> set[str]:
        return {r["trace"] for r in self.q("SELECT trace FROM runs WHERE trace IS NOT NULL")} | \
               {r["shot"] for r in self.q("SELECT shot FROM approvals WHERE shot IS NOT NULL")}
