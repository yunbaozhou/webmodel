"""The lists of tools, who may call which, their JSON schemas, and the one function that dispatches a call."""
from __future__ import annotations

import inspect
from typing import Any

from pydantic import BaseModel, create_model

from .admin import (
    check_page,
    create_agent,
    create_schedule,
    create_user,
    decide_approval,
    delete_pages,
    delete_runs,
    delete_schedule,
    delete_secret,
    delete_workflow,
    disable_agent,
    disable_user,
    get_network_policy,
    get_page,
    get_settings,
    list_agents,
    list_audit,
    list_changes,
    list_schedules,
    list_secrets,
    list_sites,
    list_users,
    overview,
    page_versions,
    publish_workflow,
    purge_old_data,
    put_secret,
    remote_control,
    reset_approval_policy,
    reset_network_policy,
    reset_settings,
    rollback_page,
    rotate_agent_key,
    rotate_user_key,
    run_schedule_now,
    save_workflow_from_history,
    search_approvals,
    search_audit,
    search_runs,
    search_sessions,
    set_approval_policy,
    set_network_policy,
    set_schedule_enabled,
    set_settings,
    set_site,
    site_index,
    system_info,
    update_workflow,
    workflow_versions,
)
from .agent import (
    act,
    analyze_page,
    cancel_run,
    close_session,
    continue_run,
    extract_data,
    find_elements,
    get_approval_policy,
    get_element,
    get_page_model,
    get_run,
    get_workflow,
    get_workflow_script,
    instruct,
    list_approvals,
    list_files,
    list_login_states,
    list_pages,
    list_runs,
    list_sessions,
    list_workflows,
    network_data,
    observe,
    open_session,
    read_text,
    resume_run,
    run_workflow,
    save_login_state,
    save_workflow,
    screenshot,
    wait_approval,
)
from .context import engine, me

AGENT_TOOLS = [open_session, observe, act, instruct, read_text, extract_data, network_data, screenshot, close_session,
               list_sessions,
               save_login_state, list_login_states, analyze_page, list_pages, get_page_model, find_elements, get_element,
               save_workflow, list_workflows, get_workflow, run_workflow, get_run, list_runs, resume_run, continue_run, cancel_run,
               get_workflow_script, list_approvals, wait_approval, get_approval_policy, list_files]

ADMIN_TOOLS = [decide_approval, publish_workflow, workflow_versions, delete_workflow, put_secret, list_secrets,
               delete_secret, set_site, list_sites, create_schedule, list_schedules, set_schedule_enabled,
               run_schedule_now, delete_schedule, list_audit, list_changes, page_versions, rollback_page, remote_control, check_page,
               list_users, create_user, disable_user, rotate_user_key, purge_old_data,
               overview, system_info, search_runs, search_approvals, search_audit, get_page, update_workflow,
               get_network_policy, set_network_policy, reset_network_policy, search_sessions,
               get_settings, set_settings, reset_settings,
               delete_runs, delete_pages, site_index, save_workflow_from_history,
               list_agents, create_agent, disable_agent, rotate_agent_key, set_approval_policy, reset_approval_policy]

TOOLS = AGENT_TOOLS

BY_NAME = {f.__name__: f for f in AGENT_TOOLS}

ADMIN_BY_NAME = {f.__name__: f for f in ADMIN_TOOLS}

VIEWER_OK = {"list_sessions", "list_login_states", "list_pages", "get_page_model", "find_elements", "get_element",
             "list_workflows", "get_workflow", "get_run", "list_runs", "list_approvals", "list_files",
             "get_workflow_script", "list_changes", "page_versions", "workflow_versions", "list_schedules",
             "overview", "search_runs", "search_approvals", "get_page", "search_sessions", "get_approval_policy", "site_index"}


# console tools that operators may use too (everything else under /v1/admin needs the admin role)
# The engine checks the rest: who owns the agent, whose approval it is, that the caller is a person and not an agent.
OPERATOR_OK = {"update_workflow", "decide_approval", "remote_control", "list_agents", "create_agent", "disable_agent",
               "rotate_agent_key", "set_approval_policy", "reset_approval_policy", "delete_runs", "save_workflow_from_history"}


def args_model(fn) -> type[BaseModel]:
    fields = {}
    for name, p in inspect.signature(fn).parameters.items():
        ann = fn.__annotations__.get(name, Any)
        if isinstance(ann, str):
            ann = eval(ann, fn.__globals__)  # noqa: S307 - our own annotations
        fields[name] = (ann, ... if p.default is inspect.Parameter.empty else p.default)
    return create_model(f"{fn.__name__}_args", **fields)


def description(fn) -> str:
    return inspect.cleandoc(fn.__doc__ or "").replace("\n", " ")


def _inline(node, defs):
    if isinstance(node, dict):
        if "$ref" in node:
            return _inline(defs[node["$ref"].split("/")[-1]], defs)
        return {k: _inline(v, defs) for k, v in node.items() if k != "title"}
    if isinstance(node, list):
        return [_inline(x, defs) for x in node]
    return node


def json_schema(fn) -> dict:
    sch = args_model(fn).model_json_schema()
    defs = sch.pop("$defs", {})
    return _inline(sch, defs)


def openai_tools() -> list[dict]:
    return [{"type": "function", "function": {"name": f.__name__, "description": description(f),
                                              "parameters": json_schema(f)}} for f in AGENT_TOOLS]


def anthropic_tools() -> list[dict]:
    return [{"name": f.__name__, "description": description(f), "input_schema": json_schema(f)} for f in AGENT_TOOLS]


def authorize(name: str):
    """Role gate per tool (fine-grained checks also happen in the engine).
    Admin tools need the admin role unless they are read-only listings: a new admin tool is closed by default."""
    p = me()
    if name in ADMIN_BY_NAME and name not in VIEWER_OK and name not in OPERATOR_OK:
        p.require("admin")
    elif name not in VIEWER_OK:
        p.require("operator")
    engine().check_rate(p)


async def call(name: str, arguments: dict | None, admin: bool = False) -> Any:
    table = ADMIN_BY_NAME if admin else BY_NAME
    fn = table.get(name)
    if not fn:
        raise ValueError(f"unknown tool {name}; available: {list(table)}")
    authorize(name)
    model = args_model(fn).model_validate(arguments or {})
    kwargs = {k: getattr(model, k) for k in model.model_fields}
    engine().metrics.inc("tool_calls", tool=name)
    return await fn(**kwargs)
