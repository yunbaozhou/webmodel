"""Step execution on a live page.

resolve:  stored locators -> open hidden state (trigger path) -> dismiss blocking overlays -> heal (policy)
execute:  action incl. component-library aware select, set_value, upload, download, scroll_until, extract_table
verify:   `expect` post-conditions;  `when` pre-conditions;  `retry`, `optional`
"""
from __future__ import annotations

import asyncio
import difflib
import re
import time
from pathlib import Path
from typing import Any, Callable

from . import kb as K
from . import llm
from . import locators as L
from .analyzer import extract_page, settle

ACTIONS = {"click", "dblclick", "hover", "fill", "type", "select", "check", "uncheck", "press", "set_value",
           "upload", "download", "goto", "back", "reload", "wait", "wait_for", "scroll", "scroll_until",
           "extract_text", "extract_table", "extract_list", "assert_text"}

# actions that look at the page without changing it
READ_ONLY = {"extract_text", "extract_table", "extract_list", "assert_text"}

# --------------------------------------------------------------------------- errors
class StepError(RuntimeError):
    def __init__(self, msg: str, rec: dict | None = None, kind: str = "error"):
        super().__init__(msg)
        self.rec = rec or {}
        self.kind = kind  # error | needs_approval | needs_human


# --------------------------------------------------------------------------- waiting
_FP_JS = """() => {
  const els = document.querySelectorAll('a[href],button,input,select,textarea,[role],[onclick],[contenteditable],[tabindex]');
  let h = 0, n = 0;
  for (const e of els) {
    const r = e.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    n++;
    const s = e.tagName + (e.getAttribute('role') || '') + (e.getAttribute('aria-label') || '') + (e.textContent || '').slice(0, 30);
    for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  }
  return n + ':' + h;
}"""


async def fingerprint(page) -> str:
    try:
        return await page.evaluate(_FP_JS)
    except Exception:
        return ""


# --------------------------------------------------------------------------- captcha / login detection
_CAPTCHA_JS = r"""() => {
  const srcs = [...document.querySelectorAll('iframe')].map(f => f.src || '');
  if (srcs.some(s => /recaptcha|hcaptcha|turnstile|geetest|captcha|arkoselabs|funcaptcha/i.test(s))) return 'captcha-iframe';
  const t = (document.body && document.body.innerText || '').slice(0, 5000);
  if (/拖动滑块|滑动验证|向右滑动|安全验证|人机验证|请完成验证|verify you are human|are you a robot|complete the captcha|unusual traffic/i.test(t)) return 'captcha-text';
  if (document.querySelector('[class*=captcha i],[id*=captcha i],[class*=geetest],[class*=nc_wrapper],[class*=slider-verify]')) return 'captcha-element';
  return null;
}"""

_LOGIN_JS = r"""() => {
  const pw = [...document.querySelectorAll('input[type=password]')].filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
  return pw.length > 0;
}"""


# A page that is only the answer of an anti-bot gateway / WAF. These pages are tiny and carry a recognisable marker.
_BLOCK_JS = r"""() => {
  const t = (document.body && document.body.innerText || '').trim();
  if (t.length > 1500) return null;
  const m = t.match(/whaleguard\s*blockId|access denied|request blocked|you have been blocked|attention required|unusual traffic|are you a robot|pardon our interruption|访问被拒绝|訪問被拒絕|请求被拦截|請求被攔截|您的访问出现异常|系统检测到异常|error\s*1020|bot detection|automated (access|queries)/i);
  if (m) return m[0];
  return null;
}"""


async def detect_block(page) -> str | None:
    """Marker text if the page is a refusal from the site's bot protection (not something to work around)."""
    try:
        return await page.evaluate(_BLOCK_JS)
    except Exception:
        return None


async def detect_captcha(page) -> str | None:
    try:
        return await page.evaluate(_CAPTCHA_JS)
    except Exception:
        return None


async def looks_like_login(page) -> bool:
    try:
        return bool(await page.evaluate(_LOGIN_JS))
    except Exception:
        return False


