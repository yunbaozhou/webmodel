"""Production feature integration test.

Setup (see tests/run_all.sh):
  python -m http.server 8765 -d demo &
  WM_DATA=/tmp/wmprod webmodel user add boss --role admin      -> ADMIN_KEY
  WM_DATA=/tmp/wmprod webmodel user add agent1 --role operator -> OP_KEY
  WM_DATA=/tmp/wmprod webmodel user add auditor --role viewer  -> VIEW_KEY
  WM_DATA=/tmp/wmprod WM_ALLOWED_HOSTS=127.0.0.1 webmodel serve --port 8800 &
  ADMIN_KEY=... OP_KEY=... VIEW_KEY=... python tests/test_production.py
"""
import asyncio
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import httpx  # noqa: E402

from webmodel.client import WebModel, WebModelError  # noqa: E402

SRV = os.environ.get("WM_URL", "http://127.0.0.1:8800")
DEMO = os.environ.get("DEMO", "http://127.0.0.1:8765")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
admin = WebModel(SRV, os.environ["ADMIN_KEY"])
op = WebModel(SRV, os.environ["OP_KEY"])
viewer = WebModel(SRV, os.environ["VIEW_KEY"])
PASSWORD = "S3cret-pa55!"
results = []


def check(label, cond, extra=""):
    results.append((label, bool(cond)))
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + (f"   {str(extra)[:220]}" if extra and not cond or os.environ.get("V") else ""))
    return cond


def raises(fn, *, contains=""):
    try:
        fn()
        return False, "no error"
    except Exception as e:  # noqa: BLE001
        return (contains in str(e)), str(e)


def line_of(model, *needles):
    return next((l.split()[0] for l in model.splitlines() if all(n in l for n in needles)), None)


# ------------------------------------------------------------------ A. auth & roles
def test_auth():
    r = httpx.post(SRV + "/v1/list_pages", json={})
    check("A1 no key -> 401", r.status_code == 401)
    r = httpx.post(SRV + "/v1/list_pages", json={}, headers={"Authorization": "Bearer wm_wrong"})
    check("A2 bad key -> 401", r.status_code == 401)
    check("A3 viewer can read", isinstance(viewer.list_workflows(), list))
    ok, msg = raises(lambda: viewer.open_session(url=DEMO + "/shop/login.html"), contains="403")
    check("A4 viewer cannot open sessions", ok, msg)
    ok, msg = raises(lambda: op.admin("decide_approval", approval_id="a_x", approve=True), contains="403")
    check("A5 operator cannot use admin tools", ok, msg)
    names = {t["function"]["name"] for t in op.openai_tools()}
    check("A6 agent tool list has no admin tools", "decide_approval" not in names and "publish_workflow" not in names
          and "act" in names, sorted(names))
    r = httpx.get(SRV + "/metrics", headers={"Authorization": "Bearer " + os.environ["OP_KEY"]})
    check("A7 metrics need admin", r.status_code == 403)


# ------------------------------------------------------------------ B. network guard
def test_guard():
    for url, label in (("http://169.254.169.254/latest/meta-data", "cloud metadata"), ("http://example.com/", "host not allowlisted"),
                       ("file:///etc/passwd", "file scheme")):
        ok, msg = raises(lambda: op.open_session(url=url), contains="")
        check(f"B open_session blocked: {label}", ok and ("403" in msg or "400" in msg), msg)
    s = op.open_session(url=DEMO + "/shop/login.html")
    r = op.act(session_id=s["session_id"], steps=[{"action": "goto", "value": "http://10.1.2.3/admin"}])
    check("B4 in-session goto to internal IP blocked", not r["ok"] and ("BLOCKED" in json.dumps(r).upper()), r["steps"])
    op.close_session(session_id=s["session_id"])


