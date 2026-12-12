"""The DB object: connection, schema upgrades, the query helpers every table module uses, and upkeep.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

from .approvals import ApprovalsMixin
from .audit import AuditMixin
from .credentials import CredentialsMixin
from .pages import PagesMixin
from .runs import RunsMixin
from .schedules import SchedulesMixin
from .schema import SCHEMA
from .service_settings import ServiceSettingsMixin
from .users import UsersMixin
from .workflows import WorkflowsMixin


class DB(UsersMixin, PagesMixin, WorkflowsMixin, RunsMixin, ApprovalsMixin, AuditMixin, SchedulesMixin, CredentialsMixin, ServiceSettingsMixin):
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self):
        """Forward-only, idempotent schema upgrades (PRAGMA user_version records the level)."""
        level = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if level < 1:
            cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(workflows)")}
            with self.tx() as c:
                if "published_version" not in cols:
                    c.execute("ALTER TABLE workflows ADD COLUMN published_version INTEGER")
                    c.execute("UPDATE workflows SET published_version=version WHERE status='published'")
                c.execute("CREATE INDEX IF NOT EXISTS approvals_t ON approvals(tenant, status, created)")
                c.execute("CREATE INDEX IF NOT EXISTS runs_s ON runs(status)")
            self.conn.execute("PRAGMA user_version=1")
        if level < 2:   # 4.2: agent keys belong to a user; an approval goes to the owner of the agent that asked
            with self.tx() as c:
                for table in ("users", "approvals"):
                    if "owner" not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
                        c.execute(f"ALTER TABLE {table} ADD COLUMN owner TEXT")
                c.execute("CREATE INDEX IF NOT EXISTS users_o ON users(owner)")
            self.conn.execute("PRAGMA user_version=2")
        # 4.4: page_visits is new and created by the schema above; nothing to convert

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

    def count(self, table: str, tenant: str, where: str = "", args: tuple = ()) -> int:
        assert table in ("runs", "approvals", "workflows", "pages", "users", "schedules", "audit", "secrets")
        return self.q(f"SELECT COUNT(*) c FROM {table} WHERE tenant=?" + (f" AND {where}" if where else ""),
                      (tenant,) + args)[0]["c"]

    def purge(self, older_than_s: float, audit_older_than_s: float | None = None) -> dict[str, int]:
        """Run records and approvals follow WM_RETENTION_DAYS; the audit log has its own, longer period."""
        cut = time.time() - older_than_s
        audit_cut = time.time() - max(audit_older_than_s if audit_older_than_s is not None else older_than_s, older_than_s)
        return {
            "runs": self.x("DELETE FROM runs WHERE created < ? AND status NOT IN ('queued','running')", (cut,)),
            "audit": self.x("DELETE FROM audit WHERE ts < ?", (audit_cut,)),
            "approvals": self.x("DELETE FROM approvals WHERE created < ? AND status != 'pending'", (cut,)),
        }

    def reconcile_interrupted(self) -> dict[str, int]:
        """After a restart no browser session exists: close what was in flight so nothing stays 'running' forever."""
        now = time.time()
        self.x("UPDATE runs SET status='closed', error='the service restarted while this session was open', finished=? "
               "WHERE kind='session' AND status='running'", (now,))
        return {
            "runs": self.x("UPDATE runs SET status='failed', error='interrupted: the service restarted while this run "
                           "was in progress', finished=? WHERE status IN ('queued','running','needs_approval','needs_human')",
                           (now,)),
            "approvals": self.x("UPDATE approvals SET status='expired', decided=? WHERE status IN ('pending','approved')",
                                (now,)),
        }

    def traces_in_use(self) -> set[str]:
        return {r["trace"] for r in self.q("SELECT trace FROM runs WHERE trace IS NOT NULL")} | \
               {r["shot"] for r in self.q("SELECT shot FROM approvals WHERE shot IS NOT NULL")}