# --------------------------------------------------------------------------- form state (approval binding)
_FORM_JS = r"""() => {
  const out = [];
  const vis = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const t = s => (s || '').replace(/\s+/g, ' ').trim();
  const lab = el => t((el.labels && el.labels[0] && el.labels[0].innerText) || el.getAttribute('aria-label') ||
                      el.getAttribute('placeholder') || el.getAttribute('name') || el.id || el.tagName.toLowerCase()).slice(0, 60);
  for (const el of document.querySelectorAll('input,select,textarea,[contenteditable=""],[contenteditable=true],[role=combobox],[role=switch],[aria-checked]')) {
    if (out.length >= 300) break;
    const tag = el.tagName.toLowerCase(), type = (el.getAttribute('type') || '').toLowerCase();
    if (['hidden', 'submit', 'button', 'reset', 'image'].includes(type) || !vis(el)) continue;
    let kind = type || tag, v;
    if (tag === 'select') v = [...el.selectedOptions].map(o => t(o.textContent)).join(',');
    else if (type === 'checkbox' || type === 'radio') v = el.checked ? 'on' : '';
    else if (type === 'file') v = [...(el.files || [])].map(f => f.name).join(',');
    else if (tag === 'input' || tag === 'textarea') v = el.value || '';
    else if (el.hasAttribute('aria-checked')) { kind = 'switch'; v = el.getAttribute('aria-checked') === 'true' ? 'on' : ''; }
    else { kind = el.getAttribute('role') || 'text'; v = t(el.innerText).slice(0, 200); }
    out.push([lab(el), kind, String(v).slice(0, 500)]);
  }
  return out;
}"""

_FOCUS_JS = r"""() => {
  const t = s => (s || '').replace(/\s+/g, ' ').trim();
  const el = document.activeElement;
  if (!el || el === document.body) return '';
  const parts = [t(el.innerText || el.value || '').slice(0, 60)];
  const form = el.closest('form');
  if (form) {
    const sb = form.querySelector('button[type=submit],input[type=submit],input[type=image],button:not([type])');
    if (sb) parts.push(t(sb.innerText || sb.value || sb.getAttribute('aria-label')).slice(0, 60));
  }
  const dlg = el.closest('[role=dialog],[role=alertdialog],[aria-modal=true],dialog,.modal,.el-dialog,.el-message-box,.ant-modal');
  if (dlg) parts.push(t(dlg.innerText).slice(0, 160));
  return (el.tagName === 'BUTTON' || el.getAttribute('role') === 'button' || form || dlg) ? parts.join(' | ') : '';
}"""


async def form_state(page) -> list[list[str]]:
    """[label, kind, value] of every visible control in every frame: what the page would submit right now."""
    out: list[list[str]] = []
    for frame in page.frames:
        try:
            out.extend(await frame.evaluate(_FORM_JS))
        except Exception:
            continue
    return out


async def focus_context(page) -> str:
    """Text that tells how risky pressing Enter is right now: focused button, its form's submit label, its dialog."""
    try:
        return await page.evaluate(_FOCUS_JS)
    except Exception:
        return ""


# --------------------------------------------------------------------------- overlays
_OVERLAY_SEL = ("[role=dialog]:visible, [role=alertdialog]:visible, [aria-modal=true]:visible, .modal:visible, "
                ".el-dialog__wrapper:visible, .el-message-box__wrapper:visible, .ant-modal-wrap:visible, "
                "[class*=cookie]:visible, [id*=cookie]:visible, [class*=consent]:visible, [id*=consent]:visible, "
                "[class*=popup]:visible, [class*=notice-modal]:visible")
# Closing an unexpected popup must never *agree* to anything: no "同意", "OK", "accept all", "确定" here.
# A popup that only offers such a button is left alone and the step fails with a clear error instead.
_CLOSE_NAMES = re.compile(r"^(关闭|關閉|×|✕|✖|x|close|dismiss|我知道了|知道了|稍后|稍後|以后再说|以後再說|跳过|跳過|skip|not now|"
                          r"no thanks|拒绝|拒絕|全部拒绝|全部拒絕|reject|reject all|decline|仅必要|僅必要|necessary only|"
                          r"只接受必要|取消|cancel|got it)$", re.I)


