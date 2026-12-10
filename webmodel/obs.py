"""Observability: structured logs, Prometheus metrics, webhook notifications."""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from collections import defaultdict

import httpx

from .config import settings


class _JsonFmt(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        d = {"ts": round(r.created, 3), "level": r.levelname.lower(), "msg": r.getMessage()}
        extra = getattr(r, "extra", None)
        if extra:
            d.update(extra)
        return json.dumps(d, ensure_ascii=False, default=str)


def get_logger() -> logging.Logger:
    log = logging.getLogger("webmodel")
    if not log.handlers:
        h = logging.StreamHandler(sys.stderr)
        h.setFormatter(_JsonFmt() if settings().log_json else logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(h)
        log.setLevel(logging.INFO)
        log.propagate = False
    return log


def log(msg: str, **extra):
    get_logger().info(msg, extra={"extra": extra} if extra else None)


def warn(msg: str, **extra):
    get_logger().warning(msg, extra={"extra": extra} if extra else None)


class Metrics:
    """Minimal Prometheus text exposition (no client library needed)."""

    def __init__(self):
        self.counters: dict[tuple, float] = defaultdict(float)
        self.hist_sum: dict[tuple, float] = defaultdict(float)
        self.hist_cnt: dict[tuple, int] = defaultdict(int)
        self.gauges: dict[str, callable] = {}
        self.started = time.time()

    def inc(self, name: str, n: float = 1, **labels):
        self.counters[(name, tuple(sorted(labels.items())))] += n

    def observe(self, name: str, value: float, **labels):
        k = (name, tuple(sorted(labels.items())))
        self.hist_sum[k] += value
        self.hist_cnt[k] += 1

    def gauge(self, name: str, fn):
        self.gauges[name] = fn

    @staticmethod
    def _lbl(labels) -> str:
        if not labels:
            return ""
        return "{" + ",".join(f'{k}="{str(v).replace(chr(34), "")}"' for k, v in labels) + "}"

    def render(self) -> str:
        out = [f"webmodel_uptime_seconds {time.time() - self.started:.0f}"]
        for (n, l), v in sorted(self.counters.items()):
            out.append(f"webmodel_{n}_total{self._lbl(l)} {v}")
        for (n, l), v in sorted(self.hist_sum.items()):
            out.append(f"webmodel_{n}_seconds_sum{self._lbl(l)} {v:.3f}")
            out.append(f"webmodel_{n}_seconds_count{self._lbl(l)} {self.hist_cnt[(n, l)]}")
        for n, fn in self.gauges.items():
            try:
                out.append(f"webmodel_{n} {fn()}")
            except Exception:
                pass
        return "\n".join(out) + "\n"


class Notifier:
    """POST JSON events to WM_WEBHOOK_URL (Slack/Feishu/DingTalk/WeCom bots or your own endpoint).
    Events: approval_requested, run_failed, needs_human, page_changed, schedule_failed."""

    def __init__(self):
        self.url = settings().webhook_url
        self.sent: list[dict] = []  # last events, for the admin UI
        self.subs: dict[int, tuple[str, asyncio.Queue]] = {}   # console connections (server-sent events)
        self._n = 0

    def subscribe(self, tenant: str) -> tuple[int, asyncio.Queue]:
        self._n += 1
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self.subs[self._n] = (tenant, q)
        return self._n, q

    def unsubscribe(self, sid: int):
        self.subs.pop(sid, None)

    def emit(self, kind: str, tenant: str, **payload):
        """Tell connected consoles that something changed (ids only; they re-fetch what they show). No webhook."""
        msg = {"event": kind, "ts": time.time(), **payload}
        for t, q in list(self.subs.values()):
            if t == tenant:
                try:
                    q.put_nowait(msg)
                except asyncio.QueueFull:
                    pass

    def notify(self, event: str, **payload):
        msg = {"event": event, "ts": time.time(), **payload}
        self.sent = (self.sent + [msg])[-100:]
        if payload.get("tenant"):
            self.emit(event, payload["tenant"], **{k: v for k, v in payload.items()
                                                   if k not in ("tenant", "screenshot") and isinstance(v, (str, int, float))})
        log(f"event {event}", **{k: v for k, v in payload.items() if k in ("tenant", "run_id", "approval_id", "page_id", "session_id")})
        if not self.url:
            return
        text = f"[webmodel] {event}: " + ", ".join(f"{k}={v}" for k, v in payload.items() if isinstance(v, (str, int, float)))
        body = {**msg, "text": text, "msg_type": "text", "content": {"text": text}, "msgtype": "text"}

        async def _post():
            try:
                async with httpx.AsyncClient(timeout=10) as c:
                    await c.post(self.url, json=body)
            except Exception as e:  # noqa: BLE001
                warn(f"webhook failed: {e}")
        try:
            asyncio.get_running_loop().create_task(_post())
        except RuntimeError:
            pass
