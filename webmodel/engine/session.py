"""A browser session as the engine holds it in memory."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from .. import security as S


class NeedsAction(Exception):
    pass


@dataclass
class Session:
    id: str
    owner: S.Principal
    context: Any
    page: Any
    start_url: str = ""
    created: float = field(default_factory=time.time)
    last_used: float = field(default_factory=time.time)
    history: list[dict] = field(default_factory=list)
    view: list[str] = field(default_factory=list)
    page_id: str = ""
    synced_url: str = ""
    fp: str = ""
    status: str = "active"  # active | needs_human | needs_approval | approved | rejected (decided, agent not back yet)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    redactor: S.Redactor = field(default_factory=S.Redactor)
    dialogs: list[dict] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    dialog_override: str | None = None
    tracing: bool = False
    run_id: str | None = None
    nav_status: int | None = None                     # HTTP status of the last top-level navigation
    writes: list[str] = field(default_factory=list)   # non-GET requests the current step sent (audit)
    net: list[dict] = field(default_factory=list)     # recent JSON API responses (network_data)
    # history of an ad-hoc session (one opened by an agent, not by a workflow run): kept as a run record of kind
    # "session" so its owner can look at it after the session is gone
    hist_id: str | None = None
    hist_n: int = 0                                   # last step number handed out
    log: list[dict] = field(default_factory=list)
    last_trigger: tuple | None = None                  # (page id, element id) of the click that just ran on this page
    paused_run: str | None = None                      # the run this session belongs to while an agent repairs it
    explore_now: bool = False                          # someone is waiting for this page's exploration to finish
    internal: bool = False                             # opened by the service itself (a workflow run), not by an agent
    waited_empty: set = field(default_factory=set)    # addresses where we already waited for a late render
    net_bytes: int = 0