async def dismiss_overlays(page, protect_text: list[str] | None = None, log: Callable = print) -> list[str]:
    """Close unexpected popups (notices, cookie banners) that block the target. Never touches an overlay
    containing a protected text (the dialog we intend to use)."""
    closed = []
    try:
        overlays = page.locator(_OVERLAY_SEL)
        n = min(await overlays.count(), 5)
        for i in range(n):
            ov = overlays.nth(i)
            try:
                txt = (await ov.inner_text(timeout=500))[:2000]
            except Exception:
                continue
            if protect_text and any(t and t in txt for t in protect_text):
                continue
            btns = ov.locator("button:visible, a:visible, [role=button]:visible, [aria-label]:visible, .close:visible")
            m = min(await btns.count(), 30)
            for j in range(m):
                b = btns.nth(j)
                try:
                    name = ((await b.get_attribute("aria-label")) or (await b.inner_text(timeout=300)) or "").strip()
                except Exception:
                    continue
                if _CLOSE_NAMES.match(name):
                    await b.click(timeout=1500)
                    closed.append(name)
                    log(f"    dismissed overlay via {name!r}")
                    await settle(page, 200, 1500)
                    break
            else:
                # some sites close with a plain <p>Close</p> or <span>×</span>: any leaf whose whole text is a close word
                try:
                    leaf = ov.get_by_text(_CLOSE_NAMES).last
                    if await leaf.count() and await leaf.is_visible():
                        name = (await leaf.inner_text(timeout=300)).strip()
                        await leaf.click(timeout=1500)
                        closed.append(name)
                        log(f"    dismissed overlay via text {name!r}")
                        await settle(page, 200, 1500)
                except Exception:
                    pass
    except Exception:
        pass
    if not closed:
        try:  # last resort: Escape
            if await page.locator("[role=dialog]:visible, [aria-modal=true]:visible").count():
                await page.keyboard.press("Escape")
                await settle(page, 200, 1000)
        except Exception:
            pass
    return closed


# --------------------------------------------------------------------------- resolution
async def _try_locators(page, el: dict[str, Any], timeout_ms: int):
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
        if time.monotonic() >= deadline:
            return None, None
        await asyncio.sleep(0.15)


async def heal_candidates(page, eid: str, el: dict[str, Any]) -> tuple[dict | None, str]:
    live = [x for x in await extract_page(page) if x.get("locators")]
    target = (el.get("name") or "").lower()

    def score(x):
        n = (x.get("name") or "").lower()
        s = difflib.SequenceMatcher(None, target, n).ratio()
        if x["role"] == el["role"]:
            s += 0.3
        if x.get("html_name") and x.get("html_name") == el.get("html_name"):
            s += 0.4
        if x.get("html_id") and x.get("html_id") == el.get("html_id"):
            s += 0.4
        if target and n and (target in n or n in target):
            s += 0.3
        if el.get("row_key") and x.get("row_key") == el.get("row_key"):
            s += 0.2
        return s

    same_role = [x for x in live if x["role"] == el["role"]] or live
    ranked = sorted(same_role, key=score, reverse=True)
    if ranked and score(ranked[0]) >= 1.0 and (len(ranked) == 1 or score(ranked[0]) - score(ranked[1]) > 0.15):
        return ranked[0], "similarity"
    if llm.available() and ranked:
        cands = ranked[:25]
        listing = "\n".join(f"{i}: {K.describe_element('x', c)}" for i, c in enumerate(cands))
        try:
            ans = llm.complete_json(
                "Pick the element on the current page that corresponds to the target element (same purpose, "
                "possibly renamed or moved). If none clearly fits, answer null. Return JSON {\"index\": n|null}.",
                f"TARGET: {K.describe_element(eid, el)}\n\nCURRENT PAGE CANDIDATES:\n{listing}", max_tokens=100)
            idx = ans.get("index")
            if idx is not None and 0 <= int(idx) < len(cands):
                return cands[int(idx)], "llm"
        except Exception:
            pass
    return None, ""


