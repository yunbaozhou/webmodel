"""The tool registry. Every interface (MCP, REST, function-calling schemas, the admin console) is generated from
the functions in this package.

  agent.py     tools offered to agents               -> MCP, OpenAI/Anthropic schemas, REST /v1/<tool>, /v1/call
  admin.py     tools for people and the console      -> REST /v1/admin/call only (an agent must not approve its own
               actions, publish workflows or read the audit log)
  registry.py  the two lists, who may call what, schemas, dispatch
  types.py     shared argument types
  context.py   the engine the tools act on; identity comes from security.current(), set per request by the server
"""
from .agent import screenshot
from .context import engine, me, scheduler
from .registry import (
                       ADMIN_BY_NAME,
                       ADMIN_TOOLS,
                       AGENT_TOOLS,
                       BY_NAME,
                       OPERATOR_OK,
                       TOOLS,
                       VIEWER_OK,
                       anthropic_tools,
                       args_model,
                       authorize,
                       call,
                       description,
                       json_schema,
                       openai_tools,
)

__all__ = ["screenshot", "engine", "me", "scheduler", "ADMIN_BY_NAME", "ADMIN_TOOLS", "AGENT_TOOLS", "BY_NAME", "OPERATOR_OK",
           "TOOLS", "VIEWER_OK", "anthropic_tools", "args_model", "authorize", "call", "description", "json_schema",
           "openai_tools"]