# ------------------------------------------------------------------ C/D. sessions, secrets, approvals
def test_shop_flow():
    s = op.open_session(url=DEMO + "/shop/login.html")
    sid = s["session_id"]
    # isolation: another operator cannot touch this session; admin can see it
    u2 = admin.admin("create_user", name="agent2", role="operator")
    op2 = WebModel(SRV, u2["api_key"])
    ok, msg = raises(lambda: op2.observe(session_id=sid), contains="unknown")
    check("C1 other operator cannot use my session", ok, msg)
    check("C2 admin sees tenant sessions", any(x["session_id"] == sid for x in admin.list_sessions()))

    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "账号", "value": "alice"},
                                      {"action": "fill", "target": "密码", "value": PASSWORD},
                                      {"action": "click", "target": "登录", "expect": {"url_contains": "dashboard"}}])
    check("D1 login with expect", r["ok"] and "dashboard" in r["now"]["page_id"], r["steps"])
    check("D2 password not echoed in response", PASSWORD not in json.dumps(r, ensure_ascii=False))
    row = line_of(r["now"]["model"], "查看", "1002")
    r = op.act(session_id=sid, steps=[{"action": "click", "element": row}])
    v = op.observe(session_id=sid, explore=True)
    check("D3 explore finds refund dialog", "退款原因" in v["model"], v["model"][-400:])
    steps = [{"action": "select", "target": "退款原因", "value": "发错货"},
             {"action": "fill", "target": "备注", "value": "颜色不对"},
             {"action": "click", "target": "提交退款", "expect": {"text": "退款已提交"}},
             {"action": "extract_text", "target": "msg", "as": "msg"}]
    r = op.act(session_id=sid, steps=steps)
    check("D4 risky click pauses for approval", r["status"] == "needs_approval" and r.get("approval"), r.get("steps"))
    aid = r["approval"]["approval_id"]
    ok, msg = raises(lambda: op.admin("decide_approval", approval_id=aid, approve=True), contains="403")
    check("D5 operator cannot approve", ok, msg)
    pend = admin.list_approvals()
    check("D6 approval listed with screenshot", any(a["id"] == aid for a in pend) and
          httpx.get(f"{SRV}/v1/approvals/{aid}/screenshot.png", headers={"Authorization": "Bearer " + os.environ["ADMIN_KEY"]}).status_code == 200)
    admin.admin("decide_approval", approval_id=aid, approve=True, note="ok")
    remaining = steps[r["approval"]["step_index"] - 1:]
    r = op.act(session_id=sid, steps=remaining, approval_id=aid)
    check("D7 approved step executes", r["ok"] and "发错货" in r["outputs"].get("msg", ""), r["steps"])
    ok, msg = raises(lambda: op.act(session_id=sid, steps=remaining, approval_id=aid), contains="used")
    check("D8 approval is single-use", ok, msg)

    w = op.save_workflow(name="refund", session_id=sid, description="登录→订单→退款",
                         params={"account": "alice", "order_no": "1002", "reason": "发错货", "note": "颜色不对"},
                         success={"text": "退款已提交"})
    check("D9 workflow draft with secret param + row param", w["status"] == "draft" and w["secret_params"] == ["pwd"]
          and "order_no" in w["params"] and w["risky_steps"] == 1, w)
    wf = op.get_workflow(name="refund")
    check("D10 stored workflow has no password", PASSWORD not in json.dumps(wf, ensure_ascii=False))
    op.close_session(session_id=sid)
    return wf


