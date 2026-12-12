"""What the admin console needs: overview numbers, system information, network policy, secrets and sites."""
from __future__ import annotations

import datetime as _dt
import time

from .. import llm
from .. import security as S
from ..obs import warn
from ..version import VERSION


class AdminMixin:
    """What the admin console needs: overview numbers, system information, network policy, secrets and sites."""

    def overview(self, p: S.Principal) -> dict:
        """Numbers for the console's home page."""
        now = time.time()
        tz = None
        try:
            from ..scheduler import schedule_tz
            tz = schedule_tz()
        except Exception:
            pass
        rows = self.db.run_stats(p.tenant, now - 14 * 86400)
        days: dict[str, dict] = {}
        today = _dt.datetime.fromtimestamp(now, tz).date()
        for i in range(13, -1, -1):
            d = (today - _dt.timedelta(days=i)).isoformat()
            days[d] = {"day": d, "succeeded": 0, "failed": 0, "other": 0}
        last24 = {"succeeded": 0, "failed": 0, "other": 0}
        week = {"succeeded": 0, "failed": 0}
        durations = []
        for r in rows:
            kind = r["status"] if r["status"] in ("succeeded", "failed") else "other"
            d = _dt.datetime.fromtimestamp(r["created"], tz).date().isoformat()
            if d in days:
                days[d][kind] += 1
            if r["created"] >= now - 86400:
                last24[kind] += 1
            if r["created"] >= now - 7 * 86400 and kind in week:
                week[kind] += 1
            if r["status"] == "succeeded" and r["started"] and r["finished"]:
                durations.append(r["finished"] - r["started"])
        done = week["succeeded"] + week["failed"]
        mine = [x for x in self.sessions.values() if x.owner.tenant == p.tenant]
        schedules = sorted((x for x in self.db.list_schedules(p.tenant) if x["enabled"]), key=lambda x: x["next_run"] or 0)
        wfs = self.db.list_workflows(p.tenant)
        return {
            "pending_approvals": self.db.count("approvals", p.tenant, "status='pending'"),
            "sessions_open": len(mine), "sessions_need_human": sum(1 for x in mine if x.status == "needs_human"),
            "runs_running": sum(1 for rid in self._run_tasks if (self.db.get_run(p.tenant, rid) or {}).get("id")),
            "runs_paused": sum(1 for st in self.run_states.values() if st["principal"].tenant == p.tenant),
            "runs_24h": last24, "success_rate_7d": round(week["succeeded"] / done, 3) if done else None,
            "runs_7d": done, "median_seconds": round(sorted(durations)[len(durations) // 2], 1) if durations else None,
            "series": list(days.values()),
            "recent_failures": self.db.search_runs(p.tenant, "failed", None, 5, 0)["items"],
            "upcoming": [{"id": x["id"], "name": x["name"], "kind": x["kind"], "target": x["target"],
                          "next_run": x["next_run"], "last_status": x["last_status"]} for x in schedules[:5]],
            "changes": self.db.list_changes(p.tenant, 5),
            "workflows": {"published": sum(1 for w in wfs if w["status"] == "published"),
                          "draft": sum(1 for w in wfs if w["status"] == "draft"),
                          "pending_drafts": sum(1 for w in wfs if w.get("has_unpublished_draft"))},
            "pages": self.db.count("pages", p.tenant),
            "health": {"browser": bool(self._browser and self._browser.is_connected()), "egress_proxy": bool(self.proxy),
                       "uptime_s": int(now - self.metrics.started), "version": VERSION},
        }

    def _policy_now(self) -> dict:
        s = self.s
        return {"scope": S.policy_scope(s), "restrict": bool(s.restrict_hosts), "hosts": list(s.allowed_hosts),
                "subresource_policy": s.subresource_policy, "block_private": bool(s.block_private)}

    def _load_network_policy(self) -> None:
        row = self.db.get_setting("network_policy")
        if not row:
            return
        try:
            v = row["value"]
            S.apply_network_policy(v["restrict"], S.normalize_hosts(v["hosts"]), v["subresource_policy"], v.get("block_private"))
        except Exception as e:          # a damaged row must not stop the service: fall back to the startup policy
            warn(f"stored network policy ignored: {e}")

    def network_policy(self, p: S.Principal) -> dict:
        """The policy in force, where it comes from, and what a reset would restore."""
        p.require("admin")
        row = self.db.get_setting("network_policy")
        return {**self._policy_now(), "source": "console" if row else "startup",
                "updated": row["updated"] if row else None, "updated_by": row["updated_by"] if row else None,
                "startup": self._startup_policy}

    def set_network_policy(self, p: S.Principal, restrict: bool | None, hosts: list[str],
                           subresource_policy: str = "strict", scope: str | None = None) -> dict:
        """Replace the network policy. In force for the next request and connection; nothing is restarted.
        scope: 'all' = any address (internal ones too), 'public' = public sites plus the listed hosts,
        'listed' = only the listed hosts. Without scope, restrict decides and internal addresses stay as they are."""
        p.require("admin")
        if subresource_policy not in ("strict", "public"):
            raise ValueError("subresource_policy must be 'strict' or 'public'")
        if scope is not None and scope not in ("all", "public", "listed"):
            raise ValueError("scope must be 'all', 'public' or 'listed'")
        if scope is None and restrict is None:
            raise ValueError("give scope ('all', 'public' or 'listed')")
        block_private = self.s.block_private or bool(restrict)
        if scope is not None:
            restrict, block_private = scope == "listed", scope != "all"
        hosts = S.normalize_hosts(hosts)
        if restrict and not hosts:
            raise ValueError("list at least one site before turning the restriction on (otherwise nothing could be opened)")
        before = self._policy_now()
        new = {"restrict": bool(restrict), "hosts": hosts, "subresource_policy": subresource_policy, "block_private": block_private}
        self.db.put_setting("network_policy", new, p.label)
        S.apply_network_policy(new["restrict"], hosts, subresource_policy, block_private)
        self._audit(p, "network_policy_changed", {"before": before, "after": new})
        self.notifier.emit("system", p.tenant, what="network_policy")
        return self.network_policy(p)

    def reset_network_policy(self, p: S.Principal) -> dict:
        """Forget the policy saved from the console; the startup configuration (environment) is in force again."""
        p.require("admin")
        before = self._policy_now()
        self.db.delete_setting("network_policy")
        sp = self._startup_policy
        self.s.block_private = sp["block_private"]
        S.apply_network_policy(sp["restrict"], sp["hosts"], sp["subresource_policy"], sp["block_private"])
        self._audit(p, "network_policy_changed", {"before": before, "after": sp, "reset": True})
        self.notifier.emit("system", p.tenant, what="network_policy")
        return self.network_policy(p)

    def system_info(self, p: S.Principal) -> dict:
        p.require("admin")
        s = self.s
        counters: dict[str, float] = {}
        for (name, _labels), v in self.metrics.counters.items():
            counters[name] = counters.get(name, 0) + v
        return {
            "version": VERSION, "uptime_s": int(time.time() - self.metrics.started),
            "browser": bool(self._browser and self._browser.is_connected()), "egress_proxy": bool(self.proxy),
            "blocked_connections": self.proxy.blocked if self.proxy else 0,
            "settings": {"allowed_hosts": s.allowed_hosts, "restrict_hosts": s.restrict_hosts,
                         "subresource_policy": s.subresource_policy,
                         "block_private": s.block_private, "approval_mode": s.approval_mode, "approval_bind": s.approval_bind,
                         "approval_ttl_s": s.approval_ttl_s, "heal_mode": s.heal_mode, "dialog_policy": s.dialog_policy,
                         "max_sessions": s.max_sessions, "max_sessions_per_user": s.max_sessions_per_user,
                         "workers": s.workers, "idle_timeout_s": s.idle_timeout, "rate_limit_per_min": s.rate_limit_per_min,
                         "retention_days": s.retention_days, "audit_retention_days": s.audit_retention_days,
                         "trace": s.trace_mode, "step_shots": s.step_shots, "net_capture": s.net_capture,
                         "webhook": bool(s.webhook_url), "upstream_proxy": bool(s.upstream_proxy),
                         "server_llm": llm.available(), "headless": s.headless},
            "counters": counters,
            "totals": {t: self.db.count(t, p.tenant) for t in ("runs", "approvals", "workflows", "pages", "users",
                                                              "schedules", "audit", "secrets")},
        }

    def put_secret(self, p: S.Principal, name: str, value: str) -> dict:
        p.require("admin")
        self.vault.put(p.tenant, name, value, p.label)
        self._audit(p, "put_secret", {"name": name})
        return {"name": name, "use": "{{secret:%s}}" % name}

    def set_site(self, p: S.Principal, host: str, login_workflow: str | None, params: dict | None = None) -> dict:
        p.require("admin")
        if login_workflow:
            self.get_workflow(p, login_workflow)
        cfg = {"login_workflow": login_workflow, "params": params or {}}
        self.db.put_site(p.tenant, host, cfg)
        self._audit(p, "set_site", {"host": host, **cfg})
        return {"host": host, **cfg}
