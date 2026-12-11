"""The engine behind every interface. Production concerns live here:

identity & tenancy      every call carries a Principal; sessions belong to their creator; data is tenant-scoped
network guard           every request of every browser context passes security.check_url (allowlist + SSRF block)
dialogs                 dismissed by default; a step must ask for {"dialog": "accept"}
risk & approvals        risky clicks (delete/pay/submit/approve...) stop for human approval unless the workflow is published
healing policy          'safe': auto-heal only read/input steps; write/risky heals need approval; persisted only on success
post-conditions         per-step `expect`, workflow-level `success`
secrets                 vault refs {{secret:name}}, password fields auto-parameterised, values redacted everywhere
login recovery          a step that lands on a login page runs the site's login workflow and continues
captcha                 detected -> run/session pauses with status needs_human (admin can take over remotely)
runs                    sync or background (worker pool), resumable after approval / human help, traced on failure

The package is laid out by area. `Engine` (core.py) is one object built from these parts:

  sessions.py   open / observe / close browser sessions, page-model sync, take-over
  actions.py    act(): executing steps, healing, login recovery, recording
  approvals.py  approvals for risky steps
  data.py       extract_data, network_data, datasets, uploads and downloads
  pages.py      page-model store, health checks, versions
  workflows.py  saving, editing, publishing workflows
  runs.py       workflow runs: start, pause, resume, cancel
  history.py    history of ad-hoc sessions, step screenshots
  admin.py      overview, system info, network policy, secrets and sites
  session.py    the in-memory Session object
"""
from ..version import VERSION
from .core import Engine
from .pages import diff_pages
from .session import NeedsAction, Session

__all__ = ["Engine", "Session", "NeedsAction", "VERSION", "diff_pages"]
