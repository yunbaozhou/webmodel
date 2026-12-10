"""Knowledge-base helpers: load/save, state lookup, compact text for LLMs."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(kb: dict[str, Any], path: str | Path) -> None:
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(kb, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def state_of(kb: dict[str, Any], eid: str) -> dict[str, Any] | None:
    for s in kb["states"]:
        if eid in s["elements"]:
            return s
    return None


def trigger_path(kb: dict[str, Any], eid: str) -> list[str]:
    """Element ids that must be clicked (in order) before eid becomes visible."""
    path = []
    s = state_of(kb, eid)
    while s and s.get("trigger"):
        t = s["trigger"]["element"]
        path.insert(0, t)
        s = state_of(kb, t)
    return path


def describe_element(eid: str, el: dict[str, Any]) -> str:
    parts = [eid, el["role"], json.dumps(el.get("name", ""), ensure_ascii=False)]
    if el.get("type") and el["type"] not in ("text", "button", "submit", el["role"]):
        parts.append(f"type={el['type']}")
    if el.get("options"):
        opts = "|".join(o["label"] for o in el["options"] if o["label"])
        parts.append(f"options=[{opts}]")
    flags = [f for f in ("required", "disabled") if el.get(f)]
    if el.get("checked"):
        flags.append("checked")
    if el.get("value") and el["role"] not in ("checkbox", "radio"):
        parts.append(f"value={json.dumps(el['value'], ensure_ascii=False)}")
    if flags:
        parts.append("(" + ",".join(flags) + ")")
    if el.get("context") and el["role"] != "output":
        parts.append(f"in={json.dumps(el['context'][:60], ensure_ascii=False)}")
    if el["role"] == "output" and el.get("text"):
        parts.append(f"text={json.dumps(el['text'][:80], ensure_ascii=False)}")
    if not el.get("locators"):
        parts.append("[no stable locator]")
    return " ".join(parts)


def to_text(kb: dict[str, Any]) -> str:
    """Compact, token-cheap description of the page for an LLM."""
    els = kb["elements"]
    lines = [f"PAGE: {kb.get('title', '')}  {kb.get('final_url', kb['url'])}"]
    for s in kb["states"]:
        if not s["elements"]:
            continue
        if s["id"] == "SD":
            lines.append("\n[SD] discovered at runtime (dynamic content, may not always be present)")
        elif s.get("trigger"):
            t = s["trigger"]["element"]
            lines.append(f"\n[{s['id']}] appears only after: click {t} ({els[t].get('name', '')})")
        else:
            lines.append(f"\n[{s['id']}] {s['desc']}")
        for eid in s["elements"]:
            lines.append("  " + describe_element(eid, els[eid]))
    if kb.get("navigations"):
        lines.append("\nNAVIGATIONS (leave this page):")
        for n in kb["navigations"]:
            lines.append(f"  click {n['element']} -> {n['to_url']}")
    return "\n".join(lines)
