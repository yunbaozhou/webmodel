"""Workflows as stored objects: saving, editing, publishing, turning one into steps or a script."""
from __future__ import annotations

import copy
import datetime as _dt
import json
import re

from .. import codegen as C
from .. import executor as X
from .. import security as S


class WorkflowsMixin:
    """Workflows as stored objects: saving, editing, publishing, turning one into steps or a script."""

    def save_workflow(self, p: S.Principal, name: str, session_id: str | None = None, steps: list[dict] | None = None,
                      start_url: str | None = None, params: dict[str, str] | None = None, description: str = "",
                      success: dict | None = None, publish: bool = False, secret_params: list[str] | None = None) -> dict:
        p.require("operator")
        if publish:
            p.require("admin")
        if not re.fullmatch(r"[\w一-鿿.-]{1,80}", name):
            raise ValueError("workflow name: letters, digits, Chinese, _ . - only")
        secret_params: set[str] = set(secret_params or [])
        if session_id:
            s = self._owned(p, session_id)
            steps = copy.deepcopy(s.history)
            start_url = start_url or s.start_url
            for h in steps:
                if h.get("secret_param"):
                    secret_params.add(h.pop("secret_param"))
        if not steps or not start_url:
            raise ValueError("need session_id (with recorded steps) or steps + start_url")
        for x in steps:
            if x.get("element") and not x.get("page"):
                raise ValueError(f"explicit step {x} needs 'page' (page_id)")
            if x.get("element") and not x.get("el"):
                kb = self._kb_get(p.tenant, x["page"])
                if kb and x["element"] in kb["elements"]:
                    x["el"] = {k: v for k, v in kb["elements"][x["element"]].items()
                               if k not in ("value", "checked", "box", "last_seen", "text")}
        for pname, literal in (params or {}).items():
            if not re.fullmatch(r"\w+", pname):
                raise ValueError(f"bad param name {pname!r}")
            for x in steps:
                if isinstance(x.get("value"), str) and literal and literal in x["value"]:
                    x["value"] = x["value"].replace(literal, "{{" + pname + "}}")
                if x.get("el", {}).get("row_key") == literal:  # parameterise "which row"
                    x["row_param"] = pname
        row_params = {x["row_param"] for x in steps if x.get("row_param")}
        found = sorted(set(re.findall(r"\{\{(\w+)\}\}", json.dumps(steps, ensure_ascii=False))) | secret_params | row_params)
        risky = sum(1 for x in steps if S.classify(x["action"], x.get("el"), x.get("value")) == "risky")
        wf = {"name": name, "description": description, "start_url": start_url, "params": found,
              "secret_params": sorted(secret_params), "success": success, "risky_steps": risky,
              "pages": list(dict.fromkeys(x["page"] for x in steps if x.get("page"))),
              "created": _dt.datetime.now().isoformat(timespec="seconds"), "steps": steps}
        ver = self.db.put_workflow(p.tenant, wf, p.label, "published" if publish else "draft")
        self._audit(p, "save_workflow", {"name": name, "version": ver, "params": found, "publish": publish})
        return {"name": name, "version": ver, "status": "published" if publish else "draft", "params": found,
                "secret_params": sorted(secret_params), "risky_steps": risky, "steps": len(steps),
                "note": None if publish or not risky else
                f"{risky} risky step(s): runs of this draft pause for approval until an admin publishes it"}

    def publish_workflow(self, p: S.Principal, name: str, version: int | None = None, status: str = "published") -> dict:
        p.require("admin")
        if status not in ("published", "draft", "disabled"):
            raise ValueError("status: published|draft|disabled")
        r = self.db.set_workflow_status(p.tenant, name, status, version)
        self._audit(p, "workflow_status", r)
        return r

    def get_workflow(self, p: S.Principal, name: str, version: int | None = None) -> dict:
        wf = self.db.get_workflow(p.tenant, name, version)
        if not wf:
            raise ValueError(f"no workflow {name!r}")
        return wf

    def _materialize(self, wf: dict, params: dict, red: S.Redactor) -> list[dict]:
        txt = json.dumps(wf["steps"], ensure_ascii=False)
        for k, v in params.items():
            v = "" if v is None else str(v)
            if k in wf.get("secret_params", []):
                red.add(v)
            txt = txt.replace("{{" + k + "}}", json.dumps(v, ensure_ascii=False)[1:-1])
        steps = []
        for x in json.loads(txt):
            if x.get("auto"):
                continue  # trigger clicks are re-derived dynamically
            x.pop("secret_param", None)
            if x.get("row_param") and x.get("el"):
                rp = x.pop("row_param")
                new_key = params.get(rp)
                if new_key is not None:  # "which row" is a parameter: retarget the within-row locator
                    el = x["el"]
                    el["row_key"] = str(new_key)
                    el["locators"] = [({**l, "has_text": str(new_key)} if l.get("by") == "within" else l)
                                      for l in el.get("locators", []) if l.get("by") in ("within", "testid")]
                    x["element"] = x["element"] + "@" + str(new_key)
                    x["el"] = el
            steps.append(x)
        return steps

    def _check_params(self, p: S.Principal, wf: dict, params: dict | None) -> dict:
        params = dict(params or {})
        missing = [k for k in wf.get("params", []) if k not in params]
        if missing:
            raise ValueError(f"missing params: {missing} (workflow params: {wf['params']}, "
                             f"secret: {wf.get('secret_params', [])})")
        for k, v in list(params.items()):
            if isinstance(v, str) and v.startswith("secret:"):
                params[k] = self.vault.get(p.tenant, v[7:])
        return params

    def workflow_script(self, p: S.Principal, name: str, version: int | None = None) -> str:
        wf = self.get_workflow(p, name, version)
        return C.generate_multi(lambda pid: self._kb_get(p.tenant, pid) or {"elements": {}}, wf)

    def update_workflow(self, p: S.Principal, name: str, steps: list[dict], description: str | None = None,
                        success: dict | None = None, start_url: str | None = None, base_version: int | None = None) -> dict:
        """Save an edited copy of a workflow as a new draft (the console's editor).

        Element identity is never taken from the caller: a step either points at a step of the base version
        ({"_from": index}) and inherits its element snapshot, page and row parameter, or it is a new step whose
        element (if any) is looked up in the page store. Only behaviour fields can be edited. Otherwise an edit could
        relabel a dangerous button as a harmless one and slip past risk classification."""
        p.require("operator")
        base = self.get_workflow(p, name, base_version or None)
        if not isinstance(steps, list) or not steps:
            raise ValueError("steps must be a non-empty list")
        if len(steps) > 300:
            raise ValueError("too many steps (max 300)")
        editable = ("action", "value", "as", "expect", "when", "optional", "retry", "dialog", "target")
        protected = ("el", "page", "url", "element", "row_param", "auto")
        out: list[dict] = []
        for n, raw in enumerate(steps, 1):
            if not isinstance(raw, dict):
                raise ValueError(f"step {n}: must be an object")
            src = raw.get("_from")
            if src is not None:
                if not isinstance(src, int) or not 0 <= src < len(base["steps"]):
                    raise ValueError(f"step {n}: _from {src!r} is not a step of {name} v{base['version']}")
                step = {k: copy.deepcopy(v) for k, v in base["steps"][src].items() if k in protected}
                if step.get("auto"):
                    out.append({**copy.deepcopy(base["steps"][src])})
                    continue
            else:
                step = {}
                if raw.get("element"):
                    kb = self._kb_get(p.tenant, str(raw.get("page") or ""))
                    if not kb or raw["element"] not in kb["elements"]:
                        raise ValueError(f"step {n}: element {raw['element']!r} is not in the page store for page "
                                         f"{raw.get('page')!r}")
                    step["page"], step["element"] = kb["page_id"], raw["element"]
                    step["el"] = {k: v for k, v in kb["elements"][raw["element"]].items()
                                  if k not in ("value", "checked", "box", "last_seen", "text")}
            for k in editable:
                if raw.get(k) is not None and raw.get(k) != "":
                    step[k] = raw[k]
            if step.get("action") not in X.ACTIONS:
                raise ValueError(f"step {n}: unknown action {step.get('action')!r}")
            if "retry" in step:
                step["retry"] = max(0, min(int(step["retry"]), 5))
            for k in ("expect", "when"):
                if k in step and not isinstance(step[k], dict):
                    raise ValueError(f"step {n}: {k} must be an object such as {{\"text\": \"保存成功\"}}")
            if step.get("dialog") not in (None, "accept", "dismiss"):
                raise ValueError(f"step {n}: dialog must be accept or dismiss")
            out.append(step)
        secret_params = set(base.get("secret_params", []))
        row_params = {x["row_param"] for x in out if x.get("row_param")}
        found = sorted(set(re.findall(r"\{\{(\w+)\}\}", json.dumps(out, ensure_ascii=False))) | row_params
                       | {sp for sp in secret_params if ("{{" + sp + "}}") in json.dumps(out, ensure_ascii=False)})
        risky = sum(1 for x in out if S.classify(x["action"], x.get("el"), x.get("value")) == "risky")
        wf = {"name": name, "description": base.get("description", "") if description is None else description,
              "start_url": start_url or base["start_url"], "params": found,
              "secret_params": sorted(sp for sp in secret_params if sp in found),
              "success": base.get("success") if success is None else (success or None), "risky_steps": risky,
              "pages": list(dict.fromkeys(x["page"] for x in out if x.get("page"))),
              "created": _dt.datetime.now().isoformat(timespec="seconds"), "steps": out,
              "edited_from": base["version"]}
        if start_url:
            S.check_url(start_url)
        ver = self.db.put_workflow(p.tenant, wf, p.label, "draft")
        self._audit(p, "update_workflow", {"name": name, "version": ver, "from": base["version"], "steps": len(out)})
        return {"name": name, "version": ver, "status": "draft", "params": found, "risky_steps": risky, "steps": len(out)}

    def delete_workflow(self, p: S.Principal, name: str) -> dict:
        p.require("admin")
        ok = self.db.delete_workflow(p.tenant, name)
        self._audit(p, "delete_workflow", {"name": name})
        return {"deleted": ok, "name": name, "note": "versions are kept in history"}
