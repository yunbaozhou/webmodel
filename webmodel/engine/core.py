"""The Engine object: construction, start/stop, background upkeep and the helpers every part uses.

What the engine can do is defined in the mixin modules next to this file, one per area.
"""
from __future__ import annotations

import asyncio
import time

from playwright.async_api import async_playwright

from .. import analyzer as A
from .. import security as S
from ..config import settings
from ..db import DB
from ..egress import EgressProxy
from ..obs import Metrics, Notifier, log, warn
from .accounts import AccountsMixin
from .actions import ActionsMixin
from .admin import AdminMixin
from .approvals import ApprovalsMixin
from .data import DataMixin
from .history import HistoryMixin
from .pages import PagesMixin
from .runs import RunsMixin
from .service_settings import ServiceSettingsMixin
from .session import Session
from .sessions import SessionsMixin
from .workflows import WorkflowsMixin


class Engine(SessionsMixin, HistoryMixin, ActionsMixin, ApprovalsMixin, AccountsMixin, DataMixin, PagesMixin, WorkflowsMixin, RunsMixin,
             AdminMixin, ServiceSettingsMixin):
    def __init__(self):
        self.s = settings()
        self.db = DB(self.s.data / "webmodel.db")
        self.vault = S.Vault(self.db)
        self.metrics = Metrics()
        self.notifier = Notifier()
        self.sessions: dict[str, Session] = {}
        self._resuming: dict[str, asyncio.Task] = {}                     # run id -> it is going on after its approval
        self._run_opts: dict[str, dict] = {}                             # run id -> options of that run (on_stuck)
        self._policy_cache: dict[tuple[str, str], dict | None] = {}     # (tenant, account) -> approval policy
        self._exploring: dict[tuple[str, str], asyncio.Task] = {}        # (tenant, page id) -> background exploration
        self._approval_events: dict[str, asyncio.Event] = {}            # approval id -> set when it is decided
        self.run_states: dict[str, dict] = {}  # paused runs (needs_approval / needs_human)
        self._kb_cache: dict[tuple[str, str], dict] = {}
        self._pw = None
        self._browser = None
        self._start_lock: asyncio.Lock | None = None
        self._sem: asyncio.Semaphore | None = None
        self._bg: set[asyncio.Task] = set()
        self._loops: list[asyncio.Task] = []
        self.proxy: EgressProxy | None = None
        self._run_tasks: dict[str, asyncio.Task] = {}   # runs executing right now (so cancel_run can stop them)
        self._cancelled: set[str] = set()
        self.limiter = S.RateLimiter(self.s.rate_limit_per_min)
        # network policy: what the environment says at startup, replaced by the one saved from the admin console
        self._startup_policy = self._policy_now()
        self._load_network_policy()
        self._load_service_settings()
        self.metrics.gauge("sessions_open", lambda: len(self.sessions))
        self.metrics.gauge("runs_paused", lambda: len(self.run_states))

    async def start(self):
        if self._start_lock is None:
            self._start_lock = asyncio.Lock()
            self._sem = asyncio.Semaphore(self.s.workers)
        async with self._start_lock:
            if self._browser and self._browser.is_connected():
                return
            if self._browser is not None:  # crashed
                warn("browser disconnected - relaunching; open sessions are lost")
                self.metrics.inc("browser_restarts")
                for sid in list(self.sessions):
                    self.sessions.pop(sid, None)
                for rid in list(self.run_states):  # paused runs lost their browser: say so instead of hanging forever
                    self.db.update_run(rid, status="failed", error="browser crashed while the run was paused",
                                       finished=time.time())
                self.run_states.clear()
            if self._pw is None:
                self._pw = await async_playwright().start()
            if self.s.egress_proxy and self.proxy is None:
                self.proxy = await EgressProxy(on_block=self._proxy_blocked).start()
            self._browser = await A.launch(self._pw, self.s.headless, self.proxy.url if self.proxy else None)
            self._browser.on("disconnected", lambda *_: warn("browser disconnected"))
            if not A.tolerate_late_events(self._browser):
                warn("this Playwright version has no hook for undeliverable events; a late event may fail an unrelated call")
            if not self._loops:
                self._loops = [asyncio.create_task(self._reaper()), asyncio.create_task(self._retention())]
            log("browser started", headless=self.s.headless, data=str(self.s.data))

    def _proxy_blocked(self, hostport: str, why: str):
        self.metrics.inc("requests_blocked", layer="proxy")
        log("egress blocked", target=hostport, reason=why)

    def reconcile(self) -> dict:
        """Service start: nothing survives a restart in memory, so runs and approvals that were in flight are closed
        in the database instead of staying 'running' / 'pending' forever. Only the HTTP service calls this
        (a stdio MCP process may share the data directory with a running service)."""
        res = self.db.reconcile_interrupted()
        if res["runs"] or res["approvals"]:
            warn("closed work interrupted by the last shutdown", **res)
        return res

    async def stop(self):
        for t in self._loops:
            t.cancel()
        for sid in list(self.sessions):
            await self._close(sid)
        if self._browser:
            try:
                await self._browser.close()
            except Exception:
                pass
        if self._pw:
            await self._pw.stop()
        if self.proxy:
            await self.proxy.stop()
        self._browser = self._pw = self.proxy = None
        self._loops = []

    async def _reaper(self):
        while True:
            await asyncio.sleep(30)
            now = time.time()
            for rid, st in list(self.run_states.items()):      # a stuck run nobody came for
                s = self.sessions.get(st["session_id"])
                if st.get("since") and now - st["since"] > self.s.agent_wait_s and not (s and s.lock.locked()):
                    self.run_states.pop(rid, None)
                    self._run_opts.pop(rid, None)
                    self.db.update_run(rid, status="failed", finished=now,
                                       error=f"stopped at a step that did not fit the page; no agent continued it within {self.s.agent_wait_s} s")
                    self.notifier.notify("run_failed", tenant=st["principal"].tenant, run_id=rid, workflow=st["workflow"]["name"],
                                         error="stuck at a step; nobody continued the run")
                    if s:
                        await self._close(s.id)
            for sid, s in list(self.sessions.items()):
                limit = self.s.idle_timeout * (4 if s.status != "active" else 1)  # paused runs get longer
                if now - s.last_used > limit and not s.lock.locked():
                    log("closing idle session", session_id=sid)
                    await self._close(sid)
                    for rid, st in list(self.run_states.items()):
                        if st["session_id"] == sid:
                            self.db.update_run(rid, status="failed", error="paused too long; session expired",
                                               finished=time.time())
                            self.run_states.pop(rid, None)

    async def _retention(self):
        while True:
            try:
                self.purge()
            except Exception as e:  # noqa: BLE001
                warn(f"retention failed: {e}")
            await asyncio.sleep(3600)

    def purge(self) -> dict:
        age = self.s.retention_days * 86400
        res = self.db.purge(age, self.s.audit_retention_days * 86400)
        keep = self.db.traces_in_use()
        cut = time.time() - age
        n = 0
        for d in ("traces", "shots", "downloads"):
            for f in (self.s.data / d).rglob("*"):
                if f.is_file() and f.stat().st_mtime < cut and str(f) not in keep:
                    f.unlink()
                    n += 1
        res["files"] = n
        return res

    def _kb_get(self, tenant: str, pid: str) -> dict | None:
        k = (tenant, pid)
        if k not in self._kb_cache:
            kb = self.db.get_page(tenant, pid)
            if kb is None:
                return None
            self._kb_cache[k] = kb
        return self._kb_cache[k]

    def _kb_put(self, tenant: str, kb: dict, reason: str = "runtime", snapshot: bool = False):
        self._kb_cache[(tenant, kb["page_id"])] = kb
        self.db.put_page(tenant, kb, reason, snapshot)

    def _kb(self, p: S.Principal, pid: str) -> dict:
        kb = self._kb_get(p.tenant, pid)
        if not kb:
            raise ValueError(f"unknown page_id {pid!r}; see list_pages")
        return kb

    def _audit(self, p: S.Principal, event: str, detail=None, session_id=None, run_id=None):
        self.db.audit(p.tenant, p.label, event, detail, session_id, run_id)

    def check_rate(self, p: S.Principal):
        if not self.limiter.allow(p.user_id):
            self.metrics.inc("rate_limited")
            raise PermissionError("rate limit exceeded; slow down")

    def _owned(self, p: S.Principal, sid: str) -> Session:
        s = self.sessions.get(sid)
        if not s or not self._sees_session(p, s):
            raise ValueError(f"unknown or expired session {sid}")
        s.last_used = time.time()
        return s
