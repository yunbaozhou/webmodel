"""Running workflows: starting, executing in the background, pausing, resuming, cancelling."""
from __future__ import annotations

import asyncio
import time

from .. import executor as X
from .. import security as S
from .session import Session


class RunsMixin:
    """Running workflows: starting, executing in the background, pausing, resuming, cancelling."""

    async def run_workflow(self, p: S.Principal, name: str, params: dict | None = None, version: int | None = None,
                           background: bool = False, keep_session: bool = False, login_state: str | None = None,
                           _kind: str = "workflow") -> dict:
        p.require("operator")
        wf = self.get_workflow(p, name, version)
        if wf.get("status") == "disabled":
            raise ValueError(f"workflow {name} is disabled")
        params = self._check_params(p, wf, params)
        red = S.Redactor()
        for k in wf.get("secret_params", []):
            red.add(params.get(k))
        shown = {k: ("******" if k in wf.get("secret_params", []) or str(v).startswith("secret:") else v)
                 for k, v in (params or {}).items()}
        rid = self.db.create_run(p.tenant, p.label, _kind, f"{name}@v{wf['version']}", shown)
        self._audit(p, "run_workflow", {"name": name, "version": wf["version"], "params": shown,
                                        "background": background}, run_id=rid)
        coro = self._execute_run(p, rid, wf, params, red, keep_session, login_state)
        if background:
            t = asyncio.create_task(coro)
            self._bg.add(t)
            t.add_done_callback(self._bg.discard)
            return {"run_id": rid, "status": "queued", "poll": f"get_run(run_id='{rid}')"}
        return await coro

    async def _execute_run(self, p, rid, wf, params, red, keep_session, login_state) -> dict:
        await self.start()
        async with self._sem:
            if rid in self._cancelled:  # cancelled while still queued
                self._cancelled.discard(rid)
                return {"ok": False, "run_id": rid, "status": "cancelled"}
            self.db.update_run(rid, status="running", started=time.time())
            self.notifier.emit("run", p.tenant, run_id=rid, status="running")
            t0 = time.monotonic()
            sid = None
            task = asyncio.current_task()
            self._run_tasks[rid] = task
            try:
                view = await self.open_session(p, wf["start_url"], login_state, _internal=True)
                sid = view["session_id"]
                s = self.sessions[sid]
                s.run_id = rid
                for v in red.values:
                    s.redactor.add(v)
                steps = self._materialize(wf, params, s.redactor)
                async with s.lock:
                    rep = await self._act_locked(s, steps, trusted=wf.get("status") == "published")
                return await self._finish_run(p, rid, wf, s, steps, rep, keep_session, t0)
            except asyncio.CancelledError:
                if rid not in self._cancelled:
                    raise  # server shutdown, not cancel_run
                self._cancelled.discard(rid)
                if hasattr(task, "uncancel"):
                    task.uncancel()
                self.db.update_run(rid, status="cancelled", error="cancelled while running", finished=time.time())
                self.notifier.emit("run", p.tenant, run_id=rid, status="cancelled")
                self.metrics.inc("runs", status="cancelled")
                if sid:
                    await self._close(sid)
                return {"ok": False, "run_id": rid, "status": "cancelled"}
            except Exception as e:  # noqa: BLE001
                self.db.update_run(rid, status="failed", error=str(e)[:500], finished=time.time())
                self.notifier.notify("run_failed", tenant=p.tenant, run_id=rid, workflow=wf["name"], error=str(e)[:200])
                self.metrics.inc("runs", status="failed")
                if sid and not keep_session:
                    await self._close(sid)
                return {"ok": False, "run_id": rid, "status": "failed", "error": str(e)[:500]}
            finally:
                self._run_tasks.pop(rid, None)

    async def _finish_run(self, p, rid, wf, s: Session, steps, rep, keep_session, t0) -> dict:
        status = rep["status"]
        if status == "ok" and wf.get("success"):
            ok, why = await X.check_condition(s.page, self._kb_get(p.tenant, s.page_id), wf["success"], 8000)
            if not ok:
                status = "failed"
                rep["ok"] = False
                rep["error"] = f"workflow success check failed: {why}"
        run_status = {"ok": "succeeded", "failed": "failed"}.get(status, status)
        result = {"outputs": rep["outputs"], "steps": rep["steps"], "url": s.page.url, "error": rep.get("error")}
        upd = dict(status=run_status, result=result, trace=rep.get("trace"))
        if run_status in ("needs_approval", "needs_human"):
            self.run_states[rid] = {"session_id": s.id, "steps": steps, "next": rep.get("next_index", 0),
                                    "workflow": wf, "principal": p, "outputs": rep["outputs"], "t0": t0,
                                    "done": rep["steps"][:-1]}  # the paused step runs again on resume
        else:
            upd["finished"] = time.time()
            if run_status == "failed":
                upd["error"] = rep.get("error") or next((x.get("error") for x in rep["steps"] if x.get("error")), "failed")
                self.notifier.notify("run_failed", tenant=p.tenant, run_id=rid, workflow=wf["name"], error=upd["error"])
        self.db.update_run(rid, **upd)
        self.notifier.emit("run", p.tenant, run_id=rid, status=run_status)
        self.metrics.inc("runs", status=run_status)
        self.metrics.observe("run", time.monotonic() - t0, workflow=wf["name"])
        out = {"ok": run_status == "succeeded", "run_id": rid, "status": run_status, "workflow": wf["name"],
               "version": wf["version"], "seconds": round(time.monotonic() - t0, 2), "outputs": rep["outputs"],
               "steps": rep["steps"]}
        for k in ("approval", "help", "trace", "error"):
            if rep.get(k):
                out[k] = rep[k]
        if run_status in ("needs_approval", "needs_human"):
            out["session_id"] = s.id
            out["resume"] = f"resume_run(run_id='{rid}')"
        elif keep_session:
            out["session_id"] = s.id
            s.run_id = None
        else:
            await self._close(s.id)
        return out

    def _run_owned(self, p: S.Principal, rid: str) -> dict:
        """A run can be resumed or cancelled by whoever started it, or by an admin of the tenant."""
        run = self.db.get_run(p.tenant, rid)
        if not run:
            raise ValueError("no such run")
        if p.role != "admin" and run.get("user") != p.label:
            raise PermissionError("this run belongs to another user; only they or an admin can resume or cancel it")
        return run

    async def resume_run(self, p: S.Principal, rid: str, approval_id: str | None = None) -> dict:
        p.require("operator")
        run = self._run_owned(p, rid)
        if run.get("kind") == "session":
            raise ValueError("this is the history of a session, not a workflow run; continue in the session itself")
        st = self.run_states.get(rid)
        if not st:
            raise ValueError(f"run {rid} is not paused (status {run['status']})")
        s = self.sessions.get(st["session_id"])
        if not s:
            raise ValueError("the run's browser session has expired; start the run again")
        if approval_id is None and run["status"] == "needs_approval":
            appr = [a for a in self.db.list_approvals(p.tenant, "approved") if a["run_id"] == rid]
            if not appr:
                pend = [a for a in self.db.list_approvals(p.tenant, "pending") if a["run_id"] == rid]
                raise ValueError("approval still pending" if pend else "approval was rejected; run cancelled")
            approval_id = appr[0]["id"]
        self.run_states.pop(rid)
        s.status = "active"
        self.db.update_run(rid, status="running")
        remaining = st["steps"][st["next"]:]
        async with s.lock:
            rep = await self._act_locked(s, remaining, approval_id=approval_id,
                                         trusted=st["workflow"].get("status") == "published", start_index=st["next"])
        rep["outputs"] = {**st["outputs"], **rep["outputs"]}
        rep["steps"] = st.get("done", []) + rep["steps"]  # the run record shows the whole run, not just the tail
        self._audit(p, "resume_run", {"run_id": rid, "approval_id": approval_id}, s.id, rid)
        return await self._finish_run(st["principal"], rid, st["workflow"], s, st["steps"], rep, False, st["t0"])

    async def cancel_run(self, p: S.Principal, rid: str) -> dict:
        p.require("operator")
        run = self._run_owned(p, rid)
        if run.get("kind") == "session":
            raise ValueError("this is the history of a session, not a workflow run; use close_session to end the session")
        if run["status"] in ("succeeded", "failed", "cancelled"):
            return {"run_id": rid, "status": run["status"], "note": "run had already finished"}
        st = self.run_states.pop(rid, None)
        if st:  # paused: nothing is executing, just release the browser
            await self._close(st["session_id"])
            self.db.update_run(rid, status="cancelled", finished=time.time())
        else:
            self._cancelled.add(rid)
            task = self._run_tasks.get(rid)
            if task is not None:  # executing: interrupt it; _execute_run records 'cancelled' and closes the session
                task.cancel()
            else:                 # still queued behind the worker pool
                self.db.update_run(rid, status="cancelled", finished=time.time())
        for a in self.db.list_approvals(p.tenant, "pending"):
            if a.get("run_id") == rid:
                self.db.decide_approval(p.tenant, a["id"], "expired", "")
        self._audit(p, "cancel_run", {"run_id": rid}, run_id=rid)
        self.notifier.emit("run", p.tenant, run_id=rid, status="cancelled")
        return {"run_id": rid, "status": "cancelled"}

    def get_run(self, p: S.Principal, rid: str) -> dict:
        r = self.db.get_run(p.tenant, rid)
        if not r:
            raise ValueError("no such run")
        if r.get("kind") == "session":
            # the history of an ad-hoc session belongs to whoever opened it; admins see all of the tenant
            if p.role != "admin" and r.get("user") != p.label:
                raise ValueError("no such run")
            sid = (r.get("params") or {}).get("session_id")
            if sid in self.sessions:
                r["session_id"] = sid
        if rid in self.run_states:
            r["session_id"] = self.run_states[rid]["session_id"]
        return r
