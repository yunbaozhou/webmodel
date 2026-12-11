"""Risky steps wait for a person: asking for an approval, binding it to the form, deciding it."""
from __future__ import annotations

import asyncio
import hashlib
import json
import time

from .. import executor as X
from .. import security as S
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
        aid = self.db.create_approval(tenant=s.owner.tenant, user=s.owner.label, session_id=s.id, run_id=s.run_id,
                                      page_id=s.page_id, url=s.page.url, step=clean_step,
                                      element={k: (el or {}).get(k) for k in ("name", "role", "context", "text")},
                                      reason=reason, shot=shot)
        s.status = "needs_approval"
        self.metrics.inc("approvals_requested")
        self.notifier.notify("approval_requested", tenant=s.owner.tenant, approval_id=aid, session_id=s.id,
                             run_id=s.run_id, reason=reason, url=s.page.url)
        self._audit(s.owner, "approval_requested", {"approval_id": aid, "reason": reason, "step": clean_step}, s.id, s.run_id)
        return {"approval_id": aid, "reason": reason, "step_index": index,
                "how": "an admin approves it (admin UI or POST /v1/decide_approval); then call act again with the "
                       "same remaining steps and approval_id, or resume_run(run_id) for workflow runs"}

    def decide_approval(self, p: S.Principal, aid: str, approve: bool, note: str = "") -> dict:
        p.require("admin")
        cur = self.db.get_approval(p.tenant, aid)
        if not cur:
            raise ValueError("no such approval")
        import os
        if cur["user"] == p.label and approve and os.environ.get("WM_ALLOW_SELF_APPROVE") != "1":
            raise PermissionError("separation of duties: the requester cannot approve their own action")
        a = self.db.decide_approval(p.tenant, aid, "approved" if approve else "rejected", p.label, note)
        self._audit(p, "approval_decided", {"approval_id": aid, "approved": approve, "note": note},
                    a["session_id"], a["run_id"])
        self.notifier.emit("approval", p.tenant, approval_id=aid, status=a["status"])
        if not approve and a.get("run_id") and a["run_id"] in self.run_states:
            st = self.run_states.pop(a["run_id"])
            self.db.update_run(a["run_id"], status="cancelled", error=f"approval rejected: {note}", finished=time.time())
            asyncio.get_running_loop().create_task(self._close(st["session_id"]))
        return {"approval_id": aid, "status": a["status"], "run_id": a.get("run_id"), "session_id": a.get("session_id")}