async def resolve(page, kb: dict[str, Any], step: dict, *, timeout_ms: int, rec: dict, log: Callable,
                  heal_policy: Callable[[dict, dict], str] | None = None):
    """Returns (locator, element_dict). heal_policy(el, candidate) -> 'apply' | 'confirm' | 'refuse'."""
    eid = step["element"]
    el = kb["elements"].get(eid) or step.get("el")
    if el is None:
        raise StepError(f"unknown element {eid} on page {kb.get('page_id')}", rec)
    if step.get("el") and el is not step["el"]:
        # a recorded workflow carries its own element snapshot: use its locators as extra fallbacks
        extra = [l for l in step["el"].get("locators", []) if l not in el.get("locators", [])]
        if extra:
            el = {**el, "locators": el.get("locators", []) + extra}
    trig = K.trigger_path(kb, eid) if eid in kb["elements"] else []
    loc, spec = await _try_locators(page, el, 700 if trig else min(timeout_ms, 2500))
    if loc is None and trig:
        for t in trig:
            tloc, _ = await _try_locators(page, kb["elements"][t], 2000)
            if tloc is not None:
                await tloc.click()
                await settle(page, 200, 2000)
                rec.setdefault("auto_clicked", []).append(t)
        loc, spec = await _try_locators(page, el, timeout_ms)
    if loc is None:
        closed = await dismiss_overlays(page, protect_text=[el.get("name") or ""], log=log)
        if closed:
            rec["dismissed_overlays"] = closed
        loc, spec = await _try_locators(page, el, timeout_ms if not closed else 2500)
    if loc is None:
        cap = await detect_captcha(page)
        if cap:
            raise StepError(f"page shows a captcha/verification ({cap}); a human must solve it", rec, "needs_human")
        if heal_policy is None:
            raise StepError(f'element {eid} "{el.get("name")}" not found', rec)
        log(f"    locators for {eid} failed, healing ...")
        cand, how = await heal_candidates(page, eid, el)
        if not cand:
            raise StepError(f'element {eid} "{el.get("name")}" not found on page and could not be healed', rec)
        decision = heal_policy(el, cand)
        rec["heal"] = {"method": how, "from": el.get("name"), "to": cand.get("name"), "decision": decision}
        if decision == "refuse":
            raise StepError(f'element {eid} "{el.get("name")}" not found (healing disabled)', rec)
        if decision == "confirm":
            rec["heal_candidate"] = {k: cand.get(k) for k in ("name", "role", "locators", "frame", "css", "label",
                                                              "placeholder", "html_id", "html_name", "context", "row_key")}
            rec["heal_candidate"]["locators"] = (cand.get("locators") or []) + [
                l for l in el.get("locators", []) if l not in (cand.get("locators") or [])]
            raise StepError(f'element "{el.get("name")}" changed; best match is "{cand.get("name")}" - needs confirmation',
                            rec, "needs_approval")
        rec["healed"] = True
        rec["heal_patch"] = {k: cand[k] for k in ("locators", "name", "frame", "role", "css", "label", "placeholder",
                                                  "html_id", "html_name", "context", "row_key") if k in cand}
        # keep the old locators as fallbacks: if the page reverts, they still work
        rec["heal_patch"]["locators"] = cand.get("locators", []) + [l for l in el.get("locators", [])
                                                                     if l not in cand.get("locators", [])]
        el = {**el, **rec["heal_patch"]}
        loc, spec = await _try_locators(page, el, 2000)
        if loc is None:
            raise StepError(f"healed locator for {eid} did not resolve", rec)
    if el.get("locators") and spec is not el["locators"][0] and spec in el["locators"]:
        rec["promote"] = spec
    rec["locator"] = spec
    return loc, el


# --------------------------------------------------------------------------- conditions
async def check_condition(page, kb, cond: dict, timeout_ms: int) -> tuple[bool, str]:
    """cond keys (all must hold): text, no_text, url_contains, title_contains, element (visible), no_element."""
    deadline = time.monotonic() + timeout_ms / 1000
    last = ""
    while True:
        ok, last = True, ""
        try:
            body = None
            if "text" in cond or "no_text" in cond:
                body = await page.inner_text("body")
            if "text" in cond and str(cond["text"]) not in body:
                ok, last = False, f"text {cond['text']!r} not on page"
            if ok and "no_text" in cond and str(cond["no_text"]) in body:
                ok, last = False, f"text {cond['no_text']!r} is on page"
            if ok and "url_contains" in cond and str(cond["url_contains"]) not in page.url:
                ok, last = False, f"url {page.url} lacks {cond['url_contains']!r}"
            if ok and "title_contains" in cond and str(cond["title_contains"]) not in await page.title():
                ok, last = False, f"title lacks {cond['title_contains']!r}"
            for key, want in (("element", True), ("no_element", False)):
                if ok and key in cond:
                    el = kb["elements"].get(cond[key])
                    vis = False
                    if el:
                        loc, _ = await _try_locators(page, el, 0)
                        vis = loc is not None
                    if vis != want:
                        ok, last = False, f"element {cond[key]} {'not ' if want else ''}visible"
        except Exception as e:  # noqa: BLE001 - page navigating
            ok, last = False, str(e).splitlines()[0][:120]
        if ok or time.monotonic() >= deadline:
            return ok, last
        await asyncio.sleep(0.2)


