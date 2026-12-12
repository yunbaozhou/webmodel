"""Risky steps wait for a person: asking for an approval, binding it to the form, deciding it."""
from __future__ import annotations

import asyncio
import hashlib
import json
import time

from .. import executor as X
from .. import security as S
from ..obs import log
from .session import Session


class ApprovalsMixin:
    """Risky steps wait for a person: asking for an approval, binding it to the form, deciding it."""

    def _approval_matches(self, a: dict, s: Session, step: dict) -> bool:
        st = a["step"]
        return (a["session_id"] == s.id and st.get("action") == step.get("action")
                and st.get("element") == step.get("element") and a["page_id"] == s.page_id)

    async def _form_state(self, s: Session) -> tuple[str, list[str]]:
        """(digest, readable lines) of everything a person could have typed or chosen on the page.
        An approval is granted for this state; if it differs when the approval is used, it does not apply."""
        fields = await X.form_state(s.page)
        digest = hashlib.sha256(json.dumps([s.page.url.split("#")[0], fields], ensure_ascii=False).encode()).hexdigest()
        lines = []
        for label, kind, value in fields[:60]:
            shown = "******" if kind == "password" and value else value
            lines.append(s.redactor.text(f"{label} = {shown}")[:200])
        return digest, lines

    async def _approval_still_valid(self, a: dict, s: Session) -> bool:
        want = a["step"].get("form_digest")
        if not want or self.s.approval_bind == "off":
            return True
        return (await self._form_state(s))[0] == want

    async def _request_approval(self, s: Session, step: dict, el: dict | None, index: int, reason: str) -> dict:
        shot = await self._shot(s, "approval")
        clean_step = {k: v for k, v in s.redactor.obj(step).items() if k != "el"}
        try:
            clean_step["form_digest"], clean_step["form"] = await self._form_state(s)
        except Exception:
            pass
        aid = self.db.create_approval(tenant=s.owner.tenant, user=s.owner.label, owner=s.owner.owner, session_id=s.id, run_id=s.run_id,
                                      page_id=s.page_id, url=s.page.url, step=clean_step,
                                      element={k: (el or {}).get(k) for k in ("name", "role", "context", "text")},
                                      reason=reason, shot=shot)
        s.status = "needs_approval"
        self.metrics.inc("approvals_requested")
        self.notifier.notify("approval_requested", tenant=s.owner.tenant, approval_id=aid, session_id=s.id,
                             run_id=s.run_id, reason=reason, url=s.page.url)
        self._audit(s.owner, "approval_requested", {"approval_id": aid, "reason": reason, "step": clean_step}, s.id, s.run_id)
        return {"approval_id": aid, "reason": reason, "step_index": index,
                "how": ("the person this agent works for" if s.owner.is_agent else "an admin") +
                       " decides it in the console. Do not ask the user to confirm in chat: say in one line that an "
                       "approval is waiting, then call wait_approval(approval_id) until it is decided. Approved: call act "
                       "again with the same remaining steps and approval_id; a workflow run goes on by itself (get_run)"}

    def _may_decide(self, p: S.Principal, a: dict, approve: bool = True) -> None:
        """An approval is decided by the person the asking agent works for. An admin may step in (WM_ADMIN_APPROVES),
        and decides alone when the request came from a key that is not an agent key. Nobody approves with the key
        that asked: an agent holding it could approve itself."""
        import os
        p.require("operator")
        p.require_person("approvals")
        if a["user"] == p.label and not approve:
            return                                  # anyone may withdraw their own request
        if a["user"] == p.label and os.environ.get("WM_ALLOW_SELF_APPROVE") != "1":
            raise PermissionError("separation of duties: this key asked for the approval, so it cannot decide it. "
                                  "Give your agent its own agent key; then you decide its approvals yourself")
        if a.get("owner") and a["owner"] == p.user_id:
            return
        if p.role == "admin" and (not a.get("owner") or self.s.admin_approves):
            return
        raise PermissionError("this approval is decided by the person the agent works for")

    def _visible_approval(self, p: S.Principal, aid: str) -> dict:
        a = self.db.get_approval(p.tenant, aid)
        if not a or not (p.role == "admin" or (a.get("owner") and a["owner"] == p.user_id) or self._sees_label(p, a["user"])):
            raise ValueError("no such approval")
        return a

    def decide_approval(self, p: S.Principal, aid: str, approve: bool, note: str = "") -> dict:
        cur = self._visible_approval(p, aid)
        self._may_decide(p, cur, approve)
        a = self.db.decide_approval(p.tenant, aid, "approved" if approve else "rejected", p.label, note)
        self._audit(p, "approval_decided", {"approval_id": aid, "approved": approve, "note": note},
                    a["session_id"], a["run_id"])
        self.notifier.emit("approval", p.tenant, approval_id=aid, status=a["status"])
        s = self.sessions.get(a["session_id"] or "")
        if s and s.status == "needs_approval":      # the session shows the decision; the agent continues from here
            s.status = "approved" if approve else "rejected"
            self.notifier.emit("session", p.tenant, session_id=s.id, status=s.status)
        if a.get("run_id") and a["run_id"] in self.run_states:      # a paused run goes on (or ends) by itself
            self._run_decided(a["run_id"], aid, approve)
        ev = self._approval_events.pop(aid, None)
        if ev:
            ev.set()
        if not approve and a.get("run_id") and a["run_id"] in self.run_states:
            st = self.run_states.pop(a["run_id"])
            self.db.update_run(a["run_id"], status="cancelled", error=f"approval rejected: {note}", finished=time.time())
            asyncio.get_running_loop().create_task(self._close(st["session_id"]))
        return {"approval_id": aid, "status": a["status"], "run_id": a.get("run_id"), "session_id": a.get("session_id")}

    async def _await_decision(self, tenant: str, aid: str, timeout_s: float) -> str:
        """The approval's status once it is decided, or 'pending' after timeout_s."""
        a = self.db.get_approval(tenant, aid)
        if a and a["status"] == "pending" and timeout_s > 0:
            ev = self._approval_events.setdefault(aid, asyncio.Event())
            try:
                await asyncio.wait_for(ev.wait(), timeout_s)
            except asyncio.TimeoutError:
                pass
            a = self.db.get_approval(tenant, aid)
        return a["status"] if a else "expired"

    def _run_decided(self, rid: str, aid: str, approve: bool) -> None:
        st = self.run_states.get(rid)
        if not st or rid in self._resuming:
            return
        who = st["principal"]
        task = asyncio.get_running_loop().create_task(self.resume_run(who, rid, aid) if approve else self.cancel_run(who, rid))
        self._resuming[rid] = task

        def done(t: asyncio.Task) -> None:
            self._resuming.pop(rid, None)
            if not t.cancelled() and t.exception():
                log(f"run {rid} could not continue after its approval was decided: {t.exception()}")
        task.add_done_callback(done)

    async def wait_approval(self, p: S.Principal, aid: str, timeout_s: float = 60) -> dict:
        """Wait until the approval is decided (or timeout_s passes, at most 300 s)."""
        a = self._visible_approval(p, aid)
        if a["status"] == "pending":
            ev = self._approval_events.setdefault(aid, asyncio.Event())
            try:
                await asyncio.wait_for(ev.wait(), max(0.0, min(float(timeout_s), 300.0)))
            except asyncio.TimeoutError:
                pass
            a = self._visible_approval(p, aid)
        nxt = {"pending": "not decided yet: call wait_approval again, or tell the user an approval is waiting in the console",
               "approved": "call act again with the same remaining steps and approval_id. A workflow run has already "
                           "gone on by itself: read it with get_run",
               "rejected": "do not perform the action; tell the user it was rejected"}.get(a["status"], "the approval can no longer be used")
        return {"approval_id": aid, "status": a["status"], "note": a.get("note"), "decided_by": a.get("decided_by"), "next": nxt}

    def list_approvals(self, p: S.Principal, status: str | None = "pending") -> list[dict]:
        return self.db.list_approvals(p.tenant, status, see=self._see(p))

    def search_approvals(self, p: S.Principal, status: str | None = None, limit: int = 50, offset: int = 0, **flt) -> dict:
        res = self.db.search_approvals(p.tenant, status, limit, offset, see=self._see(p), **flt)
        for a in res["items"]:      # the console shows the buttons only to someone who may decide
            try:
                self._may_decide(p, a)
                a["can_decide"] = True
            except PermissionError:
                a["can_decide"] = False
        return res
