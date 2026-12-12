"""People and their agents: agent keys, who sees whose work, each person's approval policy."""
from __future__ import annotations

from urllib.parse import urlsplit

from .. import security as S
from .session import Session

MODES = ("off", "risky", "writes")


class AccountsMixin:
    """People and their agents: agent keys, who sees whose work, each person's approval policy."""

    # ---- who sees what -------------------------------------------------------------------------------------------
    def _labels(self, p: S.Principal) -> list[str] | None:
        """Requester labels whose work p may see: None = the whole tenant (admin); a person sees their own work
        and their agents'; an agent sees its own."""
        if p.role == "admin":
            return None
        labels = [p.label]
        if not p.is_agent:
            labels += [f'{a["name"]}({a["id"]})' for a in self.db.list_agents(p.tenant, p.user_id)]
        return labels

    def _sees_label(self, p: S.Principal, label: str | None) -> bool:
        labels = self._labels(p)
        return labels is None or label in labels

    def _sees_session(self, p: S.Principal, s: Session) -> bool:
        o = s.owner
        return o.tenant == p.tenant and (p.role == "admin" or o.user_id == p.user_id or (o.owner and o.owner == p.user_id))

    def _see(self, p: S.Principal) -> dict | None:
        """Filter for approval lists: None = all of the tenant."""
        labels = self._labels(p)
        return None if labels is None else {"owner": None if p.is_agent else p.user_id, "labels": labels}

    # ---- agent keys ----------------------------------------------------------------------------------------------
    def list_agents(self, p: S.Principal, everyone: bool = False) -> list[dict]:
        p.require("operator")
        p.require_person("agent key management")
        return self.db.list_agents(p.tenant, None if (everyone and p.role == "admin") else p.user_id)

    def create_agent(self, p: S.Principal, name: str) -> dict:
        """A key for an agent that works for the caller. The key is returned once."""
        p.require("operator")
        p.require_person("agent key management")
        name = (name or "").strip()
        if not 0 < len(name) <= 60:
            raise ValueError("give the agent a name (up to 60 characters)")
        u, key = self.db.create_user(name, "agent", p.tenant, owner=p.user_id)
        self._audit(p, "create_agent", u)
        return {**u, "api_key": key}

    def _my_agent(self, p: S.Principal, agent_id: str) -> dict:
        p.require("operator")
        p.require_person("agent key management")
        a = self.db.get_user(p.tenant, agent_id)
        if not a or a["role"] != "agent" or (a["owner"] != p.user_id and p.role != "admin"):
            raise ValueError("no such agent")
        return a

    def disable_agent(self, p: S.Principal, agent_id: str) -> dict:
        a = self._my_agent(p, agent_id)
        self._audit(p, "disable_agent", {"agent_id": a["id"], "name": a["name"]})
        return {"disabled": self.db.disable_user(a["id"], p.tenant)}

    def rotate_agent_key(self, p: S.Principal, agent_id: str) -> dict:
        a = self._my_agent(p, agent_id)
        self._audit(p, "rotate_agent_key", {"agent_id": a["id"], "name": a["name"]})
        return {"id": a["id"], "name": a["name"], "api_key": self.db.rotate_key(a["id"], p.tenant)}

    # ---- approval policy: each person decides what their own agents may do without asking -------------------------
    def _policy_row(self, tenant: str, account: str) -> dict | None:
        key = (tenant, account)
        if key not in self._policy_cache:
            row = self.db.get_setting(f"approval_policy/{tenant}/{account}")
            self._policy_cache[key] = row["value"] if row else None
        return self._policy_cache[key]

    def approval_mode_for(self, owner: S.Principal, url: str | None) -> str:
        """'off' | 'risky' | 'writes' for an action by `owner` (or by its agent) on `url`."""
        pol = self._policy_row(owner.tenant, owner.account)
        if not pol:
            return self.s.approval_mode
        host = (urlsplit(url or "").hostname or "").lower()
        port = urlsplit(url or "").port
        for entry, mode in (pol.get("sites") or {}).items():
            if host and S.host_listed(host, [entry], port or 443):
                return mode
        return pol.get("mode") or self.s.approval_mode

    def approval_policy(self, p: S.Principal) -> dict:
        """The caller's policy (an agent reads its owner's): {mode, sites, default, custom}."""
        pol = self._policy_row(p.tenant, p.account)
        return {"mode": (pol or {}).get("mode") or self.s.approval_mode, "sites": (pol or {}).get("sites") or {},
                "default": self.s.approval_mode, "custom": bool(pol)}

    def set_approval_policy(self, p: S.Principal, mode: str, sites: dict[str, str] | None = None) -> dict:
        """mode: 'off' = nothing waits for approval, 'risky' = risky actions wait, 'writes' = every write waits.
        sites: {host or *.domain: mode} overrides for particular systems. Applies to the caller and their agents."""
        p.require("operator")
        p.require_person("the approval policy")
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        clean: dict[str, str] = {}
        for host, m in (sites or {}).items():
            if m not in MODES:
                raise ValueError(f"mode for {host!r} must be one of {MODES}")
            clean[S.normalize_hosts([host])[0]] = m
        before = self.approval_policy(p)
        self.db.put_setting(f"approval_policy/{p.tenant}/{p.user_id}", {"mode": mode, "sites": clean}, p.label)
        self._policy_cache.pop((p.tenant, p.user_id), None)
        self._audit(p, "approval_policy_changed", {"before": {k: before[k] for k in ("mode", "sites")},
                                                   "after": {"mode": mode, "sites": clean}})
        return self.approval_policy(p)

    def reset_approval_policy(self, p: S.Principal) -> dict:
        p.require("operator")
        p.require_person("the approval policy")
        self.db.delete_setting(f"approval_policy/{p.tenant}/{p.user_id}")
        self._policy_cache.pop((p.tenant, p.user_id), None)
        self._audit(p, "approval_policy_changed", {"reset": True})
        return self.approval_policy(p)