# --------------------------------------------------------------------------- actions
async def _select_custom(page, loc, value: str, timeout_ms: int):
    """Component-library dropdowns (Element/Ant/MUI...) often render options in a portal under <body>.

    In current Element Plus / Ant Design the element with role=combobox is a tiny read-only <input> that sits under
    the placeholder text, so it cannot be clicked itself (seen on element-plus.org: the click timed out). Open the
    dropdown the way a person does: click the select's box; if that is not possible either, focus it and press ArrowDown."""
    first_error: Exception | None = None
    opened = False
    try:
        await loc.click(timeout=min(1500, timeout_ms))
        opened = True
    except Exception as e:  # noqa: BLE001
        first_error = e
    if not opened:
        cls = "contains(concat(' ', normalize-space(@class), ' '), ' %s ')"
        for name in ("el-select__wrapper", "ant-select-selector", "el-select", "ant-select", "arco-select-view", "n-base-selection",
                     "t-select", "MuiSelect-select"):
            box = loc.locator(f"xpath=ancestor-or-self::*[{cls % name}][1]")
            try:
                if await box.count():
                    await box.click(timeout=min(2000, timeout_ms))
                    opened = True
                    break
            except Exception:
                continue
    if not opened:
        if "intercepts pointer events" in str(first_error):
            raise first_error  # something else covers it (a popup): the engine closes that and retries
        try:
            await loc.focus(timeout=1500)
            await page.keyboard.press("ArrowDown")
        except Exception as e:
            raise StepError(f"could not open the dropdown: {str(e).splitlines()[0][:160]}") from None
    await settle(page, 150, 1500)
    cands = [
        page.get_by_role("option", name=value, exact=True),
        page.locator(".el-select-dropdown__item:visible, .ant-select-item-option:visible, .MuiMenuItem-root:visible, "
                     "[role=option]:visible, li:visible").filter(has_text=re.compile(rf"^\s*{re.escape(value)}\s*$")),
        page.get_by_text(value, exact=True),
    ]
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        for c in cands:
            try:
                n = await c.count()
                for i in range(n - 1, -1, -1):  # last match is usually the freshly opened popup
                    if await c.nth(i).is_visible():
                        await c.nth(i).click()
                        return
            except Exception:
                pass
        await asyncio.sleep(0.15)
    # searchable selects: type to filter, then Enter
    try:
        await page.keyboard.type(value, delay=20)
        await settle(page, 200, 1500)
        await page.keyboard.press("Enter")
        return
    except Exception:
        pass
    raise StepError(f"option {value!r} not found in dropdown")


_SET_VALUE_JS = """(el, v) => {
  const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, 'value');
  el.removeAttribute('readonly');
  setter && setter.set ? setter.set.call(el, v) : (el.value = v);
  el.dispatchEvent(new Event('input', {bubbles: true}));
  el.dispatchEvent(new Event('change', {bubbles: true}));
  el.dispatchEvent(new Event('blur', {bubbles: true}));
  return el.value;
}"""

_TABLE_JS = """(t) => {
  const tbl = t.tagName === 'TABLE' ? t : (t.querySelector('table') || t);
  const rows = [...tbl.querySelectorAll('tr')];
  if (!rows.length) {   // div-based grids (role=row / role=cell)
    const r2 = [...tbl.querySelectorAll('[role=row]')];
    return r2.map(r => [...r.querySelectorAll('[role=cell],[role=gridcell],[role=columnheader]')].map(c => c.innerText.trim()));
  }
  return rows.map(r => [...r.querySelectorAll('th,td')].map(c => c.innerText.trim()));
}"""