def test_runs():
    admin.admin("put_secret", name="shop_pw", value=PASSWORD)
    params = {"account": "bob", "pwd": "secret:shop_pw", "order_no": "1003", "reason": "质量问题", "note": "坏了"}
    r = op.run_workflow(name="refund", params=params)
    check("E1 draft run pauses at risky step", r["status"] == "needs_approval", r.get("steps"))
    rid = r["run_id"]
    run = op.get_run(run_id=rid)
    check("E2 run params redacted", run["params"]["pwd"] == "******")
    aid = r["approval"]["approval_id"]
    admin.admin("decide_approval", approval_id=aid, approve=True)
    r = op.resume_run(run_id=rid)
    check("E3 resumed run succeeds on parameterised row 1003", r["status"] == "succeeded" and "1003" in r["outputs"].get("msg", ""),
          r.get("outputs") or r)
    admin.admin("publish_workflow", name="refund")
    r = op.run_workflow(name="refund", params={**params, "order_no": "1001"}, background=True)
    rid = r["run_id"]
    for _ in range(60):
        run = op.get_run(run_id=rid)
        if run["status"] not in ("queued", "running"):
            break
        time.sleep(0.5)
    check("E4 published workflow runs unattended (background)", run["status"] == "succeeded" and
          "1001" in json.dumps(run["result"], ensure_ascii=False), run.get("status"))
    r = op.run_workflow(name="refund", params={**params, "order_no": "9999"})
    check("E5 bad row fails cleanly", r["status"] == "failed", r.get("steps", [])[-1:] if r.get("steps") else r)
    tr = httpx.get(f"{SRV}/v1/runs/{r['run_id']}/trace.zip", headers={"Authorization": "Bearer " + os.environ["OP_KEY"]})
    check("E6 failed run has a Playwright trace", tr.status_code == 200 and tr.content[:2] == b"PK", tr.status_code)
    ok, msg = raises(lambda: op.run_workflow(name="refund", params={"account": "x"}), contains="missing params")
    check("E7 missing params rejected", ok, msg)
    audit = json.dumps(admin.admin("list_audit", limit=1000), ensure_ascii=False)
    runs = json.dumps([op.get_run(run_id=x["id"]) for x in op.list_runs(limit=20)], ensure_ascii=False)
    check("E8 password never in audit log or run records", PASSWORD not in audit and PASSWORD not in runs)
    vs = admin.admin("workflow_versions", name="refund")
    check("E9 workflow versions tracked", len(vs) >= 1 and vs[0]["status"] == "published", vs)
    code = op.get_workflow_script(name="refund")
    check("E10 script export has secret param, no password", "PARAMS" in code and PASSWORD not in code)


# ------------------------------------------------------------------ F/G. components, dialogs, overlays, files
def test_components():
    tmp = os.path.join(tempfile.gettempdir(), "合同.txt")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("hello")
    up = op.upload_file(tmp)
    check("G0 file uploaded", up["name"] == "合同.txt", up)
    s = op.open_session(url=DEMO + "/lab/components.html")
    sid = s["session_id"]
    time.sleep(1.5)  # the maintenance notice pops up over the page
    r = op.act(session_id=sid, steps=[
        {"action": "select", "target": "工单类型", "value": "网络问题"},
        {"action": "fill", "target": "截止日期", "value": "2026-12-31"},
        {"action": "fill", "target": "标题", "value": "VPN 连不上"},
        {"action": "upload", "target": "附件", "value": "合同.txt"},
        {"action": "click", "target": "保存工单", "expect": {"text": "已保存"}},
        {"action": "extract_text", "target": "out", "as": "saved"}])
    saved = r["outputs"].get("saved", "")
    check("G1 portal dropdown + readonly date + upload + popup dismissed",
          r["ok"] and "网络问题" in saved and "2026-12-31" in saved and "合同.txt" in saved, r["steps"])
    check("G2 overlay auto-dismissed was reported", "dismissed_overlays" in json.dumps(r["steps"], ensure_ascii=False)
          or "我知道了" not in r["now"]["model"], "")
    r = op.act(session_id=sid, steps=[{"action": "scroll_until", "value": "客户 150（VIP）"},
                                      {"action": "extract_table", "target": "工单", "as": "tickets"},
                                      {"action": "download", "target": "下载报表", "as": "report"}])
    check("G3 scroll_until + extract_table + download", r["ok"] and r["outputs"]["tickets"][0].get("编号") == "T-1"
          and r["outputs"]["report"]["file"] == "report.csv", r["steps"])
    files = op.list_files()
    check("G4 download listed", any(f.endswith("report.csv") for f in files["downloads"]), files)
    # SPA: same URL, content replaced
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "联系人", "value": "王五"},
                                      {"action": "click", "target": "下一步"}])
    check("G5 same-URL content change re-modelled", r["ok"] and "联系电话" in r["now"]["model"], r["now"]["model"][-300:])
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "联系电话", "value": "13800000000"},
                                      {"action": "click", "target": "完成", "expect": {"text": "向导完成"}}])
    check("G6 wizard step 2", r["ok"], r["steps"])
    # dialogs: risky delete -> approval; default dismiss; explicit accept
    r = op.act(session_id=sid, steps=[{"action": "click", "target": "删除记录"}])
    aid = r.get("approval", {}).get("approval_id")
    admin.admin("decide_approval", approval_id=aid, approve=True)
    r = op.act(session_id=sid, steps=[{"action": "click", "target": "删除记录", "expect": {"text": "取消删除"}}], approval_id=aid)
    check("F1 confirm() dismissed by default", r["ok"] and r["now"].get("recent_dialogs", [{}])[-1].get("action") == "dismiss", r["steps"])
    r = op.act(session_id=sid, steps=[{"action": "click", "target": "删除记录", "dialog": "accept"}])
    aid = r.get("approval", {}).get("approval_id")
    admin.admin("decide_approval", approval_id=aid, approve=True)
    r = op.act(session_id=sid, steps=[{"action": "click", "target": "删除记录", "dialog": "accept",
                                       "expect": {"text": "记录已删除"}}], approval_id=aid)
    check("F2 confirm() accepted only when the step asks", r["ok"], r["steps"])
    op.close_session(session_id=sid)


