"""Persistence (SQLite, WAL). One file: <WM_DATA>/webmodel.db.

Everything is tenant-scoped. Page models and workflows keep full version history.
All methods are synchronous and short; a process-wide lock serialises writers.

`DB` (core.py) is one object; its methods are grouped by table in the modules next to it:
users, pages, workflows, runs, approvals, audit, schedules, credentials, service_settings.
"""
from .core import DB
from .schema import ROLES
from .util import hash_key, new_id

__all__ = ["DB", "ROLES", "hash_key", "new_id"]