# Repeated records that are not a <table>: search results, product cards, flight lists. Finds the group of sibling
# elements that look alike and carry the most text, and returns one record per item.
_LIST_JS = r"""([root, maxItems, like]) => {
  const R = root || document.body;
  const vis = el => { const r = el.getBoundingClientRect(); return r.width > 1 && r.height > 1; };
  const clean = s => (s || '').replace(/[ \t\u00a0]+/g, ' ').trim();
  const sig = el => el.tagName + '|' + [...el.classList].filter(c => !/\d{3,}|active|selected|hover|current|first|last|odd|even|open/i.test(c)).sort().join('.');
  let best = null, bestScore = 0;
  const parents = [R, ...R.querySelectorAll('*')];
  if (like && like.item) {
    // a list seen before (page 1 of the same results): take the same kind of items even if only one or two are left
    for (const parent of parents) {
      if (sig(parent) !== like.parent) continue;
      const g = [...parent.children].filter(k => vis(k) && sig(k) === like.item && (k.innerText || '').trim());
      if (g.length > (best ? best.length : 0)) best = g;
    }
  }
  if (!best) for (const parent of parents) {
    const kids = parent.children;
    if (!kids || kids.length < 3) continue;
    const groups = new Map();
    for (const k of kids) {
      if (/^(SCRIPT|STYLE|TEMPLATE|OPTION|BR|HR)$/.test(k.tagName) || !vis(k)) continue;
      const s = sig(k);
      if (!groups.has(s)) groups.set(s, []);
      groups.get(s).push(k);
    }
    for (const g of groups.values()) {
      if (g.length < 3) continue;
      let chars = 0, lines = 0;
      for (const k of g) { const tx = (k.innerText || '').trim(); chars += Math.min(tx.length, 600); lines += tx.split('\n').filter(x => x.trim()).length; }
      const avg = chars / g.length, avgLines = lines / g.length;
      if (avg < 6) continue;
      // many alike siblings with several text lines each = records; nav bars (short, one line) score low
      const score = g.length * avg * (avgLines >= 2 ? 2 : 1) * (g[0].tagName === 'TR' ? 1.5 : 1);
      if (score > bestScore) { best = g; bestScore = score; }
    }
  }
  if (!best) return {kind: 'none', items: []};
  const shape = {item: sig(best[0]), parent: sig(best[0].parentElement)};
  if (best[0].tagName === 'TR') {
    const tbl = best[0].closest('table');
    const rows = [...tbl.querySelectorAll('tr')].map(r => [...r.querySelectorAll('th,td')].map(c => clean(c.innerText)));
    return {kind: 'table', like: shape, rows: rows.filter(r => r.some(c => c)).slice(0, maxItems + 1)};
  }
  const items = [];
  for (const k of best.slice(0, maxItems)) {
    const fields = (k.innerText || '').split('\n').map(clean).filter(Boolean).slice(0, 40).map(x => x.slice(0, 300));
    if (!fields.length) continue;
    const links = [...new Set([...k.querySelectorAll('a[href]')].map(a => a.href).filter(h => /^https?:/.test(h)))].slice(0, 5);
    const rec = {fields};
    if (links.length) rec.links = links;
    items.push(rec);
  }
  return {kind: 'list', like: shape, total: best.length, items};
}"""

_BIGGEST_TABLE_JS = r"""() => {
  let best = null, n = 0;
  for (const t of document.querySelectorAll('table,[role=table],[role=grid]')) {
    const r = t.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    const c = t.querySelectorAll('tr,[role=row]').length;
    if (c > n) { best = t; n = c; }
  }
  return best;
}"""


def _rows_to_records(rows: list[list[str]]) -> list:
    rows = [[re.sub(r"\s+", " ", c).strip() if isinstance(c, str) else c for c in r] for r in rows]  # "Code\n(IATA)" -> one line
    rows = [r for r in rows if any(c for c in r)]
    if len(rows) >= 2 and len(set(rows[0])) == len(rows[0]) and all(rows[0]):
        head = rows[0]
        return [dict(zip(head, r)) for r in rows[1:] if len(r) == len(head)] or rows
    return rows


async def detect_list(page, loc=None, max_items: int = 200, like: dict | None = None) -> dict:
    """{"kind": list|table|none, "like": shape of the items, "items"/"rows": ...} for the main repeated structure."""
    best: dict = {"kind": "none", "items": []}
    if loc is not None:
        best = await loc.evaluate("(el, a) => (" + _LIST_JS + ")([el, a[0], a[1]])", [max_items, like])
    else:
        size = -1
        for frame in page.frames:  # result lists often live in an iframe
            try:
                got = await frame.evaluate(_LIST_JS, [None, max_items, like])
            except Exception:
                continue
            n = sum(len(" ".join(i.get("fields", []))) for i in got.get("items", [])) + \
                sum(len(" ".join(r)) for r in got.get("rows", []))
            if n > size:
                best, size = got, n
    return best


