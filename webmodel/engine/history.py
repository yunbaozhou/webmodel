"""What happened in an ad-hoc session, kept for its owner: step log and a screenshot per step."""
from __future__ import annotations

import json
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
        kw: dict[str, Any] = {"result": {"steps": s.log}, "params": json.dumps(self._hist_summary(s), ensure_ascii=False)}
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

    def session_history(self, p: S.Principal, q: str | None = None, limit: int = 50, offset: int = 0) -> dict:
        """Ad-hoc sessions, open and finished: your own; admins see everyone's in the tenant."""
        res = self.db.search_session_runs(p.tenant, None if p.role == "admin" else p.label, q,
                                          max(1, min(limit, 200)), max(0, offset))
        for it in res["items"]:
            it["open"] = it.pop("session_id", None) in self.sessions
        return res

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
