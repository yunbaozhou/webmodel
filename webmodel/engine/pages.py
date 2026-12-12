"""The page-model store: analysing pages, health checks, versions and rollback."""
from __future__ import annotations

import copy
import hashlib
import time
from pathlib import Path
from urllib.parse import urlsplit

from .. import analyzer as A
from .. import kb as K
from .. import security as S
from ..obs import log


def diff_pages(old: dict, new: dict) -> dict:
    def names(kb):
        ids = set()
        for st in kb["states"]:
            if st["id"] != "SD":
                ids |= set(st["elements"])
        return {(kb["elements"][e]["role"], kb["elements"][e].get("name")) for e in ids if e in kb["elements"]}
    a, b = names(old), names(new)
    return {"added": [f"{r} {n}" for r, n in sorted(b - a, key=str)][:50],
            "removed": [f"{r} {n}" for r, n in sorted(a - b, key=str)][:50]}


def _host(url: str | None) -> str:
    """'host' or 'host:port' of an address, the way page ids start."""
    u = urlsplit(url or "")
    return (u.hostname or "") + (f":{u.port}" if u.port else "")


class PagesMixin:
    """The page-model store: analysing pages, health checks, versions and rollback."""

    def page_shot_path(self, tenant: str, page_id: str) -> Path:
        return self.s.data / "page_shots" / tenant / (hashlib.sha1(page_id.encode()).hexdigest() + ".jpg")

    async def _page_shot(self, tenant: str, kb: dict, page) -> None:
        """Full-page picture of a modelled page; the console draws the element boxes of the model on it."""
        try:
            path = self.page_shot_path(tenant, kb["page_id"])
            path.parent.mkdir(parents=True, exist_ok=True)
            size = await page.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
            vp = page.viewport_size or {"width": 1366, "height": 900}
            full = int(size[1]) <= 6000  # very long pages (endless lists): picture of the first screen only
            await page.screenshot(path=str(path), type="jpeg", quality=55, timeout=8000, full_page=full)
            kb["shot"] = {"w": max(int(size[0]), vp["width"]) if full else vp["width"],
                          "h": max(int(size[1]), vp["height"]) if full else vp["height"], "at": int(time.time())}
        except Exception:
            pass

    async def analyze_page(self, p: S.Principal, url: str, explore: bool = True, max_triggers: int = 20,
                           login_state: str | None = None) -> dict:
        p.require("operator")
        S.check_url(url)
        ctx, _ = await self._new_context(p, login_state)
        try:
            pid = A.page_id_for(url)
            old = self._kb_get(p.tenant, pid)
            before = copy.deepcopy(old) if old else None
            kb = await A.analyze_in_context(ctx, url, explore_states=explore, max_triggers=max_triggers,
                                            existing=copy.deepcopy(old) if old else None,
                                            log=lambda *a: log(" ".join(map(str, a))))
            try:  # refresh the picture the console overlays the model on
                pg = await ctx.new_page()
                await pg.goto(url, wait_until="domcontentloaded", timeout=30000)
                await A.settle(pg, 200, 2500)
                await self._page_shot(p.tenant, kb, pg)
            except Exception:
                pass
        finally:
            await ctx.close()
        kb["explored"] = explore
        self._kb_put(p.tenant, kb, "analyze", snapshot=True)
        diff = diff_pages(before, kb) if before else None
        if diff and (diff["added"] or diff["removed"]):
            self.db.add_change(p.tenant, kb["page_id"], diff)
            self.notifier.notify("page_changed", tenant=p.tenant, page_id=kb["page_id"],
                                 added=len(diff["added"]), removed=len(diff["removed"]))
        self._audit(p, "analyze_page", {"url": url, "page_id": kb["page_id"], "diff": diff})
        return {"page_id": kb["page_id"], "version": kb.get("_version"), "elements": len(kb["elements"]),
                "states": len([s for s in kb["states"] if s["elements"]]), "changes": diff,
                "blocked_writes_during_explore": len(kb.get("explore_blocked_writes", [])), "model": K.to_text(kb)}

    async def check_page_health(self, p: S.Principal, url: str, login_state: str | None = None) -> dict:
        """Monitor: compare the live page with the stored model without changing it."""
        S.check_url(url)
        pid = A.page_id_for(url)
        old = self._kb_get(p.tenant, pid)
        ctx, _ = await self._new_context(p, login_state)
        try:
            fresh = await A.analyze_in_context(ctx, url, explore_states=False, log=lambda *a: None)
        finally:
            await ctx.close()
        if not old:
            self._kb_put(p.tenant, fresh, "monitor baseline", snapshot=True)
            return {"page_id": pid, "baseline": True}
        live_names = {(e["role"], e.get("name")) for e in fresh["elements"].values()}
        missing = [{"element": k, "role": e["role"], "name": e.get("name")} for k, e in old["elements"].items()
                   if k in old["states"][0]["elements"] and (e["role"], e.get("name")) not in live_names]
        res = {"page_id": pid, "missing_from_live": missing[:50], "live_elements": len(fresh["elements"])}
        if missing:
            self.db.add_change(p.tenant, pid, {"monitor": True, "removed": [m["name"] for m in missing][:50], "added": []})
            self.notifier.notify("page_changed", tenant=p.tenant, page_id=pid, removed=len(missing))
        return res

    def list_pages(self, p: S.Principal, site: str | None = None, q: str | None = None) -> list[dict]:
        """Page models: the pages your own work (and your agents') had open; an admin sees all of the tenant."""
        rows = self.db.list_pages(p.tenant, self._labels(p))
        if site:
            rows = [r for r in rows if r["site"] == site]
        if q:
            ql = q.lower()
            rows = [r for r in rows if ql in r["page_id"].lower() or ql in (r.get("title") or "").lower()]
        return rows

    def site_index(self, p: S.Principal) -> list[dict]:
        """The sites the caller's data is about, with how much there is of each (for the console's site switch)."""
        sites: dict[str, dict] = {}
        for r in self.list_pages(p):
            sites.setdefault(r["site"], {"site": r["site"], "pages": 0, "workflows": 0})["pages"] += 1
        for w in self.db.list_workflows(p.tenant):
            host = _host(w.get("start_url"))
            if host:
                sites.setdefault(host, {"site": host, "pages": 0, "workflows": 0})["workflows"] += 1
        return sorted(sites.values(), key=lambda x: (-x["pages"] - x["workflows"], x["site"]))

    def delete_pages(self, p: S.Principal, page_ids: list[str]) -> dict:
        """Forget page models (admin: they are shared). A page is learned and explored again on its next visit;
        workflows keep working, they carry their own copy of the elements they use."""
        p.require("admin")
        done = [pid for pid in list(dict.fromkeys(page_ids or []))[:500] if self.db.delete_page(p.tenant, pid)]
        for pid in done:
            self._kb_cache.pop((p.tenant, pid), None)
        if done:
            self._audit(p, "delete_pages", {"count": len(done), "page_ids": done[:50]})
        return {"deleted": len(done)}

    def page_model(self, p: S.Principal, pid: str) -> str:
        return K.to_text(self._kb(p, pid))

    def find_elements(self, p: S.Principal, pid: str, query: str, limit: int = 8) -> list[dict]:
        import difflib
        kb = self._kb(p, pid)
        q = query.lower()
        scored = []
        for eid, el in kb["elements"].items():
            hay = " ".join(str(el.get(k) or "") for k in ("name", "label", "placeholder", "role", "html_name", "text")).lower()
            sc = difflib.SequenceMatcher(None, q, (el.get("name") or "").lower()).ratio() + (1.0 if q in hay else 0)
            scored.append((sc, eid, el))
        scored.sort(key=lambda x: -x[0])
        return [{"element": eid, "role": el["role"], "name": el.get("name"), "score": round(sc, 2),
                 "requires_clicks": K.trigger_path(kb, eid)} for sc, eid, el in scored[:limit] if sc > 0.3]

    def get_element(self, p: S.Principal, pid: str, eid: str) -> dict:
        kb = self._kb(p, pid)
        el = kb["elements"].get(eid)
        if not el:
            raise ValueError(f"no element {eid} on {pid}")
        st = K.state_of(kb, eid)
        return {"element": eid, **el, "state": st["id"] if st else None, "requires_clicks": K.trigger_path(kb, eid)}

    def page_versions(self, p: S.Principal, pid: str):
        return self.db.page_versions(p.tenant, pid)

    def rollback_page(self, p: S.Principal, pid: str, version: int) -> dict:
        p.require("admin")
        old = self.db.get_page_version(p.tenant, pid, version)
        if not old:
            raise ValueError("no such version")
        self._kb_put(p.tenant, old, f"rollback to v{version}", snapshot=True)
        self._audit(p, "rollback_page", {"page_id": pid, "to": version})
        return {"page_id": pid, "restored_from": version, "version": old.get("_version")}

    def get_page(self, p: S.Principal, pid: str) -> dict:
        """The stored model of a page as data (elements with their boxes, states, picture size) for the console."""
        kb = self._kb(p, pid)
        has = self.page_shot_path(p.tenant, pid).exists()
        els = {eid: {k: v for k, v in el.items() if k in ("role", "name", "tag", "type", "box", "context", "disabled",
                                                           "dialog", "form_submit", "healed", "options", "locators")}
               for eid, el in kb["elements"].items()}
        for el in els.values():
            el["locators"] = len(el.get("locators") or [])
            if el.get("options"):
                el["options"] = [o.get("label") for o in el["options"]][:30]
        return {"page_id": kb["page_id"], "title": kb.get("title"), "url": kb.get("final_url") or kb.get("url"),
                "version": kb.get("_version"), "explored": bool(kb.get("explored")), "analyzed_at": kb.get("analyzed_at"),
                "shot": kb.get("shot") if has else None, "elements": els,
                "states": [{"id": st["id"], "desc": st.get("desc"), "trigger": (st.get("trigger") or {}).get("element"),
                            "elements": st["elements"]} for st in kb["states"] if st["elements"]],
                "navigations": kb.get("navigations", [])[:50],
                # how the last exploration went, and the write requests it stopped (what exploring would have sent)
                "explore": kb.get("explore"), "explore_blocked_writes": kb.get("explore_blocked_writes", [])[:20]}
