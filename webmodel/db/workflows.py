"""Workflows: every saved version, and which version is published."""
from __future__ import annotations

import json
import time


class WorkflowsMixin:
    """Workflows: every saved version, and which version is published."""

    # One head row per workflow: `version` = latest saved version, `published_version` = the version that runs
    # unattended (NULL = none), `status` = draft | published | disabled. Saving always adds a draft version and never
    # touches the published pointer, so an agent cannot un-publish a workflow by saving over it.
    def _wf_head(self, c, tenant: str, name: str):
        return c.execute("SELECT version, status, published_version FROM workflows WHERE tenant=? AND name=?",
                         (tenant, name)).fetchone()

    def put_workflow(self, tenant: str, wf: dict, user: str, status: str = "draft") -> int:
        now = time.time()
        with self.tx() as c:
            head = self._wf_head(c, tenant, wf["name"])
            last = c.execute("SELECT MAX(version) v FROM workflow_versions WHERE tenant=? AND name=?",
                             (tenant, wf["name"])).fetchone()["v"] or 0
            ver = max(last, head["version"] if head else 0) + 1  # numbering survives delete + re-create
            wf = {**wf, "version": ver, "status": status}
            data = json.dumps(wf, ensure_ascii=False)
            pub = head["published_version"] if head else None
            head_status = head["status"] if head else "draft"
            if status == "published":
                c.execute("UPDATE workflow_versions SET status='superseded' WHERE tenant=? AND name=? AND status='published'",
                          (tenant, wf["name"]))
                pub, head_status = ver, "published"
            elif not head:
                head_status = "draft"
            c.execute("INSERT OR REPLACE INTO workflows (tenant,name,version,status,data,created_by,updated,published_version) "
                      "VALUES (?,?,?,?,?,?,?,?)", (tenant, wf["name"], ver, head_status, data, user, now, pub))
            c.execute("INSERT INTO workflow_versions VALUES (?,?,?,?,?,?,?)",
                      (tenant, wf["name"], ver, status, data, user, now))
        return ver

    def get_workflow(self, tenant: str, name: str, version: int | None = None) -> dict | None:
        """version=None -> the published version if there is one, else the latest draft.
        'status' in the result describes the returned version: published | draft | disabled."""
        h = self.q("SELECT version, status, published_version, data FROM workflows WHERE tenant=? AND name=?", (tenant, name))
        if not h:
            return None
        head = h[0]
        want = version or head["published_version"] or head["version"]
        if want == head["version"]:
            d = json.loads(head["data"])
        else:
            r = self.q("SELECT data FROM workflow_versions WHERE tenant=? AND name=? AND version=?", (tenant, name, want))
            if not r:
                return None
            d = json.loads(r[0]["data"])
        d["version"] = want
        d["status"] = ("disabled" if head["status"] == "disabled" else
                       "published" if want == head["published_version"] else "draft")
        d["latest_version"], d["published_version"] = head["version"], head["published_version"]
        return d

    def set_workflow_status(self, tenant: str, name: str, status: str, version: int | None = None) -> dict:
        with self.tx() as c:
            head = self._wf_head(c, tenant, name)
            if not head:
                raise ValueError(f"no workflow {name}")
            ver = version or (head["version"] if status == "published" else head["published_version"] or head["version"])
            if not c.execute("SELECT 1 FROM workflow_versions WHERE tenant=? AND name=? AND version=?",
                             (tenant, name, ver)).fetchone():
                raise ValueError(f"no workflow {name} v{ver}")
            now = time.time()
            if status == "published":      # publish the latest (or the given, e.g. an older) version
                c.execute("UPDATE workflow_versions SET status='superseded' WHERE tenant=? AND name=? AND status='published'",
                          (tenant, name))
                c.execute("UPDATE workflow_versions SET status='published' WHERE tenant=? AND name=? AND version=?",
                          (tenant, name, ver))
                c.execute("UPDATE workflows SET status='published', published_version=?, updated=? WHERE tenant=? AND name=?",
                          (ver, now, tenant, name))
            elif status == "draft":        # withdraw: nothing runs unattended any more
                c.execute("UPDATE workflow_versions SET status='draft' WHERE tenant=? AND name=? AND status='published'",
                          (tenant, name))
                c.execute("UPDATE workflows SET status='draft', published_version=NULL, updated=? WHERE tenant=? AND name=?",
                          (now, tenant, name))
            else:                          # disabled: refuse every run until it is published again
                c.execute("UPDATE workflows SET status='disabled', updated=? WHERE tenant=? AND name=?", (now, tenant, name))
        return {"name": name, "version": ver, "status": status}

    def list_workflows(self, tenant: str) -> list[dict]:
        out = []
        for r in self.q("SELECT name, version, published_version, status, created_by, updated FROM workflows "
                        "WHERE tenant=? ORDER BY name", (tenant,)):
            d = self.get_workflow(tenant, r["name"]) or {}
            out.append({"name": r["name"], "version": d.get("version"), "status": r["status"],
                        "latest_version": r["version"], "published_version": r["published_version"],
                        "has_unpublished_draft": bool(r["published_version"] and r["version"] > r["published_version"]),
                        "description": d.get("description"), "params": d.get("params"),
                        "secret_params": d.get("secret_params", []), "start_url": d.get("start_url"),
                        "risky_steps": d.get("risky_steps", 0), "created_by": r["created_by"], "updated": r["updated"]})
        return out

    def workflow_versions(self, tenant: str, name: str) -> list[dict]:
        return [dict(r) for r in self.q("SELECT version, status, created_by, created FROM workflow_versions "
                                         "WHERE tenant=? AND name=? ORDER BY version DESC", (tenant, name))]

    def delete_workflow(self, tenant: str, name: str) -> bool:
        # versions are kept for audit; only the head is removed (a workflow re-created later continues the numbering)
        return self.x("DELETE FROM workflows WHERE tenant=? AND name=?", (tenant, name)) > 0
