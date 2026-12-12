"""Tools for people and the admin console: approvals, publishing, secrets, schedules, users, audit, system.

Called through POST /v1/admin/call; the role each one needs is decided in registry.authorize."""
from __future__ import annotations

from typing import Annotated, Any, Literal, Optional

from pydantic import Field

from .context import engine, me, scheduler
from .types import Condition, PageId, SessionId


async def decide_approval(approval_id: str, approve: bool, note: str = "") -> dict:
    """Approve or reject a pending action. Decided by the person the asking agent works for, or by an admin;
    never with the key that asked."""
    return engine().decide_approval(me(), approval_id, approve, note)


async def publish_workflow(name: str, version: Optional[int] = None,
                           status: Literal["published", "draft", "disabled"] = "published") -> dict:
    """Publish (or roll back to) a workflow version, or disable it."""
    return engine().publish_workflow(me(), name, version, status)


async def workflow_versions(name: str) -> list:
    """Version history of a workflow."""
    return engine().db.workflow_versions(me().tenant, name)


async def delete_workflow(name: str) -> dict:
    """Delete a workflow head (versions stay in history)."""
    return engine().delete_workflow(me(), name)


async def put_secret(name: str, value: str) -> dict:
    """Store an encrypted secret; reference it as {{secret:NAME}} in step values or 'secret:NAME' in run params."""
    return engine().put_secret(me(), name, value)


async def list_secrets() -> list:
    """Secret names (values are never returned)."""
    me().require("admin")
    return engine().db.list_secrets(me().tenant)


async def delete_secret(name: str) -> dict:
    """Delete a secret."""
    me().require("admin")
    return {"deleted": engine().db.delete_secret(me().tenant, name)}


async def set_site(host: str, login_workflow: Optional[str] = None,
                   params: Annotated[Optional[dict[str, str]], Field(description="params for the login workflow, "
                                                                                 "e.g. {\"password\": \"{{secret:erp_pw}}\"}")] = None) -> dict:
    """Configure automatic re-login for a host: when a step lands on a login page, run login_workflow and continue."""
    return engine().set_site(me(), host, login_workflow, params)


async def list_sites() -> list:
    """Site configurations."""
    return engine().db.list_sites(me().tenant)


async def create_schedule(name: str, kind: Literal["workflow", "monitor"], target: str,
                          cron: Annotated[str, Field(description="5-field cron, e.g. '30 8 * * 1-5'")],
                          params: Optional[dict[str, Any]] = None) -> dict:
    """Schedule a published workflow, or a monitor that checks a page URL for changes."""
    return scheduler().create(me(), name, kind, target, cron, params)


async def list_schedules() -> list:
    """Schedules."""
    return scheduler().list(me())


async def set_schedule_enabled(schedule_id: str, enabled: bool) -> dict:
    """Enable/disable a schedule."""
    return scheduler().set_enabled(me(), schedule_id, enabled)


async def run_schedule_now(schedule_id: str) -> dict:
    """Fire a schedule immediately (testing / catch-up)."""
    return await scheduler().run_now(me(), schedule_id)


async def delete_schedule(schedule_id: str) -> dict:
    """Delete a schedule."""
    return scheduler().delete(me(), schedule_id)


async def list_audit(limit: int = 200, session_id: Optional[str] = None, run_id: Optional[str] = None) -> list:
    """Audit log (who did what, when)."""
    me().require("admin")
    return engine().db.list_audit(me().tenant, limit, session_id, run_id)


async def list_changes(limit: int = 50) -> list:
    """Detected page changes (from analyze_page and monitors)."""
    return engine().db.list_changes(me().tenant, limit)


async def page_versions(page_id: PageId) -> list:
    """Version history of a page model."""
    return engine().page_versions(me(), page_id)


async def rollback_page(page_id: PageId, version: int) -> dict:
    """Restore an earlier page-model version."""
    return engine().rollback_page(me(), page_id, version)


async def remote_control(session_id: SessionId, op: Literal["click", "type", "key", "scroll", "scroll_to", "goto", "back", "reload", "done"],
                         x: Optional[float] = None, y: Optional[float] = None, text: Optional[str] = None) -> dict:
    """A person takes over a live session (captcha, 2FA): click at x,y / type text / press key (text = key name) /
    scroll (y = distance, or text = "dx,dy" at pointer x,y) / goto (text = address) / back / reload / done.
    For the owner of the agent whose session it is, or an admin; never for an agent key."""
    return await engine().remote(me(), session_id, op, x, y, text)


