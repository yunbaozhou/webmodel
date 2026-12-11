"""Scheduled workflow runs and page monitors (cron syntax, server time zone or WM_TZ)."""
from __future__ import annotations

import asyncio
import datetime as dt
import os
import time

from . import security as S
from .obs import log, warn

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


_tz_warned: set = set()


def schedule_tz():
    """WM_TZ as a time zone, or None for the machine's local time. Windows has no time zone database of its own:
    there the `tzdata` package provides it (a dependency on Windows). An unknown name falls back to local time."""
    name = os.environ.get("WM_TZ")
    if not (name and ZoneInfo):
        return None
    try:
        return ZoneInfo(name)
    except Exception:
        if name not in _tz_warned:
            _tz_warned.add(name)
            warn(f"WM_TZ={name}: unknown time zone (on Windows: pip install tzdata); schedules use the machine's local time")
        return None


def _field(spec: str, lo: int, hi: int) -> set[int]:
    out: set[int] = set()
    for part in spec.split(","):
        step = 1
        if "/" in part:
            part, st = part.split("/", 1)
            step = int(st)
            if step < 1:
                raise ValueError("bad step")
        if part in ("*", ""):
            a, b = lo, hi
        elif "-" in part:
            a, b = (int(x) for x in part.split("-", 1))
        else:
            a = b = int(part)
        if a < lo or b > hi or a > b:
            raise ValueError(f"cron value out of range {lo}-{hi}: {part}")
        out.update(range(a, b + 1, step))
    return out


def parse_cron(expr: str):
    f = expr.split()
    if len(f) != 5:
        raise ValueError("cron needs 5 fields: minute hour day-of-month month day-of-week")
    m, h, dom, mon, dow = (_field(f[0], 0, 59), _field(f[1], 0, 23), _field(f[2], 1, 31),
                          _field(f[3], 1, 12), {d % 7 for d in _field(f[4], 0, 7)})
    return m, h, dom, mon, dow, f[2] == "*", f[4] == "*"


def next_run(expr: str, after: float | None = None) -> float:
    m, h, dom, mon, dow, dom_any, dow_any = parse_cron(expr)
    tz = schedule_tz()
    t = dt.datetime.fromtimestamp(after or time.time(), tz).replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
    for _ in range(366 * 24 * 60):
        cron_dow = (t.weekday() + 1) % 7  # cron: 0 = Sunday
        day_ok = (t.day in dom and cron_dow in dow) if not (dom_any or dow_any) else \
                 ((t.day in dom) if not dom_any else True) and ((cron_dow in dow) if not dow_any else True)
        if t.month in mon and day_ok and t.hour in h and t.minute in m:
            return t.timestamp()
        if t.month not in mon or not day_ok:
            t = (t + dt.timedelta(days=1)).replace(hour=0, minute=0)
        elif t.hour not in h:
            t = (t + dt.timedelta(hours=1)).replace(minute=0)
        else:
            t += dt.timedelta(minutes=1)
    raise ValueError("cron expression never fires")


