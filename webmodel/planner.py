"""Natural-language instruction -> action plan over KB element ids.

Plan format:
{"instruction": "...", "steps": [
    {"action": "fill", "element": "e1", "value": "alice"},
    {"action": "select", "element": "e5", "value": "上海"},
    {"action": "click", "element": "e4"},
    {"action": "extract_text", "element": "e23", "as": "result"}
]}
Actions: click, dblclick, hover, fill, select, check, uncheck, press (value=key),
         goto (value=url), wait (value=ms), extract_text, assert_text (value=text)
"""
from __future__ import annotations

import json
import re
from typing import Any

from . import kb as K
from . import llm

ACTIONS = {"click", "dblclick", "hover", "fill", "select", "check", "uncheck", "press",
           "goto", "wait", "extract_text", "assert_text"}

SYSTEM = """You turn a user's instruction into a browser action plan for ONE web page.
You are given the page model: interactive elements with ids (e1, e2, ...), grouped by UI state.
Elements in a state other than S0 are only visible after clicking that state's trigger; the
system inserts those trigger clicks automatically, so you may reference such elements directly.

Return ONLY JSON: {"steps": [{"action": ..., "element": "eN", "value": ...}, ...], "notes": "..."}
Allowed actions: click, dblclick, hover, fill, select, check, uncheck, press (value = key name, e.g. "Enter"),
goto (value = url, no element), wait (value = milliseconds), extract_text (element = an output region or any element,
optional "as": name), assert_text (value = text expected somewhere on the page).
Rules:
- Use only element ids that exist in the page model. Never invent ids or CSS selectors.
- For <select> comboboxes use action "select" with the option label as value.
- For custom dropdowns (generic-clickable options), click the option element.
- If the instruction asks for a result, finish with extract_text on the most relevant output region.
- If something the user asked for is not on the page, say so in "notes" and leave it out."""


def plan(kb: dict[str, Any], instruction: str, use_llm: bool | None = None) -> dict[str, Any]:
    if use_llm is None:
        use_llm = llm.available()
    if use_llm:
        out = llm.complete_json(SYSTEM, f"PAGE MODEL:\n{K.to_text(kb)}\n\nINSTRUCTION: {instruction}")
        steps = out.get("steps", out if isinstance(out, list) else [])
        notes = out.get("notes", "") if isinstance(out, dict) else ""
        planner = "llm"
    else:
        steps, notes = rule_plan(kb, instruction)
        planner = "rules"
    steps = validate(kb, steps)
    return {"instruction": instruction, "planner": planner, "notes": notes,
            "steps": insert_state_triggers(kb, steps)}


def validate(kb: dict[str, Any], steps: list[dict]) -> list[dict]:
    good = []
    for s in steps:
        a = s.get("action")
        if a not in ACTIONS:
            raise ValueError(f"unknown action in plan: {s}")
        if a not in ("goto", "wait", "assert_text", "press") and s.get("element") not in kb["elements"]:
            raise ValueError(f"plan references unknown element: {s}")
        good.append({k: v for k, v in s.items() if v is not None})
    return good


def insert_state_triggers(kb: dict[str, Any], steps: list[dict]) -> list[dict]:
    """Prepend trigger clicks for elements that live in a non-initial UI state."""
    out: list[dict] = []
    current_state = "S0"
    for s in steps:
        eid = s.get("element")
        if eid:
            st = K.state_of(kb, eid)
            sid = st["id"] if st else "S0"
            if sid != "S0" and sid != current_state:
                for t in K.trigger_path(kb, eid):
                    if not (out and out[-1].get("element") == t and out[-1]["action"] == "click"):
                        out.append({"action": "click", "element": t, "auto": "open state " + sid})
            if sid != "S0":
                current_state = sid
            # a click on a custom-dropdown option usually closes that state again
            if sid != "S0" and s["action"] == "click" and \
                    kb["elements"][eid]["role"] in ("generic-clickable", "option", "menuitem"):
                current_state = "S0"
        out.append(s)
    return out