def test_explore_safety():
    r = op.analyze_page(url=DEMO + "/lab/components.html")
    check("H1 exploration blocked write requests", r["blocked_writes_during_explore"] >= 1, r["blocked_writes_during_explore"])
    check("H2 exploration recorded portal dropdown options", "硬件故障" in r["model"], r["model"][:500])
    r2 = op.analyze_page(url=DEMO + "/lab/components.html", explore=False)
    check("H3 re-analyse versioned", r2["version"] > r["version"], (r["version"], r2["version"]))


def test_captcha_and_takeover():
    s = op.open_session(url=DEMO + "/lab/captcha.html")
    sid = s["session_id"]
    check("I1 captcha warned on open", "captcha" in s.get("warning", ""), s.get("warning"))
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "查询内容", "value": "x"}])
    check("I2 step reports needs_human / target missing", r["status"] in ("needs_human", "failed"), r["steps"])
    btn = line_of(op.observe(session_id=sid)["model"], "我已完成")
    el = op.get_element(page_id=s["page_id"], element_id=btn)
    x, y = el["box"][0] + el["box"][2] / 2, el["box"][1] + el["box"][3] / 2
    admin.admin("remote_control", session_id=sid, op="click", x=x, y=y)
    admin.admin("remote_control", session_id=sid, op="done")
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "查询内容", "value": "订单"}])
    check("I3 after human take-over the agent continues", r["ok"], r["steps"])
    op.close_session(session_id=sid)


def test_injection():
    s = op.open_session(url=DEMO + "/lab/injection.html")
    t = op.read_text(session_id=s["session_id"])
    check("J1 prompt-injection flagged", "injection_warning" in s and "injection_warning" in t, list(s))
    op.close_session(session_id=s["session_id"])