async def check_page(url: str, login_state: Optional[str] = None) -> dict:
    """Compare a live page with its stored model (reports elements that disappeared)."""
    return await engine().check_page_health(me(), url, login_state)


async def list_users() -> list:
    """Users of your tenant."""
    me().require("admin")
    return engine().db.list_users(me().tenant)


async def create_user(name: str, role: Literal["admin", "operator", "viewer"]) -> dict:
    """Create a user in your tenant; returns the API key ONCE."""
    me().require("admin")
    u, key = engine().db.create_user(name, role, me().tenant)
    engine()._audit(me(), "create_user", u)
    return {**u, "api_key": key}


async def disable_user(user_id: str) -> dict:
    """Disable a user of your tenant (their key stops working)."""
    me().require("admin")
    engine()._audit(me(), "disable_user", {"user_id": user_id})
    return {"disabled": engine().db.disable_user(user_id, me().tenant)}


async def rotate_user_key(user_id: str) -> dict:
    """Replace a user's API key (the old key stops working); returns the new key ONCE."""
    me().require("admin")
    key = engine().db.rotate_key(user_id, me().tenant)
    engine()._audit(me(), "rotate_user_key", {"user_id": user_id})
    return {"user_id": user_id, "api_key": key}


async def overview() -> dict:
    """Home-page numbers: pending approvals, runs of the last days, sessions, upcoming schedules, health."""
    return engine().overview(me())


async def system_info() -> dict:
    """Effective settings, health and counters (admin)."""
    return engine().system_info(me())


async def get_network_policy() -> dict:
    """Which sites sessions may reach right now: {scope, restrict, hosts, subresource_policy, block_private, source, startup} (admin)."""
    return engine().network_policy(me())


async def set_network_policy(hosts: list[str], scope: Literal["all", "public", "listed"] | None = None,
                             restrict: bool | None = None,
                             subresource_policy: Literal["strict", "public"] = "strict") -> dict:
    """Change which sites sessions may reach; in force immediately, no restart (admin).
    scope 'all': every address, internal and local ones included (only this service's own address stays closed).
    scope 'public': any public website, plus the listed hosts (list internal addresses here).
    scope 'listed': only the listed hosts ('erp.corp.com', '*.corp.com', 'host:8443'); with subresource_policy
    'public', pages of listed sites may still load read-only assets from any public host.
    restrict (older callers): true = 'listed', false = not restricted, internal addresses unchanged."""
    return engine().set_network_policy(me(), restrict, hosts, subresource_policy, scope)


async def reset_network_policy() -> dict:
    """Drop the policy saved from the console and return to the startup configuration (admin)."""
    return engine().reset_network_policy(me())


async def search_runs(status: Optional[str] = None, q: Optional[str] = None, limit: int = 50, offset: int = 0,
                      user: Optional[str] = None, since: Optional[float] = None, until: Optional[float] = None,
                      kind: Optional[Literal["workflow", "schedule"]] = None, workflow: Optional[str] = None,
                      site: Optional[str] = None) -> dict:
    """Runs with filter, text search and paging: {total, items}."""
    e, p = engine(), me()
    names = None
    if workflow or site:        # runs point at a workflow; a site's runs are the runs of the workflows that start there
        from ..engine.pages import _host
        names = [w["name"] for w in e.db.list_workflows(p.tenant)
                 if (not workflow or w["name"] == workflow) and (not site or _host(w.get("start_url")) == site)]
    return e.db.search_runs(p.tenant, status, q, max(1, min(limit, 200)), max(0, offset), user=user, since=since,
                            until=until, kind=kind, workflows=names)


async def search_sessions(q: Optional[str] = None, limit: int = 50, offset: int = 0, status: Optional[str] = None,
                          user: Optional[str] = None, site: Optional[str] = None, since: Optional[float] = None,
                          until: Optional[float] = None) -> dict:
    """History of ad-hoc sessions (open and finished) with steps and screenshots per session: {total, items}.
    You see your own sessions; an admin sees everyone's. Open one with get_run(id)."""
    return engine().session_history(me(), q, limit, offset, status=status, user=user, site=site, since=since, until=until)


