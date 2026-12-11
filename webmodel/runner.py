"""Deterministic plan execution with self-healing.

For each step the runner tries the element's stored locators in order (no LLM).
If none resolves, it heals:
  1. re-extract the live page and fuzzy-match by role + accessible name;
  2. if still ambiguous and an LLM is configured, ask the LLM to pick the element.
Healed locators are written back into the KB so the next run is fast again.
"""
from __future__ import annotations

import asyncio
import difflib
import json
import time
from pathlib import Path
from typing import Any

from playwright.async_api import async_playwright

from . import kb as K
from . import llm
from . import locators as L
from .analyzer import extract_page, launch, prepare_context, settle


class StepError(RuntimeError):
    pass


async def _resolve(page, el: dict[str, Any], timeout_ms: int):
    root = L.frame_root(page, el.get("frame"))
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        for spec in el.get("locators", []):
            try:
                loc = L.build(root, spec)
                if await loc.count() == 1 and (el["role"] == "output" or await loc.is_visible()):
                    return loc, spec
            except Exception:
                pass
        if time.monotonic() > deadline:
            return None, None
        await asyncio.sleep(0.2)


async def _heal(page, eid: str, el: dict[str, Any], log) -> dict[str, Any] | None:
    live = await extract_page(page)
    live = [x for x in live if x.get("locators")]
    target = (el.get("name") or "").lower()

    def score(x):
        s = difflib.SequenceMatcher(None, target, (x.get("name") or "").lower()).ratio()
        if x["role"] == el["role"]:
            s += 0.3
        if x.get("html_name") and x.get("html_name") == el.get("html_name"):
            s += 0.4
        n = (x.get("name") or "").lower()
        if target and n and (target in n or n in target):
            s += 0.3
        return s

    ranked = sorted(live, key=score, reverse=True)
    if ranked and score(ranked[0]) >= 1.0 and (len(ranked) == 1 or score(ranked[0]) - score(ranked[1]) > 0.15):
        log(f"    healed {eid} by similarity -> \"{ranked[0].get('name')}\"")
        return ranked[0]
    if llm.available() and ranked:
        cands = ranked[:25]
        listing = "\n".join(f"{i}: {K.describe_element('x', c)}" for i, c in enumerate(cands))
        ans = llm.complete_json(
            "Pick the element on the current page that best corresponds to the target element. "
            'Return JSON {"index": n} or {"index": null} if none fits.',
            f"TARGET: {K.describe_element(eid, el)}\n\nCURRENT PAGE CANDIDATES:\n{listing}",
            max_tokens=100)
        idx = ans.get("index")
        if idx is not None and 0 <= int(idx) < len(cands):
            log(f"    healed {eid} by LLM -> \"{cands[int(idx)].get('name')}\"")
            return cands[int(idx)]
    return None


async def _do(page, step: dict[str, Any], loc, el):
    a, v = step["action"], step.get("value")
    if a == "click":
        await loc.click()
    elif a == "dblclick":
        await loc.dblclick()
    elif a == "hover":
        await loc.hover()
    elif a == "fill":
        await loc.fill(str(v))
    elif a == "select":
        if el and el.get("tag") == "select":
            opts = el.get("options") or []
            match = next((o for o in opts if o["label"] == v or o["value"] == v), None)
            await loc.select_option(value=match["value"]) if match else await loc.select_option(label=str(v))
        else:  # custom combobox: open it, then click the option text
            await loc.click()
            await page.get_by_text(str(v), exact=True).first.click()
    elif a == "check":
        await loc.check()
    elif a == "uncheck":
        await loc.uncheck()
    elif a == "extract_text":
        return (await loc.inner_text()).strip()
    else:
        raise StepError(f"unsupported action {a}")
    return None


