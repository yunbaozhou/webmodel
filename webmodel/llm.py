"""Minimal LLM client. Optional: everything except natural-language planning and
LLM-based healing works without it.

Configure with environment variables:
  WM_LLM=anthropic   ANTHROPIC_API_KEY=...   [WM_MODEL=claude-sonnet-5-5]
  WM_LLM=openai      OPENAI_API_KEY=...      [OPENAI_BASE_URL=https://api.openai.com/v1] [WM_MODEL=gpt-4.1]
The "openai" provider works with any OpenAI-compatible endpoint
(DeepSeek, Qwen/DashScope, Moonshot, vLLM, Ollama ...).
"""
from __future__ import annotations

import json
import os
import re

import httpx


def provider() -> str | None:
    p = os.environ.get("WM_LLM")
    if p:
        return p
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    return None


def available() -> bool:
    return provider() is not None


def complete(system: str, user: str, max_tokens: int = 2000) -> str:
    p = provider()
    if p == "anthropic":
        r = httpx.post(
            os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com") + "/v1/messages",
            headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
            json={"model": os.environ.get("WM_MODEL", "claude-sonnet-5-5"), "max_tokens": max_tokens,
                  "system": system, "messages": [{"role": "user", "content": user}]},
            timeout=120,
        )
        r.raise_for_status()
        return "".join(b.get("text", "") for b in r.json()["content"])
    if p == "openai":
        base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        r = httpx.post(
            base + "/chat/completions",
            headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
            json={"model": os.environ.get("WM_MODEL", "gpt-4.1"), "max_tokens": max_tokens, "temperature": 0,
                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
            timeout=120,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
    raise RuntimeError("No LLM configured (set ANTHROPIC_API_KEY or OPENAI_API_KEY, see webmodel/llm.py)")


def complete_json(system: str, user: str, max_tokens: int = 2000):
    txt = complete(system, user, max_tokens)
    m = re.search(r"```(?:json)?\s*(.*?)```", txt, re.S)
    if m:
        txt = m.group(1)
    start = min([i for i in (txt.find("{"), txt.find("[")) if i >= 0], default=0)
    return json.loads(txt[start:])