async def extract_list(page, loc=None, value: Any = None) -> list:
    """Records of the main repeated structure (inside `loc`, or on the whole page). Tables come back as
    header-keyed dicts, other lists as {"fields": [text lines], "links": [...]}.
    value: max items, or {"max": n, "like": shape} to follow a list whose shape is already known."""
    like = value.get("like") if isinstance(value, dict) else None
    n = (value.get("max") if isinstance(value, dict) else value) or 200
    best = await detect_list(page, loc, max(1, min(int(n), 1000)), like)
    if best.get("kind") == "table":
        return _rows_to_records(best.get("rows", []))
    return best.get("items", [])


# A clickable row can hold controls with handlers of their own ("I agree to the <Terms>": the row ticks the box, the
# link opens the terms). A click in the middle of the row may land on the inner control. Returns a point inside
# the element that belongs to the element itself, or null when the middle is fine / nothing better is found.
_OWN_POINT_JS = """(el) => {
  const has = window.__wmHasClick;
  if (typeof has !== 'function') return null;
  const r = el.getBoundingClientRect();
  const foreign = (x, y) => {
    let t = document.elementFromPoint(r.left + x, r.top + y);
    if (!t || !el.contains(t)) return true;
    for (; t && t !== el; t = t.parentElement) if (has(t)) return true;
    return false;
  };
  if (!foreign(r.width / 2, r.height / 2)) return null;
  const ys = [r.height / 2, r.height / 4, r.height * 3 / 4];
  const xs = [Math.min(10, r.width / 2), r.width / 8, r.width / 4, r.width * 3 / 4, r.width - Math.min(10, r.width / 2)];
  for (const y of ys) for (const x of xs) if (!foreign(x, y)) return {x, y};
  return null;
}"""


async def _own_point(loc, el: dict | None) -> dict | None:
    if not (el and el.get("custom")):
        return None
    try:
        await loc.scroll_into_view_if_needed(timeout=1000)
        return await loc.evaluate(_OWN_POINT_JS)
    except Exception:
        return None


async def do_action(page, step: dict, loc, el: dict | None, *, timeout_ms: int, files: dict) -> Any:
    a, v = step["action"], step.get("value")
    if a in ("click", "dblclick", "check", "uncheck"):
        try:  # actionability check without acting: a popup over the target shows up here quickly
            await loc.click(trial=True, timeout=min(1500, timeout_ms))
        except Exception as e:  # noqa: BLE001
            if "intercepts pointer events" in str(e):
                raise  # the engine closes the overlay and retries
    if a == "click":
        await loc.click(timeout=timeout_ms, position=await _own_point(loc, el))
    elif a == "dblclick":
        await loc.dblclick(timeout=timeout_ms)
    elif a == "hover":
        await loc.hover(timeout=timeout_ms)
    elif a == "fill":
        try:
            await loc.fill(str(v), timeout=timeout_ms)
        except Exception as e:  # readonly date pickers etc.
            if "readonly" in str(e).lower() or "not editable" in str(e).lower():
                await loc.evaluate(_SET_VALUE_JS, str(v))
            else:
                raise
    elif a == "set_value":
        return await loc.evaluate(_SET_VALUE_JS, str(v))
    elif a == "type":
        await loc.click(timeout=timeout_ms)
        await loc.press_sequentially(str(v), delay=30)
    elif a == "press":
        await loc.press(str(v), timeout=timeout_ms)
    elif a == "select":
        if el and el.get("tag") == "select":
            opts = el.get("options") or []
            m = next((o for o in opts if o["label"] == v or o["value"] == v), None)
            if m:
                await loc.select_option(value=m["value"], timeout=timeout_ms)
            else:
                await loc.select_option(label=str(v), timeout=timeout_ms)
        else:
            await _select_custom(page, loc, str(v), timeout_ms)
    elif a == "check":
        await loc.check(timeout=timeout_ms)
    elif a == "uncheck":
        await loc.uncheck(timeout=timeout_ms)
    elif a == "upload":
        paths = [files["resolve_upload"](x) for x in (v if isinstance(v, list) else [v])]
        await loc.set_input_files(paths, timeout=timeout_ms)
    elif a == "download":
        async with page.expect_download(timeout=max(timeout_ms, 30000)) as dl_info:
            await loc.click(timeout=timeout_ms)
        dl = await dl_info.value
        dest: Path = files["download_dir"]
        dest.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^\w.\- 一-鿿]", "_", dl.suggested_filename or "download")
        target = dest / name
        await dl.save_as(str(target))
        return {"file": name, "bytes": target.stat().st_size}
    elif a == "scroll":
        await loc.scroll_into_view_if_needed(timeout=timeout_ms)
    elif a == "extract_text":
        return (await loc.inner_text(timeout=timeout_ms)).strip()
    elif a == "extract_table":
        return _rows_to_records(await loc.evaluate(_TABLE_JS))
    elif a == "extract_list":
        return await extract_list(page, loc, v)
    else:
        raise StepError(f"unsupported action {a}")
    return None


