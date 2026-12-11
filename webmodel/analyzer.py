"""Page analysis: live extraction, element registration and UI-state exploration.

KB layout (JSON):
{
  "page_id": "127.0.0.1_8765/shop/order.html", "url": ..., "final_url": ..., "title": ...,
  "elements": {"e1": {...info..., "locators": [spec, ...], "frame": [...]}, ...},
  "states": [
     {"id": "S0", "desc": "initial page", "elements": ["e1", ...]},
     {"id": "S1", "desc": "...", "from": "S0", "trigger": {"element": "e7", "action": "click"}, "elements": [...]},
     {"id": "SD", "desc": "discovered at runtime (dynamic content)", "elements": [...]}
  ],
  "navigations": [{"from": "S0", "element": "e3", "to_url": "..."}]
}
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import os
import re
import sys
import time as _time
from collections import Counter
from pathlib import Path
from typing import Any

from playwright.async_api import Frame, Page, async_playwright

from . import locators as L

_JS = (Path(__file__).parent / "extract.js").read_text(encoding="utf-8")
MAX_ELEMENTS = int(os.environ.get("WM_MAX_ELEMENTS", "400"))

DANGEROUS = re.compile(
    r"(删除|刪除|delete|remove|支付|付款|\bpay\b|购买|購買|\bbuy\b|purchase|提交|submit|确认|確認|confirm|"
    r"logout|log out|退出|登出|sign out|发送|發送|\bsend\b|下单|下單|\border\b|注销|註銷|reset|重置|退款|refund)",
    re.I,
)

_FRAME_CSS_JS = """(el) => {
  const p = [];
  let c = el;
  while (c && c.nodeType === 1 && p.length < 6) {
    let s = c.tagName.toLowerCase();
    if (c.id) { p.unshift('#' + CSS.escape(c.id)); break; }
    if (c.getAttribute('name')) { p.unshift(s + '[name="' + c.getAttribute('name') + '"]'); break; }
    const par = c.parentElement;
    if (par) { const same = [...par.children].filter(x => x.tagName === c.tagName);
      if (same.length > 1) s += ':nth-of-type(' + (same.indexOf(c) + 1) + ')'; }
    p.unshift(s); c = par;
  }
  return p.join(' > ');
}"""


def browser_candidates(env=None, platform: str | None = None) -> list[str]:
    """Installed Chromium-family browsers to try, best first. WM_CHROME (a full path) always wins.
    Windows: Google Chrome, then Microsoft Edge (part of Windows 10/11, so nothing has to be downloaded)."""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    out = [env.get("WM_CHROME")]
    if platform == "win32":
        import ntpath
        for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if env.get(var):
                out.append(ntpath.join(env[var], "Google", "Chrome", "Application", "chrome.exe"))
        for var in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
            if env.get(var):
                out.append(ntpath.join(env[var], "Microsoft", "Edge", "Application", "msedge.exe"))
    else:
        out += ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Chromium.app/Contents/MacOS/Chromium"]
    return [p for p in out if p]


def chrome_path(env=None) -> str | None:
    env = os.environ if env is None else env
    if env.get("WM_USE_BUNDLED"):
        return None
    for p in browser_candidates(env):
        if os.path.exists(p):
            return p
    return None


async def launch(pw, headless: bool = True, proxy: str | None = None):
    exe = chrome_path()
    kw: dict[str, Any] = {"headless": headless}
    if exe:
        kw["executable_path"] = exe
    if proxy:
        # "<-loopback>": also send localhost/127.0.0.1 through the proxy, so nothing bypasses the guard
        kw["proxy"] = {"server": proxy, "bypass": "<-loopback>"}
    return await pw.chromium.launch(**kw)


_STABLE_JS = """([quiet, max]) => new Promise(resolve => {
  let last = performance.now(); const start = last;
  const obs = new MutationObserver(() => { last = performance.now(); });
  obs.observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
  const tick = () => {
    const now = performance.now();
    if (now - last >= quiet || now - start >= max) { obs.disconnect(); resolve(now - start); }
    else setTimeout(tick, 50);
  };
  setTimeout(tick, 50);
})"""


# Runs in every page before the page's own scripts (context.add_init_script). Front-end frameworks bind clicks with
# addEventListener on plain elements: uni-app / Taro views, Vue and Svelte handlers. Such an element has no onclick
# attribute, no role and, on mobile sites, no pointer cursor, so nothing in the DOM says "this can be clicked".
# The hook remembers which elements were given a click listener; extract.js asks it. It changes nothing for the
# page: the original function is called through a Proxy with the same arguments.
CLICK_HOOK_JS = """(() => {
  if (window.__wmHasClick) return;
  const marked = new WeakSet();
  const orig = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = new Proxy(orig, {
    apply(target, self, args) {
      try { if (self && self.nodeType === 1 && (args[0] === 'click' || args[0] === 'tap')) marked.add(self); } catch (e) {}
      return Reflect.apply(target, self, args);
    }
  });
  Object.defineProperty(window, '__wmHasClick', {value: (el) => marked.has(el), enumerable: false});
})()"""


async def prepare_context(ctx) -> None:
    """What every browser context needs before its first page loads."""
    await ctx.add_init_script(CLICK_HOOK_JS)


_HAS_CONTROLS_JS = """() => !!document.querySelector(
  'a[href],button,input:not([type=hidden]),select,textarea,[role=button],[role=link],[onclick],uni-button,taro-button-core')"""


async def settle_rendered(page: Page, net_ms: int = 6000, render_ms: int = 3000) -> None:
    """For a page that shows nothing to act on yet: single-page apps draw a loading indicator, fetch their data and
    only then render. Wait for the network to go quiet, then a little longer for a control to appear; both waits
    are bounded, so a page that really has no controls costs a few seconds once."""

    async def quiet():  # the page had its chance: network idle, plus time to draw
        try:
            await page.wait_for_load_state("networkidle", timeout=net_ms)
        except Exception:
            pass
        await asyncio.sleep(render_ms / 1000)

    async def controls():  # the usual way out: a control shows up
        # polled from here: wait_for_function evaluates its text inside the page, which a strict CSP forbids
        while True:
            try:
                if await page.evaluate(_HAS_CONTROLS_JS):
                    return
            except Exception:
                pass
            await asyncio.sleep(0.2)

    tasks = [asyncio.ensure_future(quiet()), asyncio.ensure_future(controls())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    await settle(page, 250, 2000)


async def settle(page: Page, quiet_ms: int = 250, max_ms: int = 3000):
    """Wait until the DOM stops changing for quiet_ms (bounded by max_ms).
    Network-idle is not used: long-polling / websocket pages never become idle."""
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=max_ms)
    except Exception:
        pass
    try:
        await page.evaluate(_STABLE_JS, [quiet_ms, max_ms])
    except Exception:
        await page.wait_for_timeout(200)  # navigation in progress


# Query parameters that select *which page* is shown in older systems (main.do?method=list, index.php?r=order/list).
# Only these are kept, and only with identifier-like values: ids, search terms and tokens never enter a page id.
_ROUTE_KEYS = {"method", "action", "act", "do", "r", "route", "m", "c", "a", "mod", "module", "controller", "ctl",
               "view", "tab", "cmd", "op", "func", "function", "page", "p", "menu"}
_ROUTE_VAL = re.compile(r"^[A-Za-z_][\w./:-]{0,59}$")


def _route_query(query: str | None) -> str:
    if not query:
        return ""
    keep = []
    for pair in query.lstrip("?").split("&"):
        k, _, v = pair.partition("=")
        if k.lower() in _ROUTE_KEYS and _ROUTE_VAL.match(v) and not re.fullmatch(r"[0-9a-f-]{16,}", v, re.I):
            keep.append((k, v))
    return "&".join(f"{k}={v}" for k, v in sorted(keep))


def page_id_for(url: str) -> str:
    """Stable key for 'the same page': host + path, numeric/uuid segments generalised, SPA hash routes kept."""
    m = re.match(r"^\w+://([^/?#]+)([^?#]*)(\?[^#]*)?(#.*)?$", url)
    if not m:
        return re.sub(r"[^\w.-]+", "_", url)[:100]
    host, path, query, frag = m.groups()
    segs = [re.sub(r"^(\d+|[0-9a-f-]{16,})$", "{id}", s, flags=re.I) for s in path.split("/") if s]
    key = host + "/" + "/".join(segs)
    route = _route_query(query)
    if route:
        key += "?" + route
    if frag and frag.startswith("#/"):
        key += "#" + re.sub(r"/\d+", "/{id}", frag[1:].split("?")[0])
    return key.rstrip("/") or host


async def _frame_chain(frame: Frame) -> list[str]:
    chain = []
    f = frame
    while f.parent_frame is not None:
        h = await f.frame_element()
        chain.insert(0, await h.evaluate(_FRAME_CSS_JS))
        f = f.parent_frame
    return chain


async def extract_page(page: Page, max_elements: int = MAX_ELEMENTS, known: set | dict | None = None,
                       budget_s: float | None = None) -> list[dict[str, Any]]:
    """Extract the elements of every frame on the live page and verify their locators.

    Verification costs several browser round trips per element, which on a page with hundreds of links used to take
    a minute for every step (seen on real sites). So: elements whose signature is already in `known` (the page
    store's signature index) keep their stored locators and are not verified again - a stale one is caught when it is
    used, by the normal repair path - and new elements are verified concurrently. With `budget_s`, verification
    stops after that many seconds: form controls and buttons go first, what is left keeps only the css locators proven
    inside the page and is marked `partial` so a later visit completes it."""
    result, todo = [], []
    for fi, frame in enumerate(page.frames):
        try:
            data = await frame.evaluate(_JS, f"f{fi}_")
        except Exception:
            continue
        try:
            chain = await _frame_chain(frame) if frame != page.main_frame else []
        except Exception:
            continue
        for el in data["elements"][: max(0, max_elements - len(result))]:
            el["frame"] = chain
            el["locators"] = []
            result.append(el)
            todo.append((frame, el))
    if known:
        sigs = signatures(result)
        todo = [(f, el) for (f, el), sig in zip(todo, sigs) if repr(sig) not in known]
    sem = asyncio.Semaphore(12)
    deadline = (_time.monotonic() + budget_s) if budget_s else None

    def rank(item):  # what an agent is most likely to act on first
        el = item[1]
        if el.get("tag") in ("input", "select", "textarea", "button") or el.get("role") in ("button", "combobox", "checkbox", "radio", "tab"):
            return 0
        return 1 if (el.get("box") or [0, 0])[1] < 1000 else 2

    async def one(frame, el):
        async with sem:
            late = deadline is not None and _time.monotonic() > deadline
            try:
                el["locators"] = await L.verify(frame, el, quick=late)
            except Exception:
                el["locators"] = []
            if late:
                el["partial"] = True
    if todo:
        await asyncio.gather(*(one(f, el) for f, el in sorted(todo, key=rank)))
    for el in result:
        el.pop("fast", None)
    return result


def _sig(el: dict[str, Any], dup: bool) -> tuple:
    name = el.get("name") or ""
    weak = dup or not (name or el.get("html_id") or el.get("html_name"))
    return (tuple(el.get("frame") or []), el["role"], name, el["tag"],
            el.get("html_id") or "", el.get("html_name") or "",
            (el.get("row_key") or el.get("css", "")) if weak else "")


def signatures(els: list[dict[str, Any]]) -> list[tuple]:
    """Signatures; elements sharing role+name (e.g. many '查看' links) are told apart by CSS path."""
    cnt = Counter((tuple(e.get("frame") or []), e["role"], e.get("name") or "") for e in els)
    return [_sig(e, cnt[(tuple(e.get("frame") or []), e["role"], e.get("name") or "")] > 1) for e in els]


def _strip(el: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in el.items() if k not in ("wm_id", "in_shadow") and v not in (None, False, "", [])}
    out["locators"] = el.get("locators", [])
    return out


def new_kb(url: str, final_url: str, title: str) -> dict[str, Any]:
    return {"page_id": page_id_for(final_url), "url": url, "final_url": final_url, "title": title,
            "analyzed_at": _dt.datetime.now().isoformat(timespec="seconds"),
            "elements": {}, "states": [{"id": "S0", "desc": "initial page", "url": final_url, "elements": []}],
            "navigations": [], "_sigs": {}}


def register(kb: dict[str, Any], live: list[dict[str, Any]], state_id: str = "S0", desc: str | None = None,
             refresh: bool = True) -> tuple[list[str], list[str]]:
    """Map live elements to KB ids (adding unknown ones to state_id).
    Returns (ids of all live elements in order, ids newly added)."""
    sigs = kb.setdefault("_sigs", {})
    st = next((s for s in kb["states"] if s["id"] == state_id), None)
    if st is None:
        st = {"id": state_id, "desc": desc or state_id, "elements": []}
        kb["states"].append(st)
    ids, added = [], []
    for el, sig in zip(live, signatures(live)):
        key = repr(sig)
        eid = sigs.get(key)
        if eid is None:
            eid = f"e{len(kb['elements']) + 1}"
            while eid in kb["elements"]:
                eid = f"e{int(eid[1:]) + 1}"
            sigs[key] = eid
            kb["elements"][eid] = _strip(el)
            if state_id == "SD":
                kb["elements"][eid]["last_seen"] = int(_time.time())
            st["elements"].append(eid)
            added.append(eid)
        elif refresh:
            old = kb["elements"][eid]
            if state_id == "SD":
                old["last_seen"] = int(_time.time())
            # refresh volatile fields, keep healed/promoted locator order if still valid
            for k in ("value", "checked", "text", "options", "disabled", "expanded", "box", "context", "dialog",
                      "form_submit", "partial"):
                if k in el:
                    old[k] = el[k]
                elif k != "partial" or el.get("locators"):
                    old.pop(k, None)
            if el.get("locators") and not old.get("healed"):
                known = [s for s in old.get("locators", []) if s in el["locators"]]
                old["locators"] = known + [s for s in el["locators"] if s not in known]
        ids.append(eid)
    return ids, added


def prune_dynamic(kb: dict[str, Any], keep: int = 300, protect: set[str] | None = None) -> int:
    """Runtime-discovered (dynamic) elements are bounded: keep the most recently seen ones."""
    sd = next((s for s in kb["states"] if s["id"] == "SD"), None)
    if not sd or len(sd["elements"]) <= keep:
        return 0
    protect = protect or set()
    order = sorted(sd["elements"], key=lambda e: kb["elements"].get(e, {}).get("last_seen", 0), reverse=True)
    drop = [e for e in order[keep:] if e not in protect]
    sigs = kb.get("_sigs", {})
    dropset = set(drop)
    for k in [k for k, v in sigs.items() if v in dropset]:
        del sigs[k]
    for e in drop:
        kb["elements"].pop(e, None)
    sd["elements"] = [e for e in sd["elements"] if e not in dropset]
    return len(drop)


def is_trigger(el: dict[str, Any]) -> bool:
    if el.get("disabled"):
        return False
    label = " ".join(filter(None, [el.get("name"), el.get("text")]))
    opener = el.get("expanded") == "false" or bool(el.get("haspopup"))
    if DANGEROUS.search(label or "") and not opener:  # "申请退款" that only opens a dialog is fine
        return False
    if el["role"] == "link":
        href = (el.get("href") or "").strip()
        return href.startswith("#") or href.startswith("javascript") or href == ""
    if el.get("expanded") == "false" or el.get("haspopup"):
        return True
    if el["role"] in ("tab", "generic-clickable", "menuitem"):
        return True
    if el["role"] == "combobox" and el["tag"] not in ("select", "input"):
        return True
    if el["role"] == "button":
        if el.get("type") in ("submit", "reset", "file"):
            return False
        if el["tag"] == "button" and el.get("in_form") and el.get("type") in (None, "", "submit"):
            return False
        return True
    return False


async def explore(context, url: str, kb: dict[str, Any], max_triggers: int = 20, log=print):
    """Click safe triggers of S0 (each on a fresh load) and record the UI states they reveal."""
    base = kb["final_url"]
    triggers = [eid for eid in kb["states"][0]["elements"]
                if is_trigger(kb["elements"][eid]) and kb["elements"][eid].get("locators")][:max_triggers]
    log(f"exploring {len(triggers)} candidate triggers ...")
    page = await context.new_page()
    page.on("dialog", lambda d: asyncio.ensure_future(d.dismiss()))

    async def no_writes(route, request):
        # exploring must never change server data: abort every non-GET document/xhr/fetch request
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.resource_type in ("document", "xhr", "fetch", "other"):
            blocked.append(f"{request.method} {request.url[:120]}")
            return await route.abort("blockedbyclient")
        return await route.fallback()

    blocked: list[str] = []
    await page.route("**/*", no_writes)
    try:
        for eid in triggers:
            el = kb["elements"][eid]
            try:
                await page.goto(url, wait_until="domcontentloaded")
                await settle(page, 200)
                await L.build(L.frame_root(page, el.get("frame")), el["locators"][0]).click(timeout=3000)
                await settle(page)
            except Exception as e:  # noqa: BLE001
                log(f"  - {eid} click failed: {str(e).splitlines()[0][:80]}")
                continue
            if page.url.split("#")[0] != base.split("#")[0]:
                kb["navigations"].append({"from": "S0", "element": eid, "to_url": page.url})
                log(f"  - {eid} navigates to {page.url}")
                continue
            live = await extract_page(page)
            sid = f"S{len(kb['states'])}"
            _, added = register(kb, live, sid, refresh=False)
            st = kb["states"][-1]
            if not added:
                kb["states"].pop()
                continue
            st.update({"from": "S0", "trigger": {"element": eid, "action": "click"},
                       "desc": f'after click {eid} {el["role"]} "{el.get("name", "")}"'})
            log(f"  + {sid}: click {eid} \"{el.get('name', '')}\" reveals {len(added)} new elements")
    finally:
        if blocked:
            kb.setdefault("explore_blocked_writes", []).extend(blocked[:20])
            log(f"  (blocked {len(blocked)} write requests while exploring)")
        await page.close()


async def analyze_in_context(ctx, url: str, *, explore_states: bool = True, max_triggers: int = 20,
                             existing: dict | None = None, log=print) -> dict[str, Any]:
    """Analyse url inside an existing (guarded, possibly logged-in) browser context."""
    page = await ctx.new_page()
    page.on("dialog", lambda d: asyncio.ensure_future(d.dismiss()))
    try:
        await page.goto(url, wait_until="domcontentloaded")
        await settle(page)
        live = await extract_page(page)
        kb = existing or new_kb(url, page.url, await page.title())
        kb["url"], kb["final_url"], kb["title"] = url, page.url, await page.title()
        kb["analyzed_at"] = _dt.datetime.now().isoformat(timespec="seconds")
        register(kb, live, "S0")
        log(f"[S0] {len(live)} interactive elements on {page.url}")
    finally:
        await page.close()
    if explore_states:
        await explore(ctx, url, kb, max_triggers, log)
    return kb


async def analyze_in_browser(browser, url: str, *, explore_states: bool = True, max_triggers: int = 20,
                             storage_state: str | None = None, existing: dict | None = None, log=print,
                             guard: bool = False) -> dict[str, Any]:
    ctx = await browser.new_context(storage_state=storage_state, viewport={"width": 1366, "height": 900})
    await prepare_context(ctx)
    try:
        if guard:
            from .security import install_guard
            await install_guard(ctx)
        return await analyze_in_context(ctx, url, explore_states=explore_states, max_triggers=max_triggers,
                                        existing=existing, log=log)
    finally:
        await ctx.close()


async def analyze(url: str, *, explore: bool = True, max_triggers: int = 20, headless: bool = True,
                  storage_state: str | None = None, log=print) -> dict[str, Any]:
    """Standalone: launch a browser, analyse one URL, close."""
    async with async_playwright() as pw:
        browser = await launch(pw, headless)
        try:
            return await analyze_in_browser(browser, url, explore_states=explore, max_triggers=max_triggers,
                                            storage_state=storage_state, log=log)
        finally:
            await browser.close()
