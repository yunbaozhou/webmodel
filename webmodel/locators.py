"""Locator candidates: build, verify, rebuild and render as code.

A locator *spec* is a plain dict, e.g. {"by": "role", "role": "button", "name": "登录"}.
Specs are stored in the knowledge base; the runner rebuilds Playwright locators
from them, and codegen renders them as Python source.
"""
from __future__ import annotations

import json
import re
from typing import Any

# Roles Playwright's get_by_role understands (generic-clickable is ours, not ARIA).
ARIA_ROLES = {
    "button", "link", "textbox", "searchbox", "combobox", "listbox", "option",
    "checkbox", "radio", "switch", "slider", "spinbutton", "tab", "menuitem",
    "menuitemcheckbox", "menuitemradio", "treeitem", "gridcell",
}

_DYNAMIC_ID = re.compile(r"(\d{4,}|[a-f0-9]{8,}|^:r|ember\d|react-select|mui-\d)", re.I)


def candidate_specs(el: dict[str, Any]) -> list[dict[str, Any]]:
    """Ordered from most robust to least robust."""
    c: list[dict[str, Any]] = []
    if el.get("testid"):
        c.append({"by": "testid", "value": el["testid"]})
    name = el.get("name") or ""
    if el["role"] in ARIA_ROLES and name:
        c.append({"by": "role", "role": el["role"], "name": name, "exact": True})
    if el.get("row_key") and el.get("container_role") in ("row", "listitem") and el["role"] in ARIA_ROLES and name:
        c.append({"by": "within", "container": el["container_role"], "has_text": el["row_key"],
                  "role": el["role"], "name": name})
    if el.get("label"):
        c.append({"by": "label", "value": el["label"], "exact": True})
    if el.get("placeholder"):
        c.append({"by": "placeholder", "value": el["placeholder"], "exact": True})
    if el.get("html_id") and not _DYNAMIC_ID.search(el["html_id"]):
        c.append({"by": "css", "value": f"#{_css_escape(el['html_id'])}"})
    if el.get("html_name"):
        c.append({"by": "css", "value": f'{el["tag"]}[name="{el["html_name"]}"]'})
    if el.get("text") and el["role"] in ("button", "link", "tab", "menuitem", "generic-clickable", "option"):
        c.append({"by": "text", "value": el["text"], "exact": True})
    if el["role"] in ARIA_ROLES and not name:
        c.append({"by": "role", "role": el["role"]})
    if el.get("css"):
        c.append({"by": "css", "value": el["css"]})
    out = []
    for x in c:  # dedupe (e.g. '#msg' from id and from css path)
        if x not in out:
            out.append(x)
    return out


def _css_escape(s: str) -> str:
    return re.sub(r"([^\w-])", r"\\\1", s)


def build(root, spec: dict[str, Any]):
    """root: Page, Frame or FrameLocator."""
    by = spec["by"]
    if by == "testid":
        return root.get_by_test_id(spec["value"])
    if by == "role":
        kw = {}
        if spec.get("name"):
            kw["name"] = spec["name"]
            kw["exact"] = spec.get("exact", True)
        return root.get_by_role(spec["role"], **kw)
    if by == "label":
        return root.get_by_label(spec["value"], exact=spec.get("exact", True))
    if by == "placeholder":
        return root.get_by_placeholder(spec["value"], exact=spec.get("exact", True))
    if by == "text":
        return root.get_by_text(spec["value"], exact=spec.get("exact", True))
    if by == "css":
        return root.locator(spec["value"])
    if by == "within":
        return root.get_by_role(spec["container"]).filter(has_text=spec["has_text"]).get_by_role(
            spec["role"], name=spec["name"], exact=True)
    raise ValueError(f"unknown locator spec: {spec}")


def frame_root(page, frame_chain: list[str] | None):
    root = page
    for sel in frame_chain or []:
        root = root.frame_locator(sel)
    return root


def to_code(spec: dict[str, Any], root: str = "page") -> str:
    by = spec["by"]
    q = lambda s: json.dumps(s, ensure_ascii=False)  # noqa: E731
    if by == "testid":
        return f"{root}.get_by_test_id({q(spec['value'])})"
    if by == "role":
        if spec.get("name"):
            return f"{root}.get_by_role({q(spec['role'])}, name={q(spec['name'])}, exact=True)"
        return f"{root}.get_by_role({q(spec['role'])})"
    if by == "label":
        return f"{root}.get_by_label({q(spec['value'])}, exact=True)"
    if by == "placeholder":
        return f"{root}.get_by_placeholder({q(spec['value'])}, exact=True)"
    if by == "text":
        return f"{root}.get_by_text({q(spec['value'])}, exact=True)"
    if by == "within":
        return (f"{root}.get_by_role({q(spec['container'])}).filter(has_text={q(spec['has_text'])})"
                f".get_by_role({q(spec['role'])}, name={q(spec['name'])}, exact=True)")
    return f"{root}.locator({q(spec['value'])})"


def frame_code(frame_chain: list[str] | None) -> str:
    s = "page"
    for sel in frame_chain or []:
        s += f".frame_locator({json.dumps(sel, ensure_ascii=False)})"
    return s


def _proven_in_page(el: dict[str, Any], spec: dict[str, Any]) -> bool:
    """extract.js already checked (querySelectorAll) that this css selector matches exactly this element."""
    fast = el.get("fast") or {}
    if spec.get("by") != "css" or el.get("in_shadow"):
        return False
    v = spec["value"]
    return bool((fast.get("css") and v == el.get("css")) or
                (fast.get("id") and el.get("html_id") and v == f"#{_css_escape(el['html_id'])}") or
                (fast.get("name") and el.get("html_name") and v == f'{el["tag"]}[name="{el["html_name"]}"]'))


async def verify(frame, el: dict[str, Any], quick: bool = False) -> list[dict[str, Any]]:
    """Keep only candidates that match exactly one element and that element is this one.
    quick=True returns just the css candidates proven inside the page (no browser round trips): used when a very
    large page has used up its verification time; the element stays usable and is completed on a later visit."""
    ok = []
    for spec in candidate_specs(el):
        if _proven_in_page(el, spec):
            ok.append(spec)
            if len(ok) >= 3:
                break
            continue
        if quick:
            continue
        try:
            loc = build(frame, spec)
            if await loc.count() != 1:
                continue
            got = await loc.get_attribute("data-wm-id", timeout=1000)
            if got == el["wm_id"]:
                ok.append(spec)
                if len(ok) >= 3:
                    break
        except Exception:
            continue
    return ok
