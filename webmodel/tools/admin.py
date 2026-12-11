"""Tools for people and the admin console: approvals, publishing, secrets, schedules, users, audit, system.

Called through POST /v1/admin/call; the role each one needs is decided in registry.authorize."""
from __future__ import annotations

from typing import Annotated, Any, Literal, Optional

from pydantic import Field

from .context import engine, me, scheduler
from .types import Condition, PageId, SessionId


async def decide_approval(approval_id: str, approve: bool, note: str = "") -> dict:
    """Approve or reject a pending action (admin; not the requester)."""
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


async def remote_control(session_id: SessionId, op: Literal["click", "type", "key", "scroll", "goto", "done"],
                         x: Optional[float] = None, y: Optional[float] = None, text: Optional[str] = None) -> dict:
    """Human take-over of a live session (captcha, 2FA): click at x,y / type text / press key / scroll / goto / done."""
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
    """Which sites sessions may reach right now: {restrict, hosts, subresource_policy, source, startup} (admin)."""
    return engine().network_policy(me())


async def set_network_policy(restrict: bool, hosts: list[str],
                             subresource_policy: Literal["strict", "public"] = "strict") -> dict:
    """Change which sites sessions may reach; in force immediately, no restart (admin).
    restrict=false: any public website, plus the listed hosts (list internal addresses here).
    restrict=true: only the listed hosts ('erp.corp.com', '*.corp.com', 'host:8443'); with subresource_policy
    'public', pages of listed sites may still load read-only assets from any public host."""
    return engine().set_network_policy(me(), restrict, hosts, subresource_policy)


async def reset_network_policy() -> dict:
    """Drop the policy saved from the console and return to the startup configuration (admin)."""
    return engine().reset_network_policy(me())


async def search_runs(status: Optional[str] = None, q: Optional[str] = None, limit: int = 50, offset: int = 0) -> dict:
    """Runs with filter, text search and paging: {total, items}."""
    return engine().db.search_runs(me().tenant, status, q, max(1, min(limit, 200)), max(0, offset))


async def search_sessions(q: Optional[str] = None, limit: int = 50, offset: int = 0) -> dict:
    """History of ad-hoc sessions (open and finished) with steps and screenshots per session: {total, items}.
    You see your own sessions; an admin sees everyone's. Open one with get_run(id)."""
    return engine().session_history(me(), q, limit, offset)


async def search_approvals(status: Optional[str] = None, limit: int = 50, offset: int = 0) -> dict:
    """Approvals with paging; status: pending | approved | rejected | used | expired | decided (= not pending)."""
    return engine().db.search_approvals(me().tenant, status, max(1, min(limit, 200)), max(0, offset))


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