async def run_plan(kb: dict[str, Any], plan: dict[str, Any], *, headless: bool = True, kb_path: str | None = None,
                   storage_state: str | None = None, step_timeout_ms: int = 5000, slow_mo: int = 0,
                   screenshot_dir: str | None = None, keep_open_ms: int = 0, log=print) -> dict[str, Any]:
    report = {"ok": True, "steps": [], "outputs": {}, "healed": []}
    t0 = time.monotonic()
    async with async_playwright() as pw:
        browser = await launch(pw, headless)
        ctx = await browser.new_context(storage_state=storage_state, viewport={"width": 1366, "height": 900})
        await prepare_context(ctx)
        page = await ctx.new_page()
        page.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
        await page.goto(kb.get("final_url") or kb["url"], wait_until="domcontentloaded")
        await settle(page, 100)

        for i, step in enumerate(plan["steps"], 1):
            a = step["action"]
            rec = {"i": i, **step}
            try:
                if a == "goto":
                    await page.goto(step["value"], wait_until="domcontentloaded")
                elif a == "wait":
                    await page.wait_for_timeout(int(step.get("value", 500)))
                elif a == "press" and not step.get("element"):
                    await page.keyboard.press(step["value"])
                elif a == "assert_text":
                    await page.get_by_text(step["value"]).first.wait_for(timeout=step_timeout_ms)
                else:
                    eid = step["element"]
                    el = kb["elements"][eid]
                    loc, spec = await _resolve(page, el, step_timeout_ms)
                    if loc is None:
                        log(f"  step {i}: locators for {eid} failed, healing ...")
                        new = await _heal(page, eid, el, log)
                        if not new:
                            raise StepError(f"element {eid} \"{el.get('name')}\" not found and could not heal")
                        el.update({k: new[k] for k in ("locators", "name", "frame", "role") if k in new})
                        el["healed"] = time.strftime("%Y-%m-%d %H:%M:%S")
                        report["healed"].append(eid)
                        loc, spec = await _resolve(page, el, 1000)
                        if loc is None:
                            raise StepError(f"healed locator for {eid} did not resolve")
                    rec["locator"] = spec
                    if spec is not el["locators"][0]:
                        # a fallback worked: promote it so the next run hits it first
                        el["locators"].remove(spec)
                        el["locators"].insert(0, spec)
                        report.setdefault("promoted", []).append(eid)
                    if a == "press":
                        await loc.press(step["value"])
                        out = None
                    else:
                        out = await _do(page, step, loc, el)
                    if out is not None:
                        report["outputs"][step.get("as", eid)] = out
                        rec["output"] = out
                await settle(page, 150 + slow_mo)
                rec["status"] = "ok"
                log(f"  ✓ {i}. {a} {step.get('element', '')} {json.dumps(step.get('value', ''), ensure_ascii=False) if 'value' in step else ''}")
            except Exception as e:  # noqa: BLE001
                rec["status"] = "error"
                rec["error"] = str(e).splitlines()[0][:300]
                report["ok"] = False
                log(f"  ✗ {i}. {a} {step.get('element', '')}: {rec['error']}")
                if screenshot_dir:
                    Path(screenshot_dir).mkdir(parents=True, exist_ok=True)
                    shot = str(Path(screenshot_dir) / f"fail_step{i}.png")
                    await page.screenshot(path=shot, full_page=True)
                    rec["screenshot"] = shot
                report["steps"].append(rec)
                break
            report["steps"].append(rec)

        report["final_url"] = page.url
        if screenshot_dir and report["ok"]:
            Path(screenshot_dir).mkdir(parents=True, exist_ok=True)
            await page.screenshot(path=str(Path(screenshot_dir) / "final.png"), full_page=True)
        if keep_open_ms:
            await page.wait_for_timeout(keep_open_ms)
        await browser.close()

    report["seconds"] = round(time.monotonic() - t0, 2)
    changed = report["healed"] + report.get("promoted", [])
    if changed and kb_path:
        K.save(kb, kb_path)
        log(f"  KB updated (healed: {report['healed']}, promoted fallback: {report.get('promoted', [])})")
    return report
