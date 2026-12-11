"""Same agent with Claude tool use (Anthropic Messages API) + a running webmodel server.

    WM_URL=http://127.0.0.1:8800 ANTHROPIC_API_KEY=... python examples/claude_agent.py "任务描述"

(Claude Desktop / Claude Code users don't need this: connect the MCP server instead, see docs/agent-integration.md.)
"""
import json
import os
import sys

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from function_calling_agent import SYSTEM  # noqa: E402

from webmodel.client import WebModel  # noqa: E402


def run(task: str, max_turns: int = 20) -> str:
    wm = WebModel(os.environ.get("WM_URL", "http://127.0.0.1:8800"), os.environ.get("WM_API_TOKEN"))
    tools = wm.anthropic_tools()
    messages = [{"role": "user", "content": task}]
    for _ in range(max_turns):
        r = httpx.post("https://api.anthropic.com/v1/messages", timeout=120,
                       headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
                       json={"model": os.environ.get("MODEL", "claude-sonnet-5-5"), "max_tokens": 4000,
                             "system": SYSTEM, "tools": tools, "messages": messages})
        r.raise_for_status()
        resp = r.json()
        messages.append({"role": "assistant", "content": resp["content"]})
        uses = [b for b in resp["content"] if b["type"] == "tool_use"]
        if not uses:
            return "".join(b.get("text", "") for b in resp["content"])
        results = []
        for u in uses:
            try:
                out = wm.call(u["name"], u["input"])
                if u["name"] == "screenshot":
                    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                            "data": out["base64"]}}]
                else:
                    content = json.dumps(out, ensure_ascii=False)[:20000]
                results.append({"type": "tool_result", "tool_use_id": u["id"], "content": content})
            except Exception as e:  # noqa: BLE001
                results.append({"type": "tool_result", "tool_use_id": u["id"], "content": str(e), "is_error": True})
            print(f"→ {u['name']}({json.dumps(u['input'], ensure_ascii=False)[:150]})", file=sys.stderr)
        messages.append({"role": "user", "content": results})
    return "stopped: too many turns"


if __name__ == "__main__":
    print(run(" ".join(sys.argv[1:])))