class Scheduler:
    def __init__(self, engine):
        self.e = engine
        self.task: asyncio.Task | None = None
        self.active: set[str] = set()  # schedules whose previous firing has not finished

    def create(self, p: S.Principal, name: str, kind: str, target: str, cron: str, params: dict | None = None) -> dict:
        p.require("admin")
        if kind not in ("workflow", "monitor"):
            raise ValueError("kind: workflow|monitor")
        nr = next_run(cron)
        if kind == "workflow":
            wf = self.e.get_workflow(p, target)
            if wf.get("status") != "published":
                raise ValueError("only published workflows can be scheduled (they run unattended)")
            self.e._check_params(p, wf, params)
        else:
            S.check_url(target)
        sid = self.e.db.put_schedule(p.tenant, name, kind, target, params, cron, p.label, nr)
        self.e._audit(p, "create_schedule", {"id": sid, "name": name, "kind": kind, "target": target, "cron": cron})
        return {"id": sid, "next_run": dt.datetime.fromtimestamp(nr).isoformat(timespec="minutes")}

    def list(self, p: S.Principal) -> list[dict]:
        out = []
        for r in self.e.db.list_schedules(p.tenant):
            r["params"] = {k: ("******" if isinstance(v, str) and v.startswith("secret:") else v) for k, v in r["params"].items()}
            out.append(r)
        return out

    def delete(self, p: S.Principal, sid: str) -> dict:
        p.require("admin")
        ok = self.e.db.delete_schedule(p.tenant, sid)
        self.e._audit(p, "delete_schedule", {"id": sid})
        return {"deleted": ok}

    def set_enabled(self, p: S.Principal, sid: str, enabled: bool) -> dict:
        p.require("admin")
        sch = next((x for x in self.e.db.list_schedules(p.tenant) if x["id"] == sid), None)
        if not sch:
            raise ValueError("no such schedule")
        self.e.db.update_schedule(sid, enabled=1 if enabled else 0, next_run=next_run(sch["cron"]))
        return {"id": sid, "enabled": enabled}

    async def run_now(self, p: S.Principal, sid: str) -> dict:
        p.require("admin")
        sch = next((x for x in self.e.db.list_schedules(p.tenant) if x["id"] == sid), None)
        if not sch:
            raise ValueError("no such schedule")
        if sid in self.active:
            raise ValueError("this schedule is still running its previous firing")
        runner = S.Principal(f"scheduler:{sch['id']}", f"schedule:{sch['name']}", sch["tenant"], "operator")
        await self._fire(runner, sch)
        self.e._audit(p, "run_schedule_now", {"id": sid})
        return {"id": sid, "last_status": next(x for x in self.e.db.list_schedules(p.tenant) if x["id"] == sid)["last_status"]}

    def start(self):
        if self.task is None:
            self.task = asyncio.get_running_loop().create_task(self._loop())

    async def _loop(self):
        while True:
            try:
                await self.tick()
            except Exception as e:  # noqa: BLE001
                warn(f"scheduler tick failed: {e}")
            await asyncio.sleep(20)

    async def tick(self, now: float | None = None):
        now = now or time.time()
        grace = self.e.s.misfire_grace_s
        for sch in self.e.db.list_schedules():
            if not sch["enabled"] or (sch["next_run"] or 0) > now:
                continue
            late = now - (sch["next_run"] or now)
            nxt = next_run(sch["cron"], now)
            if grace >= 0 and late > grace:
                # the service was down (or the machine asleep) at the planned time: do not run a morning job at night
                self.e.db.update_schedule(sch["id"], next_run=nxt, last_status=f"missed: {int(late // 60)} min late, skipped")
                self.e.notifier.notify("schedule_failed", tenant=sch["tenant"], schedule=sch["name"],
                                       status=f"missed (service was not running {int(late // 60)} min ago)")
                log("schedule missed", schedule=sch["id"], late_s=int(late))
                continue
            if sch["id"] in self.active:
                self.e.db.update_schedule(sch["id"], next_run=nxt, last_status="skipped: previous run still in progress")
                log("schedule skipped (overlap)", schedule=sch["id"])
                continue
            self.e.db.update_schedule(sch["id"], last_run=now, next_run=nxt)
            p = S.Principal(f"scheduler:{sch['id']}", f"schedule:{sch['name']}", sch["tenant"], "operator")
            asyncio.get_running_loop().create_task(self._fire(p, sch))

    async def _fire(self, p: S.Principal, sch: dict):
        log("schedule fired", schedule=sch["id"], kind=sch["kind"], target=sch["target"])
        self.active.add(sch["id"])
        try:
            if sch["kind"] == "workflow":
                wf = self.e.db.get_workflow(p.tenant, sch["target"])
                if not wf or wf.get("status") != "published":
                    raise ValueError("workflow missing or no longer published")
                res = await self.e.run_workflow(p, sch["target"], sch["params"], _kind="schedule")
                status = res.get("status")
            else:
                res = await self.e.check_page_health(p, sch["target"], (sch["params"] or {}).get("login_state"))
                status = "changed" if res.get("missing_from_live") else "ok"
        except Exception as e:  # noqa: BLE001
            status = f"error: {str(e)[:200]}"
        finally:
            self.active.discard(sch["id"])
        self.e.db.update_schedule(sch["id"], last_status=status)
        if status not in ("succeeded", "ok", "changed"):
            self.e.notifier.notify("schedule_failed", tenant=p.tenant, schedule=sch["name"], status=status)