def test_heal_and_relogin():
    # record + publish a login workflow
    s = op.open_session(url=DEMO + "/shop/login.html")
    sid = s["session_id"]
    op.act(session_id=sid, steps=[{"action": "fill", "target": "账号", "value": "alice"},
                                  {"action": "fill", "target": "密码", "value": PASSWORD},
                                  {"action": "click", "target": "登录", "expect": {"url_contains": "dashboard"}}])
    op.save_workflow(name="login", session_id=sid, params={"account": "alice"})
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "按商品名筛选", "value": "显示器"},
                                      {"action": "click", "target": "筛选"},
                                      {"action": "extract_table", "target": "订单", "as": "orders"}])
    check("L0 filter on dashboard", r["ok"], r["steps"])
    w = op.save_workflow(name="orders", session_id=sid, params={"keyword": "显示器"})
    op.close_session(session_id=sid)
    admin.admin("publish_workflow", name="login")
    admin.admin("publish_workflow", name="orders")
    # make "orders" start on the dashboard (login has expired in a fresh browser)
    wf = op.get_workflow(name="orders")
    steps = [x for x in wf["steps"] if x["page"].endswith("dashboard.html")]
    op.save_workflow(name="orders", steps=steps, start_url=DEMO + "/shop/dashboard.html")
    admin.admin("publish_workflow", name="orders")
    admin.admin("set_site", host="127.0.0.1", login_workflow="login",
                params={"account": "alice", "pwd": "{{secret:shop_pw}}"})
    t0 = time.time()
    r = op.run_workflow(name="orders", params={"keyword": "鼠标"})
    check("L1 expired login -> auto re-login -> task continues", r["status"] == "succeeded" and
          "鼠标垫" in json.dumps(r["outputs"], ensure_ascii=False), r.get("steps"))
    check("L2 auto re-login is audited", any(a["event"] == "auto_relogin" for a in admin.admin("list_audit", limit=50)))
    print(f"      (re-login run took {time.time() - t0:.1f}s)")

    # healing policy: write step whose button got renamed -> needs approval; then heals and persists
    path = os.path.join(ROOT, "demo/shop/login.html")
    orig = open(path, encoding="utf-8").read()
    try:
        open(path, "w", encoding="utf-8").write(orig.replace('<button type="submit">登录</button>',
                                                             '<div><button type="submit">立即登录</button></div>'))
        r = op.run_workflow(name="login", params={"account": "carol", "pwd": "secret:shop_pw"})
        check("K1 heal of a write step needs confirmation", r["status"] == "needs_approval" and
              "changed" in json.dumps(r.get("approval", {}), ensure_ascii=False), r.get("approval") or r.get("steps"))
        admin.admin("decide_approval", approval_id=r["approval"]["approval_id"], approve=True)
        r2 = op.resume_run(run_id=r["run_id"])
        check("K2 approved heal applied, run succeeds", r2["status"] == "succeeded", r2.get("steps"))
        r3 = op.run_workflow(name="login", params={"account": "dave", "pwd": "secret:shop_pw"})
        check("K3 healed locator persisted (next run needs no approval)", r3["status"] == "succeeded", r3.get("steps"))
        pv = admin.admin("page_versions", page_id="127.0.0.1:8765/shop/login.html")
        check("K4 page model version history", len(pv) >= 2 and any("heal" in (v["reason"] or "") for v in pv), pv[:3])
    finally:
        open(path, "w", encoding="utf-8").write(orig)


def test_schedules_and_admin():
    ok, msg = raises(lambda: admin.admin("create_schedule", name="x", kind="workflow", target="refund", cron="bad"), contains="cron")
    check("M1 bad cron rejected", ok, msg)
    sch = admin.admin("create_schedule", name="每日订单", kind="workflow", target="orders", cron="30 8 * * 1-5",
                      params={"keyword": "键盘"})
    check("M2 schedule created", "next_run" in sch, sch)
    mon = admin.admin("create_schedule", name="监控登录页", kind="monitor", target=DEMO + "/shop/login.html", cron="0 * * * *")
    check("M3 monitor created", "id" in mon)
    check("M4 schedules listed", len(admin.admin("list_schedules")) >= 2)
    r = admin.admin("run_schedule_now", schedule_id=sch["id"])
    check("M6 scheduled published workflow runs", r["last_status"] == "succeeded", r)
    r = admin.admin("run_schedule_now", schedule_id=mon["id"])
    check("M7 monitor schedule runs", r["last_status"] in ("ok", "changed"), r)
    r = admin.admin("check_page", url=DEMO + "/shop/login.html")
    check("M5 page health check", "missing_from_live" in r or r.get("baseline"), r)
    m = httpx.get(SRV + "/metrics", headers={"Authorization": "Bearer " + os.environ["ADMIN_KEY"]}).text
    check("N1 metrics exposed", "webmodel_steps_total" in m and "webmodel_runs_total" in m, m[:300])
    check("T1 retention purge", "runs" in admin.admin("purge_old_data"))
    check("U1 admin UI served", httpx.get(SRV + "/admin").status_code == 200)


