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
import weakref
from collections import Counter
from pathlib import Path
from typing import Any

from playwright.async_api import Frame, Page, async_playwright

from . import locators as L

_JS = (Path(__file__).parent / "extract.js").read_text(encoding="utf-8")
MAX_ELEMENTS = int(os.environ.get("WM_MAX_ELEMENTS", "400"))

DANGEROUS = re.compile(
    r"(删除|刪除|delete|remove|支付|付款|\bpay\b|购买|購買|\bbuy\b|purchase|提交|submit|确认|確認|confirm|"
    r"logout|log out|退出|登出|sign out|发送|發送|\bsend\b|下单|下單|\border\b|注销|註銷|reset|重置|退款|refund|"
    r"验证码|驗證碼|verification code|\bsms\b|同意|agree|授权|授權|authorize)",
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


_STABLE_JS = """([quiet, max, fast]) => new Promise(resolve => {
  const start = performance.now();
  const act = window.__wmActivity;
  if (fast && typeof act === 'function') {
    // The page hook knows when the DOM last changed and how many requests are in flight. A page where nothing has
    // happened for a second and nothing starts within `fast` ms is done; one that is doing something gets the
    // full quiet period after its last change, and is not done while a request is still out.
    const a0 = act();
    let need = (a0.busy || a0.idle < 1000) ? quiet : fast;
    const tick = () => {
      const now = performance.now(), a = act(), el = now - start;
      if (a.busy || a.idle < el) need = quiet;
      if ((el >= fast && !a.busy && a.idle >= need) || el >= max) resolve(el);
      else setTimeout(tick, 15);
    };
    return setTimeout(tick, Math.min(fast, 15));
  }
  let last = start;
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
PAGE_HOOK_JS = """(() => {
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

  // When did this page last do something? settle() asks, so that a page at rest costs a few tens of milliseconds
  // per step instead of a fixed wait. DOM changes and fetch / XMLHttpRequest calls count; a request that has been
  // out for more than 5 s is a long poll and no longer counts as "busy".
  let last = performance.now();
  const out = new Map();
  let seq = 0;
  const bump = () => { last = performance.now(); };
  const begin = () => { const id = ++seq; out.set(id, performance.now()); bump(); return () => { out.delete(id); bump(); }; };
  try { new MutationObserver(bump).observe(document, {subtree: true, childList: true, attributes: true, characterData: true}); } catch (e) {}
  if (typeof window.fetch === 'function') {
    window.fetch = new Proxy(window.fetch, {
      apply(target, self, args) {
        const end = begin();
        const p = Reflect.apply(target, self, args);
        try { p.then(end, end); } catch (e) { end(); }
        return p;
      }
    });
  }
  if (window.XMLHttpRequest) {
    XMLHttpRequest.prototype.send = new Proxy(XMLHttpRequest.prototype.send, {
      apply(target, self, args) {
        try { self.addEventListener('loadend', begin(), {once: true}); } catch (e) {}
        return Reflect.apply(target, self, args);
      }
    });
  }
  Object.defineProperty(window, '__wmActivity', {enumerable: false, value: () => {
    const now = performance.now();
    let busy = 0;
    for (const t of out.values()) if (now - t < 5000) busy++;
    return {idle: now - last, busy};
  }});
})()"""


def tolerate_late_events(browser) -> bool:
    """Keep a late browser event from failing an unrelated call.

    The driver disposes the request and response objects of a tab when the tab closes or navigates. An event that was
    already on its way and names such an object can then not be delivered. The driver's answer to any event it cannot
    deliver is to raise that error from the *next call anyone makes*, whatever the call is: an agent's step failed
    because an exploration tab had just been redirected. Such an event concerns an object nobody holds any more, so it
    is dropped here; every other listener error is passed on as before. Returns False if the driver has no such hook."""
    try:
        conn = browser._impl_obj._connection
        passed_on = conn._on_event_listener_error
    except AttributeError:
        return False

    def on_error(error: BaseException) -> None:
        if "was not bound in the connection" in str(error):
            return
        passed_on(error)

    conn._on_event_listener_error = on_error
    return True


async def prepare_context(ctx) -> None:
    """What every browser context needs before its first page loads."""
    await ctx.add_init_script(PAGE_HOOK_JS)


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


async def settle(page: Page, quiet_ms: int = 250, max_ms: int = 3000, fast_ms: int = 0):
    """Wait until the DOM stops changing for quiet_ms (bounded by max_ms).
    fast_ms > 0: a page that has been at rest (no DOM change, no request in flight) is done after fast_ms.
    Playwright's network-idle is not used: long-polling / websocket pages never become idle."""
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=max_ms)
    except Exception:
        pass
    try:
        await page.evaluate(_STABLE_JS, [quiet_ms, max_ms, fast_ms])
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