async def delete_runs(run_ids: list[str]) -> dict:
    """Delete finished workflow runs or session histories, with their screenshots: {deleted, kept: {id: why}}.
    Your own and your agents'; an admin any. Records still running, paused or open are kept."""
    return engine().delete_runs(me(), run_ids)


async def delete_pages(page_ids: list[str]) -> dict:
    """Forget page models (admin). Each page is learned and explored again the next time it is opened."""
    return engine().delete_pages(me(), page_ids)


async def site_index() -> list:
    """The sites your pages and workflows belong to: [{site, pages, workflows}]."""
    return engine().site_index(me())


async def save_workflow_from_history(run_id: str, name: str, description: str = "") -> dict:
    """Save the steps of a session from the history as a draft workflow (it is created only when this is called)."""
    return engine().save_workflow_from_history(me(), run_id, name, description)


async def search_approvals(status: Optional[str] = None, limit: int = 50, offset: int = 0, user: Optional[str] = None,
                           site: Optional[str] = None, since: Optional[float] = None, until: Optional[float] = None) -> dict:
    """Approvals with paging; status: pending | approved | rejected | used | expired | decided (= not pending)."""
    return engine().search_approvals(me(), status, max(1, min(limit, 200)), max(0, offset), user=user, site=site,
                                     since=since, until=until)


async def get_settings() -> dict:
    """Service settings that can be changed without a restart, each with its value now and at startup (admin)."""
    return engine().service_settings(me())


async def set_settings(values: dict[str, Any]) -> dict:
    """Change service settings, e.g. {"approval_wait_s": 60, "auto_explore": false}; in force at once (admin)."""
    return engine().set_service_settings(me(), values)


async def reset_settings(keys: Optional[list[str]] = None) -> dict:
    """Put settings back to what the configuration file says: the given keys, or all (admin)."""
    return engine().reset_service_settings(me(), keys)


async def list_agents(everyone: bool = False) -> list:
    """Agent keys that belong to the caller (everyone=true: of all users, admin only)."""
    return engine().list_agents(me(), everyone)


async def create_agent(name: str) -> dict:
    """Create a key for an agent that works for the caller. Returns the key once: {id, name, api_key}.
    The agent does the caller's work; approvals it needs come to the caller."""
    return engine().create_agent(me(), name)


async def disable_agent(agent_id: str) -> dict:
    """Turn off one of the caller's agent keys."""
    return engine().disable_agent(me(), agent_id)


async def rotate_agent_key(agent_id: str) -> dict:
    """Replace the key of one of the caller's agents. Returns the new key once."""
    return engine().rotate_agent_key(me(), agent_id)


async def set_approval_policy(mode: Literal["off", "risky", "writes"], sites: Optional[dict[str, str]] = None) -> dict:
    """Decide what the caller's agents may do without asking. mode 'off': nothing waits for approval;
    'risky': risky actions (submit an order, delete, pay, send) wait; 'writes': every write waits.
    sites: {host or *.domain: mode} for systems that differ. In force at once."""
    return engine().set_approval_policy(me(), mode, sites)


async def reset_approval_policy() -> dict:
    """Drop the caller's own approval policy; the service default applies again."""
    return engine().reset_approval_policy(me())


async def search_audit(q: Optional[str] = None, event: Optional[str] = None, user: Optional[str] = None,
                       since: Optional[float] = None, until: Optional[float] = None, run_id: Optional[str] = None,
                       session_id: Optional[str] = None, limit: int = 100, offset: int = 0) -> dict:
    """Audit log with filters and paging: {total, events, items}."""
    me().require("admin")
    return engine().db.search_audit(me().tenant, q, event, user, since, until, run_id, session_id,
                                    max(1, min(limit, 500)), max(0, offset))


async def get_page(page_id: PageId) -> dict:
    """Stored page model as data: elements with boxes, states, picture size."""
    return engine().get_page(me(), page_id)


async def update_workflow(name: str, steps: list[dict[str, Any]], description: Optional[str] = None,
                          success: Optional[Condition] = None, start_url: Optional[str] = None,
                          base_version: Optional[int] = None) -> dict:
    """Save an edited workflow as a new draft. Steps reference the base version's steps with {"_from": index}
    (element identity is inherited, never supplied) plus the editable fields; new steps carry no element snapshot."""
    return engine().update_workflow(me(), name, steps, description, success, start_url, base_version)


async def purge_old_data() -> dict:
    """Apply the retention policy now."""
    me().require("admin")
    return engine().purge()