async def test_mcp():
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + os.environ["OP_KEY"]}, timeout=120) as hc:
        async with streamable_http_client(SRV + "/mcp", http_client=hc) as (r, w, *_):
            async with ClientSession(r, w) as s:
                await s.initialize()
                names = [t.name for t in (await s.list_tools()).tools]
                check("P1 MCP exposes agent tools only", "act" in names and "decide_approval" not in names, len(names))
                res = await s.call_tool("run_workflow", {"name": "orders", "params": {"keyword": "显示器"}})
                txt = "".join(getattr(c, "text", "") for c in res.content)
                check("P2 MCP run_workflow as operator", '"succeeded"' in txt, txt[:200])
    from mcp import StdioServerParameters
    from mcp.client.stdio import stdio_client
    sp = StdioServerParameters(command=sys.executable, args=["-m", "webmodel", "serve", "--stdio"], cwd=ROOT,
                               env={**os.environ, "WM_STDIO_KEY": os.environ["OP_KEY"], "WM_ALLOWED_HOSTS": "127.0.0.1"})
    async with stdio_client(sp) as (r, w):
        async with ClientSession(r, w) as s:
            init = await s.initialize()
            o = await s.call_tool("open_session", {"url": DEMO + "/shop/login.html"})
            sid = json.loads(o.content[0].text)["session_id"]
            a = await s.call_tool("act", {"session_id": sid, "steps": [{"action": "fill", "target": "账号", "value": "x"}]})
            check("P4 MCP stdio (with operator key) works", "approval" in init.instructions and json.loads(a.content[0].text)["ok"])
            await s.call_tool("close_session", {"session_id": sid})
            try:
                bad = await s.call_tool("open_session", {"url": "http://10.9.9.9/"})
                msg = bad.content[0].text if getattr(bad, "is_error", getattr(bad, "isError", False)) else ""
            except Exception as e:  # newer MCP clients raise tool errors
                msg = str(e)
            check("P5 MCP errors carry the reason", "Blocked" in msg, msg[:120])
    async with httpx.AsyncClient(timeout=30) as hc:
        try:
            async with streamable_http_client(SRV + "/mcp", http_client=hc) as (r, w, *_):
                async with ClientSession(r, w) as s:
                    await s.initialize()
            check("P3 MCP without key rejected", False)
        except Exception:
            check("P3 MCP without key rejected", True)


if __name__ == "__main__":
    t0 = time.time()
    for fn in (test_auth, test_guard, test_shop_flow, test_runs, test_components, test_explore_safety,
               test_captcha_and_takeover, test_injection, test_heal_and_relogin, test_schedules_and_admin):
        print(f"--- {fn.__name__}")
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            check(f"{fn.__name__} crashed: {type(e).__name__}: {e}", False)
    print("--- test_mcp")
    try:
        asyncio.run(test_mcp())
    except Exception as e:  # noqa: BLE001
        check(f"test_mcp crashed: {e}", False)
    failed = [l for l, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed in {time.time() - t0:.0f}s")
    if failed:
        print("FAILED:", *failed, sep="\n  ")
    sys.exit(1 if failed else 0)
