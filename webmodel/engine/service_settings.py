"""Service settings an admin changes in the console: in force at once, kept across restarts."""
from __future__ import annotations

from typing import Any

from .. import security as S

# key -> (group, kind, choices or (min, max), environment variable). Only settings the service reads each time it needs
# them are here: changing them needs no restart. What is fixed when the service starts (address, worker pool, secrets,
# browser) stays in config.env and is shown read-only.
EDITABLE: dict[str, tuple[str, str, Any, str]] = {
    "approval_mode": ("approvals", "choice", ("off", "risky", "writes"), "WM_APPROVAL_MODE"),
    "admin_approves": ("approvals", "bool", None, "WM_ADMIN_APPROVES"),
    "approval_wait_s": ("approvals", "int", (0, 300), "WM_APPROVAL_WAIT"),
    "approval_ttl_s": ("approvals", "int", (60, 86400), "WM_APPROVAL_TTL"),
    "approval_bind": ("approvals", "choice", ("form", "off"), "WM_APPROVAL_BIND"),
    "on_stuck": ("runs", "choice", ("pause", "fail"), "WM_ON_STUCK"),
    "agent_wait_s": ("runs", "int", (30, 3600), "WM_AGENT_WAIT"),
    "heal_mode": ("runs", "choice", ("safe", "auto", "off"), "WM_HEAL_MODE"),
    "step_timeout_ms": ("runs", "int", (1000, 60000), "WM_STEP_TIMEOUT_MS"),
    "fast_settle_ms": ("runs", "int", (0, 500), "WM_FAST_SETTLE_MS"),
    "step_shots": ("runs", "choice", ("all", "runs", "off"), "WM_STEP_SHOTS"),
    "trace_mode": ("runs", "choice", ("on_failure", "always", "off"), "WM_TRACE"),
    "auto_explore": ("explore", "bool", None, "WM_AUTO_EXPLORE"),
    "explore_budget_s": ("explore", "int", (5, 180), "WM_EXPLORE_BUDGET"),
    "max_sessions": ("capacity", "int", (1, 64), "WM_MAX_SESSIONS"),
    "max_sessions_per_user": ("capacity", "int", (1, 64), "WM_MAX_SESSIONS_PER_USER"),
    "idle_timeout": ("capacity", "int", (60, 86400), "WM_IDLE_TIMEOUT"),
    "rate_limit_per_min": ("capacity", "int", (10, 100000), "WM_RATE_LIMIT"),
    "retention_days": ("capacity", "int", (1, 3650), "WM_RETENTION_DAYS"),
    "audit_retention_days": ("capacity", "int", (1, 3650), "WM_AUDIT_RETENTION_DAYS"),
}
_KEY = "service_settings"


def _coerce(key: str, value: Any) -> Any:
    _, kind, spec, _ = EDITABLE[key]
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true or false")
        return value
    if kind == "choice":
        if value not in spec:
            raise ValueError(f"{key} must be one of {spec}")
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
        raise ValueError(f"{key} must be a whole number")
    if not spec[0] <= int(value) <= spec[1]:
        raise ValueError(f"{key} must be between {spec[0]} and {spec[1]}")
    return int(value)


class ServiceSettingsMixin:
    """Service settings an admin changes in the console: in force at once, kept across restarts."""

    def _load_service_settings(self) -> None:
        """Called once at start: remember what the configuration file said, then apply what the console saved."""
        self._startup_settings = {k: getattr(self.s, k) for k in EDITABLE}
        row = self.db.get_setting(_KEY)
        for k, v in ((row or {}).get("value") or {}).items():
            try:
                self._apply_setting(k, _coerce(k, v))
            except (KeyError, ValueError):
                pass        # a setting this version no longer has, or a value it no longer accepts

    def _apply_setting(self, key: str, value: Any) -> None:
        setattr(self.s, key, value)
        if key == "rate_limit_per_min":         # the limiter keeps its own copy of the rate
            self.limiter.rate, self.limiter.cap = value / 60.0, max(value, 1)

    def service_settings(self, p: S.Principal) -> dict:
        p.require("admin")
        row = self.db.get_setting(_KEY) or {}
        saved = row.get("value") or {}
        items = [{"key": k, "group": g, "kind": kind, "choices": list(spec) if kind == "choice" else None,
                  "min": spec[0] if kind == "int" else None, "max": spec[1] if kind == "int" else None,
                  "value": getattr(self.s, k), "startup": self._startup_settings[k], "changed": k in saved, "env": env}
                 for k, (g, kind, spec, env) in EDITABLE.items()]
        return {"items": items, "updated_by": row.get("updated_by"), "updated": row.get("updated")}

    def set_service_settings(self, p: S.Principal, values: dict[str, Any]) -> dict:
        """Change settings; in force for the next request. Unknown keys and bad values are refused as a whole."""
        p.require("admin")
        if not isinstance(values, dict) or not values:
            raise ValueError("give the settings to change: {key: value}")
        unknown = [k for k in values if k not in EDITABLE]
        if unknown:
            raise ValueError(f"not changeable here: {unknown}. These can be set: {sorted(EDITABLE)}")
        clean = {k: _coerce(k, v) for k, v in values.items()}
        saved = dict((self.db.get_setting(_KEY) or {}).get("value") or {})
        before = {k: getattr(self.s, k) for k in clean}
        saved.update(clean)
        self.db.put_setting(_KEY, saved, p.label)
        for k, v in clean.items():
            self._apply_setting(k, v)
        self._audit(p, "settings_changed", {"before": before, "after": clean})
        return self.service_settings(p)

    def reset_service_settings(self, p: S.Principal, keys: list[str] | None = None) -> dict:
        """Back to what the configuration file says: the given keys, or all of them."""
        p.require("admin")
        saved = dict((self.db.get_setting(_KEY) or {}).get("value") or {})
        gone = [k for k in (keys or list(saved)) if k in saved]
        for k in gone:
            saved.pop(k)
            self._apply_setting(k, self._startup_settings[k])
        if saved:
            self.db.put_setting(_KEY, saved, p.label)
        else:
            self.db.delete_setting(_KEY)
        if gone:
            self._audit(p, "settings_changed", {"reset": gone})
        return self.service_settings(p)