# --------------------------------------------------------------------------- rules
_SPLIT = re.compile(r"[，,；;。\n]|然后|接着|再|并且|之后|\bthen\b|\band then\b", re.I)
_FILL = [
    re.compile(r"(?:在|往|向)?(?P<field>.+?)(?:框|栏|中|里|处)?(?:输入|填写|填入|填|键入)(?:为|成|:|：)?\s*[\"“'‘]?(?P<val>[^\"”'’]+?)[\"”'’]?$"),
    re.compile(r"(?:输入|填写|填入|键入)\s*(?P<field>.+?)(?:为|是|:|：|=)\s*[\"“'‘]?(?P<val>[^\"”'’]+?)[\"”'’]?$"),
    re.compile(r"(?P<field>.+?)\s*(?:为|是|:|：|=)\s*[\"“'‘]?(?P<val>[^\"”'’]+?)[\"”'’]?$"),
    re.compile(r"(?:type|enter|fill in?)\s+[\"']?(?P<val>.+?)[\"']?\s+(?:into|in|for)\s+(?P<field>.+)$", re.I),
    re.compile(r"(?:fill|set)\s+(?P<field>.+?)\s+(?:with|to)\s+[\"']?(?P<val>.+?)[\"']?$", re.I),
]
_CHECK = re.compile(r"^(?:勾选|选中|打勾|check|tick|enable)\s*(?P<x>.+)$", re.I)
_UNCHECK = re.compile(r"^(?:取消勾选|取消选中|去掉勾选|uncheck|untick|disable)\s*(?P<x>.+)$", re.I)
_CLICK = re.compile(r"^(?:点击|单击|点|按下?|打开|切换到|进入|click(?: on)?|press|open)\s*(?P<x>.+)$", re.I)
_SELECT = re.compile(r"(?:选择|选|select|choose|pick)\s*(?P<x>.+)$", re.I)
_EXTRACT = re.compile(r"(读取|获取|查看|提取|返回|告诉我|显示)?.*(结果|result|输出|output)", re.I)


def _norm(s: str) -> str:
    return re.sub(r"[\s▾▼:：*]", "", (s or "")).lower()


def _match(kb, text: str, roles=None, kinds=None) -> str | None:
    """Element whose (normalized) name best matches text."""
    t = _norm(text)
    best, score = None, 0.0
    for eid, el in kb["elements"].items():
        if roles and el["role"] not in roles:
            continue
        n = _norm(el.get("name", ""))
        if not n:
            continue
        if n == t:
            s = 3 + len(n)
        elif n in t:
            s = 1 + len(n) / max(len(t), 1)
        elif t in n:
            s = 0.5 + len(t) / len(n)
        else:
            continue
        if s > score:
            best, score = eid, s
    return best


def _select_by_option(kb, clause: str):
    """Find a <select> option or a custom dropdown option mentioned in the clause."""
    best = None
    for eid, el in kb["elements"].items():
        for o in el.get("options") or []:
            if o["label"] and _norm(o["label"]) in _norm(clause):
                if not best or len(o["label"]) > len(best[1]):
                    best = (eid, o["label"])
    if best:
        return {"action": "select", "element": best[0], "value": best[1]}
    eid = _match(kb, clause, roles={"generic-clickable", "option", "menuitem", "radio", "tab"})
    if eid:
        role = kb["elements"][eid]["role"]
        return {"action": "check" if role == "radio" else "click", "element": eid}
    return None


FILLABLE = {"textbox", "searchbox", "spinbutton", "combobox"}


def rule_plan(kb: dict[str, Any], instruction: str):
    steps, misses = [], []
    for clause in filter(None, (c.strip() for c in _SPLIT.split(instruction))):
        step = None
        if m := _UNCHECK.match(clause):
            eid = _match(kb, m["x"], roles={"checkbox", "switch"})
            step = eid and {"action": "uncheck", "element": eid}
        elif m := _CHECK.match(clause):
            eid = _match(kb, m["x"], roles={"checkbox", "switch", "radio"})
            step = eid and {"action": "check", "element": eid}
        elif m := _SELECT.search(clause):
            step = _select_by_option(kb, clause)
        if not step and _EXTRACT.search(clause):
            eid = next((e for e, el in kb["elements"].items() if el["role"] == "output"), None)
            step = eid and {"action": "extract_text", "element": eid, "as": "result"}
        if not step and (m := _CLICK.match(clause)):
            eid = _match(kb, m["x"], roles={"button", "link", "tab", "generic-clickable", "menuitem", "checkbox", "radio"})
            step = eid and {"action": "click", "element": eid}
        if not step:
            for rx in _FILL:
                if m := rx.match(clause):
                    eid = _match(kb, m["field"], roles=FILLABLE)
                    if eid:
                        el = kb["elements"][eid]
                        act = "select" if el.get("options") else "fill"
                        step = {"action": act, "element": eid, "value": m["val"].strip()}
                        break
        if not step:
            step = _select_by_option(kb, clause)
        if step:
            steps.append(step)
        else:
            misses.append(clause)
    notes = ("rule planner could not map: " + " / ".join(misses)) if misses else ""
    return steps, notes


def pretty(plan_: dict[str, Any], kb: dict[str, Any]) -> str:
    lines = []
    for i, s in enumerate(plan_["steps"], 1):
        el = kb["elements"].get(s.get("element", ""), {})
        tgt = f'{s.get("element", "")} {el.get("role", "")} "{el.get("name", "")}"' if el else ""
        val = f" = {json.dumps(s['value'], ensure_ascii=False)}" if "value" in s else ""
        auto = f"   (auto: {s['auto']})" if s.get("auto") else ""
        lines.append(f"{i:>2}. {s['action']:<12} {tgt}{val}{auto}")
    return "\n".join(lines)
