"""Running workflows: starting, executing in the background, pausing, resuming, cancelling."""
from __future__ import annotations

import asyncio
import copy
import time

from .. import executor as X
from .. import security as S
from .session import Session


class RunsMixin:
    """Running workflows: starting, executing in the background, pausing, resuming, cancelling."""

    async def run_workflow(self, p: S.Principal, name: str, params: dict | None = None, version: int | None = None,
                           background: bool = False, keep_session: bool = False, login_state: str | None = None,
                           _kind: str = "workflow", on_stuck: str | None = None, wait_s: float | None = None) -> dict:
        """on_stuck: what to do when a step fails. 'pause' keeps the browser where it is and hands the run to the agent
        (status needs_agent, see continue_run); 'fail' ends the run. Default: WM_ON_STUCK."""
        p.require("operator")
        if on_stuck not in (None, "pause", "fail"):
            raise ValueError("on_stuck: 'pause' or 'fail'")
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
        self._run_opts[rid] = {"on_stuck": on_stuck or self.s.on_stuck}
        coro = self._execute_run(p, rid, wf, params, red, keep_session, login_state)
        if background:
            t = asyncio.create_task(coro)
            self._bg.add(t)
            t.add_done_callback(self._bg.discard)
            return {"run_id": rid, "status": "queued", "poll": f"get_run(run_id='{rid}')"}
        out = await coro
        wait = self.s.approval_wait_s if wait_s is None else max(0.0, min(float(wait_s), 300.0))
        while out.get("status") == "needs_approval" and wait > 0:
            # approved in time: the run goes on by itself (decide_approval starts it) and this call returns its end
            if await self._await_decision(p.tenant, out["approval"]["approval_id"], wait) == "pending":
                break
            task = self._resuming.get(rid)
            if task is None:
                return {**out, **{k: v for k, v in self.get_run(p, rid).items() if k in ("status", "error")}}
            out = await asyncio.shield(task)
        return out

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
        run_status = {"ok": "succeeded", "failed": "failed", "error": "failed"}.get(status, status)
        prev = self.run_states.get(rid) or {}
        opts = self._run_opts.get(rid) or {}
        last = rep["steps"][-1] if rep["steps"] else {}
        stuck = None
        if (run_status == "failed" and last.get("status") == "error" and opts.get("on_stuck") == "pause"
                and s.id in self.sessions and not s.page.is_closed()):
            # A step did not go as the script expects. The page may simply differ from when the script was recorded:
            # keep everything where it is and let the agent look, decide and carry on (continue_run).
            run_status = "needs_agent"
            stuck = {"step_index": last["i"], "step": self._clean(s, {k: v for k, v in steps[last["i"] - 1].items() if k != "el"}),
                     "error": last.get("error")}
        improved = None
        if run_status == "succeeded" and prev.get("edits"):
            improved = self._save_improved(p, wf, prev)
        result = {"outputs": rep["outputs"], "steps": rep["steps"], "url": s.page.url, "error": rep.get("error")}
        if stuck:
            result["stuck"] = stuck
        if improved:
            result["improved"] = improved
        upd = dict(status=run_status, result=result, trace=rep.get("trace"))
        if run_status in ("needs_approval", "needs_human", "needs_agent"):
            self.run_states[rid] = {"session_id": s.id, "steps": steps, "next": rep.get("next_index", 0),
                                    "workflow": wf, "principal": p, "outputs": rep["outputs"], "t0": t0,
                                    "done": rep["steps"][:-1],  # the paused step runs again on resume
                                    # what the steps look like as a script (placeholders, not values), kept in step with
                                    # `steps` while an agent repairs the run; edits = what it changed so far
                                    "tpl": prev.get("tpl") or [x for x in wf["steps"] if not x.get("auto")],
                                    "edits": prev.get("edits", [])}
            if stuck:
                st = self.run_states[rid]
                st.update(next=stuck["step_index"] - 1, done=rep["steps"], mark=len(s.history), since=time.time())
                s.status, s.run_id, s.paused_run = "needs_agent", None, rid   # the agent's own steps are not the run's
        else:
            self.run_states.pop(rid, None)
            self._run_opts.pop(rid, None)
            upd["finished"] = time.time()
            if run_status == "failed":
                upd["error"] = rep.get("error") or next((x.get("error") for x in rep["steps"] if x.get("error")), "failed")
                self.notifier.notify("run_failed", tenant=p.tenant, run_id=rid, workflow=wf["name"], error=upd["error"])
        self.db.update_run(rid, **upd)
        if run_status == "needs_approval" and rep.get("approval"):
            # decided in the moment between asking and pausing: nobody will decide it again, so go on from here
            a = self.db.get_approval(p.tenant, rep["approval"]["approval_id"])
            if a and a["status"] in ("approved", "rejected"):
                self._run_decided(rid, a["id"], a["status"] == "approved")
        self.notifier.emit("run", p.tenant, run_id=rid, status=run_status)
        self.metrics.inc("runs", status=run_status)
        self.metrics.observe("run", time.monotonic() - t0, workflow=wf["name"])
        out = {"ok": run_status == "succeeded", "run_id": rid, "status": run_status, "workflow": wf["name"],
               "version": wf["version"], "seconds": round(time.monotonic() - t0, 2), "outputs": rep["outputs"],
               "steps": rep["steps"]}
        for k in ("approval", "help", "trace", "error"):
            if rep.get(k):
                out[k] = rep[k]
        if improved:
            out["improved"] = improved
        if stuck:
            out.update(session_id=s.id, stuck=stuck, now=rep.get("now"), how=(
                "The script does not fit the page at this step; the browser is still there. Look at `now`, decide, then "
                f"continue_run(run_id='{rid}', action=...): 'retry' with a corrected `step` (e.g. the text the page really "
                "shows); 'replace' with `steps` to do instead of it; 'skip' it; or do what is needed yourself with "
                "act(session_id) and then 'resume' (optionally resume_at=<step number>). cancel_run gives up. Prefer a correction "
                "that holds for every run (a text the page always shows), not one tied to this run's values. When the run "
                f"then succeeds, your changes are saved as a new draft of the workflow. Unattended for {self.s.agent_wait_s} s "
                "= the run fails."))
        elif run_status in ("needs_approval", "needs_human"):
            out["session_id"] = s.id
            out["resume"] = f"resume_run(run_id='{rid}')"
        elif keep_session:
            out["session_id"] = s.id
            s.run_id = None
        else:
            await self._close(s.id)
        return out

    def _save_improved(self, p: S.Principal, wf: dict, st: dict) -> dict | None:
        """The run got through after an agent changed the script: keep the changed script as a new draft."""
        try:
            tpl = copy.deepcopy(st["tpl"])
            for x in tpl:
                x.pop("secret_param", None)
            saved = self.save_workflow(st["principal"], wf["name"], steps=tpl, start_url=wf["start_url"],
                                       description=wf.get("description", ""), success=wf.get("success"),
                                       secret_params=wf.get("secret_params"))
            return {"workflow": wf["name"], "draft_version": saved["version"], "based_on": wf["version"], "changes": st["edits"],
                    "note": "saved as a draft; an admin compares it with the published version and publishes it"}
        except Exception as e:  # noqa: BLE001      (the run itself succeeded; say why the draft could not be kept)
            return {"workflow": wf["name"], "draft_version": None, "changes": st["edits"], "error": str(e)[:300]}

    async def continue_run(self, p: S.Principal, rid: str, action: str, step: dict | None = None,
                           steps: list[dict] | None = None, resume_at: int | None = None) -> dict:
        """Carry on a run that stopped at a step the page did not fit (status needs_agent).
        retry: run `step` in place of the stuck one.  replace: run `steps` in place of it.  skip: leave it out.
        resume: the agent has done what was needed with act(session_id); go on with the step after the stuck one,
        or with step number resume_at. The script as changed here becomes a new draft when the run succeeds."""
        p.require("operator")
        run = self._run_owned(p, rid)
        st = self.run_states.get(rid)
        if not st or run["status"] != "needs_agent":
            raise ValueError(f"run {rid} is not waiting for an agent (status {run['status']})")
        s = self.sessions.get(st["session_id"])
        if not s:
            raise ValueError("the run's browser session has expired; start the run again")
        idx, mat, tpl = st["next"], st["steps"], st["tpl"]
        if action == "retry":
            if not isinstance(step, dict) or step.get("action") not in X.ACTIONS:
                raise ValueError("retry needs `step`: the corrected step, e.g. {'action': 'wait_for', 'value': '2份早餐'}")
            new, drop = [step], 1
        elif action == "replace":
            if not steps or any(not isinstance(x, dict) or x.get("action") not in X.ACTIONS for x in steps):
                raise ValueError("replace needs `steps`: what to do instead of the stuck step")
            new, drop = list(steps), 1
        elif action == "skip":
            new, drop = [], 1
        elif action == "resume":
            target = (resume_at - 1) if resume_at else idx + 1
            if not idx < target <= len(mat):
                raise ValueError(f"resume_at must be a step number from {idx + 2} to {len(mat) + 1}")
            new, drop = None, target - idx
        else:
            raise ValueError("action: retry | replace | skip | resume")
        async with s.lock:
            if new is None:     # what the agent did by hand since the run stopped takes the place of the dropped steps
                done = [{k: v for k, v in h.items() if k != "secret_param"} for h in copy.deepcopy(s.history[st["mark"]:])]
                mat[idx:idx + drop], tpl[idx:idx + drop] = [], done
                change = {"at_step": idx + 1, "action": "resume", "dropped": drop, "done_by_agent": len(done)}
            else:
                mat[idx:idx + drop], tpl[idx:idx + drop] = copy.deepcopy(new), copy.deepcopy(new)
                change = {"at_step": idx + 1, "action": action, "steps": [self._clean(s, x) for x in new]}
            st["edits"] = st["edits"] + [change]
            s.status, s.run_id, s.paused_run = "active", rid, None
            self.db.update_run(rid, status="running")
            self._audit(p, "continue_run", {"run_id": rid, **change}, s.id, rid)
            # a script that was changed is no longer the one that was reviewed: risky steps wait for approval again
            rep = await self._act_locked(s, mat[idx:], trusted=False, start_index=idx)
        rep["outputs"] = {**st["outputs"], **rep["outputs"]}
        rep["steps"] = st.get("done", []) + rep["steps"]
        return await self._finish_run(st["principal"], rid, st["workflow"], s, mat, rep, False, st["t0"])

    def _run_owned(self, p: S.Principal, rid: str) -> dict:
        """A run can be resumed or cancelled by whoever started it, or by an admin of the tenant."""
        run = self.db.get_run(p.tenant, rid)
        if not run:
            raise ValueError("no such run")
        if not self._sees_label(p, run.get("user")):
            raise PermissionError("this run belongs to another user; only they or an admin can resume or cancel it")
        return run

    async def resume_run(self, p: S.Principal, rid: str, approval_id: str | None = None) -> dict:
        p.require("operator")
        run = self._run_owned(p, rid)
        if run.get("kind") == "session":
            raise ValueError("this is the history of a session, not a workflow run; continue in the session itself")
        going = self._resuming.get(rid)
        if going is not None and going is not asyncio.current_task():
            return await asyncio.shield(going)      # it went on by itself when the approval was decided
        st = self.run_states.get(rid)
        if not st:
            raise ValueError(f"run {rid} is not paused (status {run['status']})")
        s = self.sessions.get(st["session_id"])
        if not s:
            raise ValueError("the run's browser session has expired; start the run again")
        if approval_id is None and run["status"] == "needs_approval":
            appr = [a for a in self.db.list_approvals(p.tenant, "approved", 1000) if a["run_id"] == rid]
            if not appr:
                pend = [a for a in self.db.list_approvals(p.tenant, "pending") if a["run_id"] == rid]
                raise ValueError("approval still pending" if pend else "approval was rejected; run cancelled")
            approval_id = appr[0]["id"]
        if run["status"] == "needs_agent":
            raise ValueError("this run waits for an agent's decision: use continue_run")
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
            if not self._sees_label(p, r.get("user")):
                raise ValueError("no such run")
            sid = (r.get("params") or {}).get("session_id")
            if sid in self.sessions:
                r["session_id"] = sid
        if rid in self.run_states:
            r["session_id"] = self.run_states[rid]["session_id"]
        return r