# What the page looks like "structurally": which elements are shown and with which classes. Used while exploring to
# tell whether the page is back where it started (so the next trigger can be tried without loading the page again).
_SHAPE_JS = """() => {
  let h = 0, n = 0;
  for (const el of document.body ? document.body.querySelectorAll('*') : []) {
    if (el.offsetParent === null && el.tagName !== 'BODY') continue;
    const c = typeof el.className === 'string' ? el.className : '';
    const s = el.tagName + '.' + c + (el.getAttribute('aria-expanded') || '') + (el.getAttribute('aria-selected') || '');
    for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
    n++;
  }
  return n + ':' + h + ':' + location.href.split('#')[0];
}"""


def _trigger_kind(el: dict[str, Any]) -> tuple:
    """Triggers that differ only by a number or by the row they sit in do the same thing: the "查看" button of every
    table row, "Open 1" ... "Open 190". One of each kind is enough to learn what they reveal."""
    return (el.get("role"), re.sub(r"\d+", "#", str(el.get("name") or el.get("text") or ""))[:60])


# Tabs the service opens for its own work (exploring) inside a browser context that belongs to an agent's session.
# The session must not mistake them for the agent's page: their requests, dialogs and navigations are not the agent's.
_aux_pages: "weakref.WeakSet[Any]" = weakref.WeakSet()
_aux_pending: dict[int, int] = {}


async def aux_page(context):
    """Open a tab for the service's own use in `context`."""
    k = id(context)
    _aux_pending[k] = _aux_pending.get(k, 0) + 1        # the context's "page" event fires before new_page() returns
    try:
        page = await context.new_page()
    finally:
        _aux_pending[k] -= 1
        if not _aux_pending[k]:
            del _aux_pending[k]
    _aux_pages.add(page)
    return page


def is_aux(page, context=None) -> bool:
    """True for a tab opened with aux_page() (context: also while such a tab is being created in it)."""
    try:
        if page in _aux_pages:
            return True
        if context is not None and _aux_pending.get(id(context)):
            _aux_pages.add(page)
            return True
    except TypeError:
        pass
    return False


def untried_triggers(kb: dict[str, Any]) -> list[str]:
    """Elements of the page's first state that can reveal more of it and have not been tried yet
    (one per kind, see _trigger_kind)."""
    els = kb["elements"]
    seen = {_trigger_kind(els[e]) for e in (kb.get("explored_triggers") or []) if e in els}
    out = []
    for eid in kb["states"][0]["elements"]:
        el = els.get(eid)
        if not el or not is_trigger(el) or not el.get("locators"):
            continue
        kind = _trigger_kind(el)
        if kind not in seen:
            seen.add(kind)
            out.append(eid)
    return out


