"""The engine and scheduler the tools act on (created on first use), and the caller of the current request."""
from __future__ import annotations

from .. import security as S

_engine = None

_scheduler = None


def engine():
    global _engine, _scheduler
    if _engine is None:
        from ..engine import Engine
        from ..scheduler import Scheduler
        _engine = Engine()
        _scheduler = Scheduler(_engine)
    return _engine


def scheduler():
    engine()
    return _scheduler


def me() -> S.Principal:
    return S.current()
