"""Page models with version history, and the log of detected page changes."""
from __future__ import annotations

import json
import time

from .util import new_id


class PagesMixin:
    """Page models with version history, and the log of detected page changes."""

    def get_page(self, tenant: str, page_id: str) -> dict | None:
        r = self.q("SELECT data, version FROM pages WHERE tenant=? AND page_id=?", (tenant, page_id))
        if not r:
            return None
        d = json.loads(r[0]["data"])
        d["_version"] = r[0]["version"]
        return d

    def put_page(self, tenant: str, kb: dict, reason: str = "update", snapshot: bool = False) -> int:
        data = json.dumps({k: v for k, v in kb.items() if k != "_version"}, ensure_ascii=False)
        now = time.time()
        with self.tx() as c:
            r = c.execute("SELECT version FROM pages WHERE tenant=? AND page_id=?", (tenant, kb["page_id"])).fetchone()
            ver = (r["version"] if r else 0) + (1 if snapshot or not r else 0)
            c.execute("INSERT OR REPLACE INTO pages VALUES (?,?,?,?,?)", (tenant, kb["page_id"], ver, data, now))
            if snapshot or not r:
                c.execute("INSERT OR REPLACE INTO page_versions VALUES (?,?,?,?,?,?)",
                          (tenant, kb["page_id"], ver, data, reason, now))
        kb["_version"] = ver
        return ver

    def touch_visit(self, tenant: str, page_id: str, user: str) -> None:
        """Remember that `user` (a requester label) had this page open: people see the pages their own work touched."""
        self.x("INSERT INTO page_visits (tenant,page_id,user,last) VALUES (?,?,?,?) "
               "ON CONFLICT(tenant,page_id,user) DO UPDATE SET last=excluded.last", (tenant, page_id, user, time.time()))

    def delete_page(self, tenant: str, page_id: str) -> bool:
        """Forget a page model with its versions, change records and visits. It is learned again on the next visit."""
        n = self.x("DELETE FROM pages WHERE tenant=? AND page_id=?", (tenant, page_id))
        for table in ("page_versions", "changes", "page_visits"):
            self.x(f"DELETE FROM {table} WHERE tenant=? AND page_id=?", (tenant, page_id))
        return bool(n)

    def list_pages(self, tenant: str, users: list[str] | None = None) -> list[dict]:
        """users=None: every page of the tenant; otherwise the pages those requester labels had open."""
        sql, args = "SELECT page_id, version, data, updated FROM pages WHERE tenant=?", [tenant]
        if users is not None:
            sql += (f" AND page_id IN (SELECT page_id FROM page_visits WHERE tenant=? AND user IN "
                    f"({','.join('?' * len(users)) or 'NULL'}))")
            args += [tenant, *users]
        out = []
        for r in self.q(sql + " ORDER BY page_id", tuple(args)):
            d = json.loads(r["data"])
            out.append({"page_id": r["page_id"], "site": r["page_id"].split("/")[0], "version": r["version"], "title": d.get("title"),
                        "url": d.get("final_url"), "elements": len(d.get("elements", {})),
                        "states": len([s for s in d.get("states", []) if s.get("elements")]),
                        "explored": bool(d.get("explored")), "updated": r["updated"]})
        return out

    def page_versions(self, tenant: str, page_id: str) -> list[dict]:
        return [dict(r) for r in self.q("SELECT version, reason, created FROM page_versions WHERE tenant=? AND page_id=? "
                                         "ORDER BY version DESC", (tenant, page_id))]

    def get_page_version(self, tenant: str, page_id: str, version: int) -> dict | None:
        r = self.q("SELECT data FROM page_versions WHERE tenant=? AND page_id=? AND version=?", (tenant, page_id, version))
        return json.loads(r[0]["data"]) if r else None

    def add_change(self, tenant, page_id, summary) -> str:
        cid = new_id("c", 6)
        self.x("INSERT INTO changes VALUES (?,?,?,?,?)", (cid, tenant, page_id, time.time(),
                                                           json.dumps(summary, ensure_ascii=False)))
        return cid

    def list_changes(self, tenant, limit=50) -> list[dict]:
        return [{**dict(r), "summary": json.loads(r["summary"])} for r in
                self.q("SELECT * FROM changes WHERE tenant=? ORDER BY detected DESC LIMIT ?", (tenant, limit))]