async def explore(context, url: str, kb: dict[str, Any], max_triggers: int = 40, log=print, *,
                  budget_s: float = 60.0, workers: int = 3, busy=None) -> dict[str, Any]:
    """Click the safe triggers of the page's first state and record what each one reveals.

    Fast by construction: several tabs work through the triggers at once; a tab loads the page again only when the
    previous trigger left it somewhere else (after Escape, or a second click on a toggle, the page is usually back);
    a trigger is tried once ever (kb['explored_triggers']), so exploring again after the page changed only looks at
    what is new. Stops starting new triggers after budget_s; the rest stays for the next call.
    busy(): when given and true, no new trigger is started (the agent is in the middle of a step: its work goes first).
    Never changes server data: every non-GET request is aborted."""
    t0 = _time.monotonic()
    queue = untried_triggers(kb)[:max_triggers]
    tried = kb.setdefault("explored_triggers", [])
    stats = {"triggers": len(queue), "tried": 0, "states": 0, "loads": 0, "left": 0, "ms": 0}
    if not queue:
        return stats
    base = kb["final_url"].split("#")[0]
    blocked: list[str] = []
    log(f"exploring {len(queue)} candidate triggers ...")

    async def no_writes(route, request):
        # exploring must never change server data: abort every non-GET document/xhr/fetch request
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.resource_type in ("document", "xhr", "fetch", "other"):
            blocked.append(f"{request.method} {request.url[:120]}")
            return await route.abort("blockedbyclient")
        return await route.fallback()

    async def shape(page) -> str:
        try:
            return await page.evaluate(_SHAPE_JS)
        except Exception:
            return ""

    async def worker():
        page = await aux_page(context)
        page.on("dialog", lambda d: asyncio.ensure_future(d.dismiss()))
        await page.route("**/*", no_writes)
        dirty, home = True, ""
        try:
            while queue and _time.monotonic() - t0 < budget_s:
                if busy is not None and busy():
                    await asyncio.sleep(0.05)
                    continue
                eid = queue.pop(0)
                el = kb["elements"].get(eid)
                if not el:
                    continue
                tried.append(eid)
                stats["tried"] += 1
                loc = L.build(L.frame_root(page, el.get("frame")), el["locators"][0])
                clicked = False
                for _ in (0, 1):
                    fresh = dirty
                    try:
                        if dirty:
                            await page.goto(url, wait_until="domcontentloaded")
                            stats["loads"] += 1
                            await loc.wait_for(state="visible", timeout=3000)   # pages that render late
                            await settle(page, 200, 2500, 60)
                            home, dirty = await shape(page), False
                        await loc.click(timeout=1500 if fresh else 800)
                        clicked = True
                        break
                    except Exception as e:  # noqa: BLE001
                        if fresh:
                            log(f"  - {eid} click failed: {str(e).splitlines()[0][:80]}")
                            break
                        dirty = True        # the page was not where we thought: once more from a fresh load
                if not clicked:
                    dirty = True
                    continue
                await settle(page, 200, 2500, 60)
                if page.url.split("#")[0] != base:
                    kb["navigations"].append({"from": "S0", "element": eid, "to_url": page.url})
                    log(f"  - {eid} navigates to {page.url}")
                    dirty = True
                    continue
                # only what this click revealed is verified here; the elements the page already had are the session's job
                live = await extract_page(page, known=set(kb.get("_sigs", {})), budget_s=4)
                sid = f"S{len(kb['states'])}"
                _, added = register(kb, live, sid, refresh=False)       # no await between here and the update below
                st = kb["states"][-1]
                if not added:
                    kb["states"].pop()
                else:
                    st.update({"from": "S0", "trigger": {"element": eid, "action": "click"},
                               "desc": f'after click {eid} {el["role"]} "{el.get("name", "")}"'})
                    stats["states"] += 1
                    log(f"  + {sid}: click {eid} \"{el.get('name', '')}\" reveals {len(added)} new elements")
                # put the page back without loading it again, if that is possible
                if await shape(page) != home:
                    try:
                        await page.keyboard.press("Escape")
                        await settle(page, 120, 1000, 40)
                        if await shape(page) != home and (el.get("expanded") is not None or el["role"] in ("combobox", "generic-clickable")):
                            await loc.click(timeout=600)                # a toggle closes on the second click
                            await settle(page, 120, 1000, 40)
                    except Exception:  # noqa: BLE001
                        pass
                    dirty = await shape(page) != home
        finally:
            try:
                await page.close()
            except Exception:  # noqa: BLE001
                pass

    try:
        await asyncio.gather(*(worker() for _ in range(max(1, min(workers, len(queue))))), return_exceptions=True)
    finally:
        if blocked:
            kb.setdefault("explore_blocked_writes", []).extend(blocked[:20])
            log(f"  (blocked {len(blocked)} write requests while exploring)")
    stats["left"] = len(untried_triggers(kb))
    stats["ms"] = int((_time.monotonic() - t0) * 1000)
    kb["explore"] = {**stats, "at": _time.time()}
    return stats


async def analyze_in_context(ctx, url: str, *, explore_states: bool = True, max_triggers: int = 40,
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
