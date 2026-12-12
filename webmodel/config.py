"""All settings, from environment variables (12-factor). See docs/operations.md for the full table."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _b(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _list(name: str) -> list[str]:
    return [x.strip().lower() for x in os.environ.get(name, "").split(",") if x.strip()]


@dataclass
class Settings:
    data: Path = field(default_factory=lambda: Path(os.environ.get("WM_DATA", "wm_data")).resolve())
    host: str = field(default_factory=lambda: os.environ.get("WM_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _i("WM_PORT", 8800))
    legacy_token: str | None = field(default_factory=lambda: os.environ.get("WM_API_TOKEN"))
    dev_mode: bool = field(default_factory=lambda: _b("WM_DEV", False))

    # network guard
    allowed_hosts: list[str] = field(default_factory=lambda: _list("WM_ALLOWED_HOSTS"))
    # True: sessions may only reach allowed_hosts. False: any public website, plus allowed_hosts (which is then
    # only needed for internal addresses). Unset: restricted exactly when a list is given, as before 3.4.
    # These three are the *startup* network policy; an admin can replace it at runtime (admin console -> 系統),
    # and the stored policy then wins over the environment until it is reset.
    restrict_hosts: bool = field(default_factory=lambda: _b("WM_RESTRICT_HOSTS", bool(_list("WM_ALLOWED_HOSTS"))))
    block_private: bool = field(default_factory=lambda: _b("WM_BLOCK_PRIVATE", True))
    # strict: every request must match WM_ALLOWED_HOSTS. public: top-level navigations and write requests must match;
    # read-only sub-resources (scripts, images, CDN, iframes) may load from any public host
    subresource_policy: str = field(default_factory=lambda: os.environ.get("WM_SUBRESOURCE_POLICY", "strict").lower())
    egress_proxy: bool = field(default_factory=lambda: _b("WM_EGRESS_PROXY", True))   # enforce the guard at connection level
    upstream_proxy: str | None = field(default_factory=lambda: os.environ.get("WM_UPSTREAM_PROXY") or None)
    allow_self: bool = field(default_factory=lambda: _b("WM_ALLOW_SELF", False))      # let sessions open webmodel's own port

    # browser / sessions
    headless: bool = field(default_factory=lambda: not _b("WM_HEADED", False))
    max_sessions: int = field(default_factory=lambda: _i("WM_MAX_SESSIONS", 8))
    max_sessions_per_user: int = field(default_factory=lambda: _i("WM_MAX_SESSIONS_PER_USER", 3))
    idle_timeout: int = field(default_factory=lambda: _i("WM_IDLE_TIMEOUT", 900))
    step_timeout_ms: int = field(default_factory=lambda: _i("WM_STEP_TIMEOUT_MS", 8000))
    max_steps_per_call: int = field(default_factory=lambda: _i("WM_MAX_STEPS_PER_CALL", 60))
    max_elements: int = field(default_factory=lambda: _i("WM_MAX_ELEMENTS", 400))
    verify_budget_s: int = field(default_factory=lambda: _i("WM_VERIFY_BUDGET_S", 6))  # locator verification per model

    # safety
    approval_mode: str = field(default_factory=lambda: os.environ.get("WM_APPROVAL_MODE", "risky"))  # off|risky|writes
    heal_mode: str = field(default_factory=lambda: os.environ.get("WM_HEAL_MODE", "safe"))  # auto|safe|off
    dialog_policy: str = field(default_factory=lambda: os.environ.get("WM_DIALOG_POLICY", "dismiss"))  # dismiss|accept
    # 1: an admin may also decide approvals addressed to another user (cover for absence). 0: only the owner decides.
    # A workflow step that fails: 'pause' hands the run to the agent (it can correct the step and go on; the corrected
    # script becomes a new draft), 'fail' ends the run. A paused run nobody continues fails after agent_wait_s.
    on_stuck: str = field(default_factory=lambda: os.environ.get("WM_ON_STUCK", "pause").lower())
    agent_wait_s: int = field(default_factory=lambda: _i("WM_AGENT_WAIT", 600))
    # How long act / run_workflow wait inside the call for a person to decide an approval. Approved in that time, the
    # work goes on in the same call. 0 = return needs_approval at once.
    approval_wait_s: int = field(default_factory=lambda: _i("WM_APPROVAL_WAIT", 45))
    admin_approves: bool = field(default_factory=lambda: _b("WM_ADMIN_APPROVES", True))
    approval_ttl_s: int = field(default_factory=lambda: _i("WM_APPROVAL_TTL", 3600))
    approval_bind: str = field(default_factory=lambda: os.environ.get("WM_APPROVAL_BIND", "form").lower())  # form|off
    risky_words: str = field(default_factory=lambda: os.environ.get("WM_RISKY_WORDS", ""))  # extra regex alternatives

    # ops
    workers: int = field(default_factory=lambda: _i("WM_WORKERS", 4))
    rate_limit_per_min: int = field(default_factory=lambda: _i("WM_RATE_LIMIT", 240))
    trace_mode: str = field(default_factory=lambda: os.environ.get("WM_TRACE", "on_failure"))  # off|on_failure|always
    retention_days: int = field(default_factory=lambda: _i("WM_RETENTION_DAYS", 14))
    audit_retention_days: int = field(default_factory=lambda: _i("WM_AUDIT_RETENTION_DAYS", 180))
    misfire_grace_s: int = field(default_factory=lambda: _i("WM_MISFIRE_GRACE", 300))
    # a picture of the page after each step: off | runs (workflow runs only) | all (also ad-hoc sessions: session history)
    # 1: the first time an agent opens a page, the service explores it in the background (opens tabs, dropdowns,
    # dialogs in a separate tab, never sending writes) so that every control is in the page model from then on.
    auto_explore: bool = field(default_factory=lambda: _b("WM_AUTO_EXPLORE", True))
    explore_budget_s: int = field(default_factory=lambda: _i("WM_EXPLORE_BUDGET", 25))
    # Waiting between steps. A page at rest is done after fast_settle_ms; one that is changing gets the full quiet
    # period after its last change. Workflow runs use the shorter pair. 0 = always wait the full quiet period.
    fast_settle_ms: int = field(default_factory=lambda: _i("WM_FAST_SETTLE_MS", 60))
    step_shots: str = field(default_factory=lambda: os.environ.get("WM_STEP_SHOTS", "all").lower())
    net_capture: bool = field(default_factory=lambda: _b("WM_NET_CAPTURE", True))     # keep recent JSON API responses per session
    net_capture_kb: int = field(default_factory=lambda: _i("WM_NET_CAPTURE_KB", 512))  # max size of one captured body
    webhook_url: str | None = field(default_factory=lambda: os.environ.get("WM_WEBHOOK_URL"))
    log_json: bool = field(default_factory=lambda: _b("WM_LOG_JSON", True))
    secret_key: str | None = field(default_factory=lambda: os.environ.get("WM_SECRET_KEY"))

    def dirs(self):
        for d in ("traces", "shots", "states", "uploads", "downloads"):
            (self.data / d).mkdir(parents=True, exist_ok=True)
        return self


_settings: Settings | None = None


def settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
        _settings.data.mkdir(parents=True, exist_ok=True)
        _settings.dirs()
    return _settings


def reset_settings():
    """Tests: re-read the environment."""
    global _settings
    _settings = None
