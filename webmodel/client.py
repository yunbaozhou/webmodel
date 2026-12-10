"""Tiny Python SDK for a running webmodel server (only needs httpx).

    from webmodel.client import WebModel
    wm = WebModel("http://127.0.0.1:8800", token="...")
    s = wm.open_session(url="https://example.com/login")
    r = wm.act(session_id=s["session_id"], steps=[{"action": "fill", "target": "账号", "value": "alice"}])

    # plug into any function-calling LLM:
    tools = wm.openai_tools()             # pass to the model
    result = wm.call(name, arguments)     # run the model's tool call
"""
from __future__ import annotations

from typing import Any

import httpx


class WebModelError(RuntimeError):
    pass


class WebModel:
    def __init__(self, base_url: str = "http://127.0.0.1:8800", token: str | None = None, timeout: float = 300):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._http = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout)
        self._names: set[str] | None = None

    def _req(self, method: str, path: str, **kw) -> Any:
        r = self._http.request(method, path, **kw)
        if r.status_code >= 400:
            try:
                msg = r.json().get("error") or r.json().get("detail")
            except Exception:
                msg = r.text
            raise WebModelError(f"{r.status_code}: {msg}")
        return r.json()

    def call(self, _tool: str, arguments: dict | None = None, /) -> Any:
        return self._req("POST", "/v1/call", json={"name": _tool, "arguments": arguments or {}})["result"]

    def admin(self, _tool: str, /, **arguments) -> Any:
        """Admin tools (/v1/admin/*): approvals, publishing, secrets, schedules, audit, users."""
        return self._req("POST", "/v1/admin/call", json={"name": _tool, "arguments": arguments})["result"]

    def upload_file(self, path: str, name: str | None = None) -> dict:
        import os
        with open(path, "rb") as f:
            return self._req("POST", "/v1/files", params={"name": name or os.path.basename(path)}, content=f.read())["result"]

    def openai_tools(self) -> list[dict]:
        return self._req("GET", "/v1/tools/openai")

    def anthropic_tools(self) -> list[dict]:
        return self._req("GET", "/v1/tools/anthropic")

    def tools(self) -> list[dict]:
        return self._req("GET", "/v1/tools")

    def screenshot_png(self, session_id: str) -> bytes:
        r = self._http.get(f"/v1/sessions/{session_id}/screenshot.png")
        r.raise_for_status()
        return r.content

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        if self._names is None:
            self._names = {t["name"] for t in self.tools()}
        if name not in self._names:
            raise AttributeError(f"no tool {name}; tools: {sorted(self._names)}")
        return lambda **kwargs: self._req("POST", f"/v1/{name}", json=kwargs)["result"]

    def close(self):
        self._http.close()