async def page_action(page, step: dict, *, timeout_ms: int) -> Any:
    """Actions that need no element."""
    a, v = step["action"], step.get("value")
    if a == "goto":
        await page.goto(str(v), wait_until="domcontentloaded", timeout=max(timeout_ms, 30000))
    elif a == "back":
        await page.go_back(wait_until="domcontentloaded")
    elif a == "reload":
        await page.reload(wait_until="domcontentloaded")
    elif a == "wait":
        await page.wait_for_timeout(min(int(v or 500), 60000))
    elif a == "press":
        await page.keyboard.press(str(v))
    elif a == "scroll":
        await page.mouse.wheel(0, int(v or 800))
    elif a == "assert_text":
        await page.get_by_text(str(v)).first.wait_for(timeout=timeout_ms)
    elif a == "wait_for":
        await page.get_by_text(str(v)).first.wait_for(timeout=max(timeout_ms, 15000))
    elif a == "scroll_until":
        target = page.get_by_text(str(v)).first
        for _ in range(60):
            if await target.count() and await target.is_visible():
                await target.scroll_into_view_if_needed()
                return None
            await page.mouse.wheel(0, 600)
            await page.wait_for_timeout(150)
        raise StepError(f"text {v!r} not found after scrolling")
    elif a == "extract_text":
        return (await page.inner_text("body"))[:20000]
    elif a == "extract_list":
        return await extract_list(page, None, v)
    elif a == "extract_table":
        h = await page.evaluate_handle(_BIGGEST_TABLE_JS)
        el = h.as_element()
        if el is None:
            raise StepError("no table on this page; use extract_list for card/list layouts")
        return _rows_to_records(await el.evaluate(_TABLE_JS))
    else:
        raise StepError(f"action {a} needs an element")
    return None


_ACTION_ROLES = {
    "fill": ("textbox", "searchbox", "combobox", "spinbutton"), "type": ("textbox", "searchbox", "combobox", "spinbutton"),
    "set_value": ("textbox", "searchbox", "combobox", "spinbutton", "slider"),
    "select": ("combobox", "listbox"), "check": ("checkbox", "radio", "switch"), "uncheck": ("checkbox", "switch"),
    "upload": ("button", "textbox"), "extract_table": ("output",),
}


def find_by_text(kb: dict[str, Any], query: str, prefer: list[str] | None = None, action: str | None = None) -> str | None:
    """Free-text target ('登录', 'search box') -> element id; prefers currently visible ids.

    Exact and containing matches win. Mere similarity only counts for longer labels (>= 4 characters, ratio >= 0.8):
    two short labels that share a character ("提交" / "提示", "确认" / "确定") are different buttons, and clicking the
    wrong one is worse than reporting that the target was not found. Among equally good matches the element whose
    role suits the action wins."""
    q = query.lower().strip()
    if not q:
        return None
    prefer_set = set(prefer or [])
    best, score = None, 0.0
    for eid, el in kb["elements"].items():
        hay = [h for h in ((el.get(k) or "").lower().strip() for k in
                           ("name", "label", "placeholder", "text", "html_name", "html_id")) if h]
        if not hay:
            continue
        n = (el.get("name") or "").lower().strip()
        if any(q == h for h in hay):
            s = 2.0
        elif len(q) >= 2 and any(q in h for h in hay):
            s = 1.2 + 0.3 * max(len(q) / len(h) for h in hay if q in h)   # the tighter the containment the better
        elif len(n) >= 2 and n in q and len(n) >= len(q) / 2:
            s = 1.0                                                        # "search box" -> element named "search"
        else:
            r = max(difflib.SequenceMatcher(None, q, h).ratio() for h in hay)
            s = r if (len(q) >= 4 and r >= 0.8) else 0.0
        if s and eid in prefer_set:
            s += 0.4
        if s and el.get("role") in _ACTION_ROLES.get(action or "", ()):
            s += 0.25   # "fill Name": the text box called Name, not a label or button with the same text
        if s > score:
            best, score = eid, s
    return best if score >= 0.8 else None
