"""What happened in an ad-hoc session, kept for its owner: step log and a screenshot per step."""
from __future__ import annotations

import copy
import json
import shutil
import time
from pathlib import Path
from typing import Any

from .. import security as S
from ..obs import warn
from .session import Session


class HistoryMixin:
    """What happened in an ad-hoc session, kept for its owner: step log and a screenshot per step."""

    def _hist_summary(self, s: Session) -> dict:
        return {"url": s.start_url, "session_id": s.id, "steps": len(s.log),
                "failed": sum(1 for r in s.log if r.get("status") == "error")}

    def _hist_save(self, s: Session, final: bool = False) -> None:
        """Write the session's step log to its history record (after every call, and when the session ends)."""
        if not s.hist_id:
            return
        if len(s.log) > 1000:                 # a very long session keeps its most recent steps
            del s.log[:len(s.log) - 1000]
        # script: the same steps in the form a workflow replays (locators, parameters instead of secret values), so that
        # the session can be saved as a workflow later, after it is closed
        script = [{k: v for k, v in h.items() if k != "secret_param"} for h in s.history]
        kw: dict[str, Any] = {"result": {"steps": s.log, "script": script,
                                         "secret_params": sorted({h["secret_param"] for h in s.history if h.get("secret_param")})},
                              "params": json.dumps(self._hist_summary(s), ensure_ascii=False)}
        if final:
            kw.update(status="closed", finished=time.time())
        try:
            self.db.update_run(s.hist_id, **kw)
            self.notifier.emit("run", s.owner.tenant, run_id=s.hist_id, status="closed" if final else "running")
        except Exception as e:  # noqa: BLE001 - history must never break the session itself
            warn(f"session history not saved: {e}")

    async def _hist_event(self, s: Session, action: str, **info) -> None:
        """One history entry for something that is not an act() step: data extraction, a person taking over."""
        if not s.hist_id:
            return
        s.hist_n += 1
        rec: dict[str, Any] = {"i": s.hist_n, "action": action, "status": "ok", "ts": time.time(), **info}
        if self.s.step_shots == "all" and await self._step_shot(s, s.hist_n, s.hist_id):
            rec["shot"] = True
        s.log.append(s.redactor.obj(rec))
        self._hist_save(s)

    def session_history(self, p: S.Principal, q: str | None = None, limit: int = 50, offset: int = 0, **flt) -> dict:
        """Ad-hoc sessions, open and finished: your own and your agents'; admins see everyone's in the tenant.
        flt: user, site, since, until, status (running | closed | failed | failed_steps)."""
        res = self.db.search_session_runs(p.tenant, self._labels(p), q,
                                          max(1, min(limit, 200)), max(0, offset), **flt)
        for it in res["items"]:
            it["open"] = it.pop("session_id", None) in self.sessions
        res["people"] = self.db.run_people(p.tenant, self._labels(p))
        return res

    # ---- deleting records ----------------------------------------------------------------------------------------
    def delete_runs(self, p: S.Principal, run_ids: list[str]) -> dict:
        """Delete finished workflow runs or session histories with their screenshots. Your own and your agents';
        an admin any. What is still running, paused or open is left alone and reported."""
        p.require("operator")
        p.require_person("deleting records")
        deleted, kept = [], {}
        for rid in list(dict.fromkeys(run_ids or []))[:500]:
            r = self.db.get_run(p.tenant, rid)
            if not r or not self._sees_label(p, r.get("user")):
                kept[rid] = "no such record"
            elif r["status"] in ("queued", "running", "needs_approval", "needs_human", "needs_agent") or rid in self.run_states \
                    or (r.get("params") or {}).get("session_id") in self.sessions:
                kept[rid] = "still in progress"
            else:
                self.db.delete_run(p.tenant, rid)
                shutil.rmtree(self.step_shot_path(p.tenant, rid, 0).parent, ignore_errors=True)
                if r.get("trace"):
                    Path(r["trace"]).unlink(missing_ok=True)
                deleted.append(rid)
        if deleted:
            self._audit(p, "delete_runs", {"count": len(deleted), "run_ids": deleted[:50]})
        return {"deleted": len(deleted), "kept": kept}

    def save_workflow_from_history(self, p: S.Principal, run_id: str, name: str, description: str = "") -> dict:
        """Turn the steps of a finished (or still open) session into a draft workflow."""
        p.require("operator")
        r = self.get_run(p, run_id)
        if r.get("kind") != "session":
            raise ValueError("this is a workflow run; only the history of a session can be saved as a workflow")
        res, meta = r.get("result") or {}, r.get("params") or {}
        script = copy.deepcopy(res.get("script") or [])
        if not script:
            raise ValueError("this session has no recorded steps to replay (it only read pages, or it is older than 4.4)")
        return self.save_workflow(p, name, steps=script, start_url=meta.get("url") or r.get("ref"), description=description,
                                  secret_params=res.get("secret_params"))

    def step_shot_path(self, tenant: str, run_id: str, i: int) -> Path:
        return self.s.data / "shots" / tenant / "runs" / run_id / f"{int(i)}.jpg"

    async def _step_shot(self, s: Session, i: int, run_id: str | None = None) -> bool:
        """What the page looked like after step i of a run or session (JPEG; shown on the timeline in the console)."""
        try:
            path = self.step_shot_path(s.owner.tenant, run_id or s.run_id, i)
            path.parent.mkdir(parents=True, exist_ok=True)
            await s.page.screenshot(path=str(path), type="jpeg", quality=55, timeout=4000)
            return True
        except Exception:
            return False
