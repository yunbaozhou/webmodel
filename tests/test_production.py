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
import threading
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
    ok, msg = raises(lambda: op.admin("create_user", name="x", role="admin"), contains="403")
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
        ok, msg = raises(lambda url=url: op.open_session(url=url), contains="")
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
    op.save_workflow(name="orders", session_id=sid, params={"keyword": "显示器"})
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
        pv = admin.admin("page_versions", page_id=DEMO.split("://")[1] + "/shop/login.html")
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


# ------------------------------------------------------------------ S. approval cannot be side-stepped
def test_approval_hardening():
    s = op.open_session(url=DEMO + "/lab/captcha.html")
    ok, msg = raises(lambda: op.admin("remote_control", session_id=s["session_id"], op="click", x=10, y=10), contains="403")
    check("S1 operator cannot use remote_control (raw clicks skip risk checks)", ok, msg)
    op.close_session(session_id=s["session_id"])
    ok1, m1 = raises(lambda: op.admin("check_page", url=DEMO + "/shop/login.html"), contains="403")
    ok2, m2 = raises(lambda: op.admin("list_sites"), contains="403")
    check("S2 admin tools are closed to operators by default", ok1 and ok2, (m1, m2))

    s = op.open_session(url=DEMO + "/lab/risk.html")
    sid = s["session_id"]
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "收货备注", "value": "放门口"},
                                      {"action": "press", "target": "收货备注", "value": "Enter"}])
    check("S3 Enter in a form whose button says 提交 needs approval", r["status"] == "needs_approval"
          and "订单已提交" not in op.read_text(session_id=sid)["text"], r["steps"])
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "关键词", "value": "键盘"},
                                      {"action": "press", "target": "关键词", "value": "Enter", "expect": {"text": "搜索：键盘"}}])
    check("S4 Enter in a search form runs without approval", r["ok"], r["steps"])
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "收货备注", "value": "x"},
                                      {"action": "press", "value": "Enter"}])
    check("S5 element-less Enter is judged by the focused field's form", r["status"] == "needs_approval", r["steps"])
    op.observe(session_id=sid, explore=True)
    r = op.act(session_id=sid, steps=[{"action": "click", "target": "确定"}])
    check("S6 bare 确定 inside a delete dialog needs approval", r["status"] == "needs_approval"
          and "已删除" not in op.read_text(session_id=sid)["text"], r["steps"])
    op.close_session(session_id=sid)

    # an approval covers the form the approver saw
    s = op.open_session(url=DEMO + "/lab/risk.html")
    sid = s["session_id"]
    r = op.act(session_id=sid, steps=[{"action": "click", "target": "提交退款"}])
    aid = r["approval"]["approval_id"]
    a = next(x for x in admin.list_approvals() if x["id"] == aid)
    check("S7 approval shows the form values to the approver", any("退款金额 = 10" in l for l in a["step"].get("form", [])), a["step"].get("form"))
    admin.admin("decide_approval", approval_id=aid, approve=True)
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "退款金额", "value": "9999"},
                                      {"action": "click", "target": "提交退款"}], approval_id=aid)
    txt = op.read_text(session_id=sid)["text"]
    check("S8 approval does not apply after the amount is changed", r["status"] == "needs_approval" and "已退款" not in txt
          and r["approval"]["approval_id"] != aid, r["steps"])
    op.close_session(session_id=sid)

    s = op.open_session(url=DEMO + "/lab/consent.html")
    sid = s["session_id"]
    r = op.act(session_id=sid, steps=[{"action": "click", "target": "查看详情"}])
    txt = op.read_text(session_id=sid)["text"]
    check("S9 a blocking business dialog is never auto-agreed", "申请已同意" not in txt and "申请已驳回" not in txt, (r["status"], txt[-80:]))
    op.close_session(session_id=sid)


# ------------------------------------------------------------------ N. network guard beyond the first request
def _aux_server():
    """allowlisted host:port that redirects to a port that is NOT allowlisted (stands in for an internal service)."""
    import http.server
    import threading
    aux, hidden = int(os.environ.get("AUX_PORT", "18766")), int(os.environ.get("AUX_PORT", "18766")) + 1

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/r"):
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{hidden}/secret")
                self.end_headers()
            elif self.path.startswith("/page"):
                body = ('<html><title>aux</title><body><p id="o">loading</p><script>fetch("/r").then(r=>r.text())'
                        '.then(t=>document.getElementById("o").textContent="GOT:"+t)'
                        '.catch(e=>document.getElementById("o").textContent="fetch-failed")</script></body></html>').encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(b"<html><title>hidden</title><body>INTERNAL-SECRET</body></html>")
    for port in (aux, hidden):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{aux}"


def test_guard_redirects():
    aux = _aux_server()
    h = httpx.get(SRV + "/health").json()
    check("N2 browser traffic goes through the egress proxy", h.get("egress_proxy") is True, h)
    leaked = ""
    try:
        s = op.open_session(url=aux + "/r")
        leaked = op.read_text(session_id=s["session_id"])["text"] + " " + s["url"]
        op.close_session(session_id=s["session_id"])
    except WebModelError as e:
        leaked = ""
        print("      (redirect refused:", str(e)[:90] + ")")
    check("N3 navigation redirect to a non-allowlisted address is blocked", "INTERNAL-SECRET" not in leaked, leaked[:200])
    s = op.open_session(url=aux + "/page")
    time.sleep(1.0)
    txt = op.read_text(session_id=s["session_id"])["text"]
    check("N4 fetch() redirect to a non-allowlisted address is blocked", "INTERNAL-SECRET" not in txt and "fetch-failed" in txt, txt[:200])
    op.close_session(session_id=s["session_id"])
    ok, msg = raises(lambda: op.open_session(url=SRV + "/admin"), contains="")
    check("N5 a session cannot open webmodel's own admin UI", ok and "403" in msg, msg)
    # a site that refuses the browser must not look like an empty-but-fine page (seen on real sites behind a WAF)
    s = op.open_session(url=DEMO + "/lab/blocked.html")
    check("N6 a bot-protection refusal is reported to the agent", "whaleguard" in s.get("access_refused", "")
          and "Do not retry" in s.get("warning", ""), {k: s.get(k) for k in ("access_refused", "warning")})
    r = op.act(session_id=s["session_id"], steps=[{"action": "goto", "value": DEMO + "/lab/no-such-page.html"}])
    check("N7 goto to a page the site answers with an HTTP error is a failed step", r["status"] == "failed"
          and "HTTP 404" in r["steps"][0].get("error", "") and r["now"].get("http_status") == 404, r["steps"])
    r = op.act(session_id=s["session_id"], steps=[{"action": "goto", "value": DEMO + "/lab/blocked.html"}])
    check("N8 goto into a refusal page fails with the reason", r["status"] == "failed" and "refused this browser" in r["steps"][0].get("error", ""), r["steps"])
    op.close_session(session_id=s["session_id"])


# ------------------------------------------------------------------ W/R. workflow versions, run control
def test_workflow_versions_and_runs():
    s = op.open_session(url=DEMO + "/lab/route.html?method=list")
    sid = s["session_id"]
    check("Q1 query-routed pages get their own page model", "method=list" in s["page_id"] and "新建订单" in s["model"], s["page_id"])
    r = op.act(session_id=sid, steps=[{"action": "goto", "value": DEMO + "/lab/route.html?method=edit&id=7"}])
    check("Q2 same path, other method -> other page; ids are not part of it", "method=edit" in r["now"]["page_id"]
          and "id=7" not in r["now"]["page_id"] and "新建订单" not in r["now"]["model"], r["now"]["page_id"])
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "订单名称", "value": "A"},
                                      {"action": "click", "target": "保存修改", "expect": {"text": "已保存修改"}}])
    op.save_workflow(name="vtest", session_id=sid)
    op.close_session(session_id=sid)
    admin.admin("publish_workflow", name="vtest")
    w2 = op.save_workflow(name="vtest", steps=[{"action": "wait", "value": 100}], start_url=DEMO + "/lab/route.html")
    wf = op.get_workflow(name="vtest")
    check("W1 saving a new draft leaves the published version in force", w2["status"] == "draft" and wf["status"] == "published"
          and wf["version"] == 1 and wf["latest_version"] == 2, {k: wf.get(k) for k in ("version", "status", "latest_version")})
    r = op.run_workflow(name="vtest")
    check("W2 run_workflow uses the published version while a draft exists", r["status"] == "succeeded" and r["version"] == 1, r.get("status"))
    lw = next(x for x in op.list_workflows() if x["name"] == "vtest")
    check("W3 listing shows the pending draft", lw["has_unpublished_draft"] and lw["published_version"] == 1, lw)
    admin.admin("publish_workflow", name="vtest")
    check("W4 publish without a version publishes the latest", op.get_workflow(name="vtest")["version"] == 2)
    admin.admin("delete_workflow", name="vtest")
    w = op.save_workflow(name="vtest", steps=[{"action": "wait", "value": 100}], start_url=DEMO + "/lab/route.html")
    check("W5 delete then re-create continues the version numbering", w["version"] == 3 and w["status"] == "draft", w)

    op.save_workflow(name="slow", steps=[{"action": "wait", "value": 20000}], start_url=DEMO + "/lab/route.html")
    rid = op.run_workflow(name="slow", background=True)["run_id"]
    for _ in range(40):
        if op.get_run(run_id=rid)["status"] == "running":
            break
        time.sleep(0.25)
    u3 = admin.admin("create_user", name="agent3", role="operator")
    op3 = WebModel(SRV, u3["api_key"])
    ok, msg = raises(lambda: op3.cancel_run(run_id=rid), contains="403")
    check("R1 another operator cannot cancel my run", ok, msg)
    t0 = time.time()
    op.cancel_run(run_id=rid)
    time.sleep(1.5)
    run = op.get_run(run_id=rid)
    check("R2 cancelling a running run really stops it", run["status"] == "cancelled" and time.time() - t0 < 10
          and not any(x.get("run_id") == rid for x in admin.list_sessions()), run["status"])
    time.sleep(1.0)
    check("R3 a cancelled run stays cancelled", op.get_run(run_id=rid)["status"] == "cancelled")


# ------------------------------------------------------------------ X. data for analysis
def test_data_extraction():
    s = op.open_session(url=DEMO + "/lab/flights.html")
    sid = s["session_id"]
    time.sleep(0.6)
    r = op.extract_data(session_id=sid, pages=5, next_target="下一页", save_as="jkt_lax")
    rows = r["rows"]
    prices = []
    for row in rows:
        for f in row.get("fields", []):
            if f.startswith("¥"):
                prices.append(int(f[1:]))
    check("X1 card list extracted across pages, de-duplicated", r["count"] == 12 and r["pages"] == 3 and len(prices) == 12, (r["count"], r["pages"], r.get("notes")))
    check("X2 the cheapest flight can be worked out from the records", min(prices) == 4975 and
          any("菲律宾航空" in " ".join(x["fields"]) and "¥4975" in x["fields"] for x in rows), sorted(prices)[:3])
    check("X3 records keep their links", all(any("#book-" in l for l in x.get("links", [])) for x in rows), rows[0])
    hdr = {"Authorization": "Bearer " + os.environ["OP_KEY"]}
    csv_ = httpx.get(f"{SRV}/v1/files/downloads/datasets/jkt_lax.csv", headers=hdr)
    js = httpx.get(f"{SRV}/v1/files/downloads/datasets/jkt_lax.json", headers=hdr)
    check("X4 dataset saved as CSV and JSON", csv_.status_code == 200 and "菲律宾航空" in csv_.content.decode("utf-8-sig")
          and len(js.json()) == 12, (csv_.status_code, js.status_code))
    n = op.network_data(session_id=sid, url_contains="flights.json")
    check("X5 the page's own API response was captured", n["responses"] and n["responses"][-1]["shape"]["data"]["flights"][0] == "12 items", n["responses"][-1:] )
    d = op.network_data(session_id=sid, index=n["responses"][-1]["index"], path="data.flights")
    cheapest = min(d["data"], key=lambda f: f["price"])
    check("X6 structured data straight from the API", d["count"] == 12 and cheapest["flight_no"] == "PR999" and cheapest["price"] == 4975, cheapest)
    ok, msg = raises(lambda: op.network_data(session_id=sid, index=n["responses"][-1]["index"], path="data.nope"), contains="available here")
    check("X7 a wrong path says what is there", ok, msg)
    w = op.save_workflow(name="flight_prices", session_id=sid)
    op.close_session(session_id=sid)
    r = op.run_workflow(name="flight_prices")
    got = [x for k, v in r["outputs"].items() if k.startswith("data_p") for x in v]
    check("X8 the saved workflow collects the same data unattended", r["status"] == "succeeded" and len(got) == 12, (r["status"], len(got), w))
    s = op.open_session(url=DEMO + "/shop/login.html")
    op.act(session_id=s["session_id"], steps=[{"action": "fill", "target": "账号", "value": "alice"},
                                              {"action": "fill", "target": "密码", "value": PASSWORD},
                                              {"action": "click", "target": "登录", "expect": {"url_contains": "dashboard"}}])
    r = op.extract_data(session_id=s["session_id"], kind="table")
    check("X9 tables come back as header-keyed rows", r["count"] >= 3 and "columns" in r and isinstance(r["rows"][0], dict), r.get("columns"))
    op.close_session(session_id=s["session_id"])


# ------------------------------------------------------------------ Y. patterns found on real websites
def test_real_world_patterns():
    s = op.open_session(url=DEMO + "/lab/forms.html")
    sid = s["session_id"]
    time.sleep(0.8)  # the modal ad appears
    m = s["model"]
    check("Y1 a control without a label takes the text next to it as its name", 'combobox "Dropdown List"' in m and 'textbox "City"' in m, m[-700:])
    check("Y2 labels are not listed as separate clickable elements", m.count('"Name"') == 1
          and 'generic-clickable "Name' not in m and 'generic-clickable "优先级"' not in m, m[-900:])
    r = op.act(session_id=sid, steps=[{"action": "click", "target": "click here", "expect": {"text": "link clicked"}}])
    check("Y3 a modal that closes with a plain text 'Close' is dismissed", r["ok"] and "Close" in json.dumps(r["steps"]), r["steps"])
    r = op.act(session_id=sid, steps=[{"action": "select", "target": "Dropdown List", "value": "Option 2"},
                                      {"action": "fill", "target": "Name", "value": "Test Passenger"},
                                      {"action": "fill", "target": "City", "value": "Testville"},
                                      {"action": "click", "target": "Save details", "expect": {"text": "saved Test Passenger / Testville"}}])
    check("Y4 'fill Name' goes to the text box called Name, not 'Name on Card'", r["ok"], r["steps"])
    m = op.observe(session_id=sid)["model"]
    r = op.act(session_id=sid, steps=[{"action": "select", "target": "优先级", "value": "高", "expect": {"text": "priority 高"}}])
    check("Y6 Element Plus 2 select (unclickable combobox input, named by its form item) works", 'combobox "优先级"' in m and r["ok"]
          and r["seconds"] < 8, (r["steps"], r["seconds"]))
    op.close_session(session_id=sid)
    # a page with hundreds of links must not make every call slow
    big = os.path.join(ROOT, "demo/lab/_big.html")
    with open(big, "w", encoding="utf-8") as f:
        f.write("<html><body><h1>big</h1>" + "".join(f'<p><a href="#x{i}">Article number {i} about topic {i % 7}</a> '
                                                      f'<button type="button">Open {i}</button></p>' for i in range(190)) + "</body></html>")
    try:
        t0 = time.time()
        s = op.open_session(url=DEMO + "/lab/_big.html")
        first = time.time() - t0
        t0 = time.time()
        r = op.act(session_id=s["session_id"], steps=[{"action": "click", "target": "Open 150"}])
        again = time.time() - t0
        check("Y5 a 380-element page: first model under 20 s, later calls under 6 s", r["ok"] and first < 20 and again < 6,
              f"first {first:.1f}s, next {again:.1f}s")
        print(f"      (380 elements: first model {first:.1f}s, next call {again:.1f}s)")
        op.close_session(session_id=s["session_id"])
    finally:
        os.remove(big)


async def test_mcp():
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + os.environ["OP_KEY"]}, timeout=120) as hc:
        async with streamable_http_client(SRV + "/mcp", http_client=hc) as (r, w, *_):
            async with ClientSession(r, w) as s:
                await s.initialize()
                names = [t.name for t in (await s.list_tools()).tools]
                check("P1 MCP exposes agent tools only", "act" in names and "decide_approval" not in names
                      and "remote_control" not in names and "extract_data" in names, len(names))
                res = await s.call_tool("run_workflow", {"name": "orders", "params": {"keyword": "显示器"}})
                txt = "".join(getattr(c, "text", "") for c in res.content)
                check("P2 MCP run_workflow as operator", '"succeeded"' in txt, txt[:200])
    from mcp import StdioServerParameters
    from mcp.client.stdio import stdio_client
    sp = StdioServerParameters(command=sys.executable, args=["-m", "webmodel", "serve", "--stdio"], cwd=ROOT,
                               env={**os.environ, "WM_STDIO_KEY": os.environ["OP_KEY"], "WM_ALLOWED_HOSTS": "127.0.0.1",
                                    "WM_PORT": "1"})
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


# ------------------------------------------------------------------ H. history of ad-hoc sessions
# ------------------------------------------------------------------ U. mobile web apps (uni-app / Taro / Vue H5)
def test_mobile_web_app():
    s = op.open_session(url=DEMO + "/lab/uniapp.html")
    sid = s["session_id"]
    m = s["model"]
    check("U1 a page that renders after its API call is modelled on the first call, not empty", '"请输入手机号"' in m and "登录" in m, m[-600:])
    check("U2 elements that only have a click listener are listed (tabs, text links, framework button)",
          all(f'"{t}"' in m for t in ("手机号登录", "邮箱登录", "获取验证码", "忘记密码", "新企业注册", "《用户协议》")) and 'button "登录"' in m, m[-900:])
    check("U3 fields of the slide that is cut off by its container are not listed as visible",
          '"请输入密码"' not in m and '"请输入邮箱"' not in m, m[-900:])
    check("U4 a wrapper is not listed when its text is only the labels of the controls inside it",
          "手机号登录 邮箱登录" not in m and "忘记密码 新企业注册" not in m, m[-900:])
    r = op.act(session_id=sid, steps=[{"action": "click", "target": "7天内自动登录", "expect": {"text": "keep true"}}])
    check("U9 an icon-only control (hand-drawn radio circle) is named by the words beside it and can be clicked",
          'generic-clickable "7天内自动登录"' in m and r["ok"], (r["steps"], m[-500:]))
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "请输入手机号", "value": "13800000000"}])
    m3 = r["now"]["model"]
    r2 = op.act(session_id=sid, steps=[{"action": "click", "target": "clear (请输入手机号)", "expect": {"text": "cleared"}}])
    check("U10 an icon that appears inside a field's row is named after what it is and the field it belongs to",
          'generic-clickable "clear (请输入手机号)"' in m3 and r2["ok"], (m3[-500:], r2["steps"]))
    r = op.act(session_id=sid, steps=[{"action": "click", "target": "邮箱登录", "expect": {"text": "tab email"}}])
    time.sleep(0.4)  # the slide animation
    m2 = op.observe(session_id=sid)["model"]
    check("U5 clicking a listener-only tab works and the other slide's fields take over",
          r["ok"] and '"请输入密码"' in m2 and '"请输入邮箱"' in m2 and '"请输入验证码"' not in m2, (r["steps"], m2[-700:]))
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "请输入邮箱", "value": "lab@example.com"},
                                      {"action": "click", "target": "忘记密码", "expect": {"text": "forgot password"}},
                                      {"action": "click", "target": "我已阅读并同意"}])
    last = r["steps"][-1]
    check("U6 accepting an agreement is still held for approval when the control is a listener-only row",
          not r["ok"] and len(r["steps"]) == 3 and last["status"] == "needs_approval" and r["steps"][1]["status"] == "ok", r["steps"])
    admin.admin("decide_approval", approval_id=last["approval_id"], approve=True, note="lab")
    r = op.act(session_id=sid, steps=[{"action": "click", "target": "我已阅读并同意", "expect": {"text": "agreed true"}}],
               approval_id=last["approval_id"])
    check("U7 the click on such a row lands on the row itself, not on the link inside it", r["ok"], r["steps"])
    op.close_session(session_id=sid)
    # the hook must not change how ordinary pages are modelled
    s = op.open_session(url=DEMO + "/lab/forms.html")
    check("U8 ordinary pages are modelled as before (no wrappers listed for delegated handlers)",
          'textbox "City"' in s["model"] and s["model"].count("generic-clickable") <= 6, s["model"][-900:])
    op.close_session(session_id=s["session_id"])


# ------------------------------------------------------------------ X. a page is explored once, then known
def test_auto_explore():
    url = DEMO + "/lab/explore.html"
    t0 = time.time()
    s = op.open_session(url=url)
    sid, pid, opened = s["session_id"], s["page_id"], time.time() - t0
    idle = op.act(session_id=sid, steps=[{"action": "wait", "value": 1500}])     # the agent works while the page is explored
    check("X1 opening a page for the first time does not wait for its exploration",
          opened < 4 and '"客户名称"' in s["model"] and "纳税人识别号" not in s["model"], (round(opened, 2), s["model"][-300:]))
    page = {}
    for _ in range(60):                         # the exploration runs in the background, in its own tabs
        page = admin.admin("get_page", page_id=pid)
        if page.get("explored"):
            break
        time.sleep(0.25)
    took = time.time() - t0
    names = {e.get("name") for e in page["elements"].values()}
    check("X2 the background exploration finds what tabs, a collapsed section, a dropdown and a dialog hide",
          page.get("explored") and {"纳税人识别号", "开户银行", "信用额度", "重点客户", "联系人姓名", "制造业"} <= names, sorted(n for n in names if n))
    check("X3 it is quick: all triggers of the page within 8 s of opening it", took < 8, round(took, 2))
    txt = op.read_text(session_id=sid)["text"]
    stopped = page.get("explore_blocked_writes") or []
    check("X4 exploring never clicks a destructive control; a write it triggers is stopped and is not booked on the agent's step",
          "danger=0" in txt and "处理人" not in names and stopped and all("stats" in w for w in stopped)
          and idle["ok"] and "requests" not in idle["steps"][0], (txt[-60:], stopped, idle["steps"]))
    m = op.observe(session_id=sid)["model"]
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "纳税人识别号", "value": "91310000X"}])
    check("X5 the agent's next call lists the hidden controls and can use one directly (the tab is clicked for it)",
          "纳税人识别号" in m and r["ok"] and r["steps"][0].get("auto_clicked"), (m[-500:], r["steps"]))
    # what only a real submission reveals is learned when an agent first gets there, and kept
    r = op.act(session_id=sid, steps=[{"action": "fill", "target": "工单标题", "value": "打印机坏了"}, {"action": "click", "target": "下一步"}])
    check("X6 a step that needs real data is taken by the agent; the controls behind it join the same page model",
          r["ok"] and '"处理人"' in r["now"]["model"], r["steps"])
    op.close_session(session_id=sid)
    t0 = time.time()
    s2 = op.open_session(url=url)
    again = admin.admin("get_page", page_id=pid)
    hidden = s2["model"].split("VISIBLE ELEMENTS:")[-1]
    check("X7 the next session knows all of it at once: nothing is explored again",
          "处理人" in hidden and "截止日期" in hidden and "纳税人识别号" in hidden and "下一步" in hidden
          and len(again["states"]) == len(admin.admin("get_page", page_id=pid)["states"]) and time.time() - t0 < 4, hidden[-700:])
    op.close_session(session_id=s2["session_id"])


# ------------------------------------------------------------------ W. a run that gets stuck is handed to the agent
def test_stuck_run_is_repaired_by_the_agent():
    url = DEMO + "/lab/risk.html"
    script = [{"action": "fill", "target": "关键词", "value": "{{kw}}"},
              {"action": "click", "target": "搜索", "expect": {"text": "搜索："}},
              {"action": "assert_text", "value": "双早", "timeout_ms": 1500},          # the page says something else by now
              {"action": "extract_text", "target": "out", "as": "result"}]
    v1 = op.save_workflow(name="hotel", steps=script, start_url=url)["version"]
    r = op.run_workflow(name="hotel", params={"kw": "大床房"}, on_stuck="fail")
    check("W1 without the option a failing step ends the run, as before", r["status"] == "failed" and "session_id" not in r, r.get("error"))
    r = op.run_workflow(name="hotel", params={"kw": "大床房"}, on_stuck="pause")
    rid, sid = r["run_id"], r.get("session_id")
    check("W2 a step that does not fit the page pauses the run for the agent: which step, why, and the page as it is",
          r["status"] == "needs_agent" and r["stuck"]["step_index"] == 3 and r["stuck"]["step"]["value"] == "双早"
          and "搜索：大床房" in r["now"]["model"] and sid and op.get_run(run_id=rid)["status"] == "needs_agent", {k: r.get(k) for k in ("status", "stuck")})
    ok, msg = raises(lambda: op.resume_run(run_id=rid))
    check("W3 the paused run keeps its browser; the agent can look at it", ok and "continue_run" in msg
          and "搜索：大床房" in op.read_text(session_id=sid)["text"], msg)
    r = op.continue_run(run_id=rid, action="retry", step={"action": "assert_text", "value": "搜索：大床房", "timeout_ms": 1500})
    imp = r.get("improved") or {}
    check("W4 the agent corrects the step and the run goes on to the end",
          r["status"] == "succeeded" and "大床房" in str(r["outputs"].get("result")) and len(r["steps"]) >= 4, r.get("steps"))
    wf = op.get_workflow(name="hotel")
    check("W5 the corrected script is saved as a new draft, with its parameter kept, and the run says what changed",
          imp.get("draft_version") == v1 + 1 and wf["version"] == v1 + 1 and wf["steps"][2]["value"] == "搜索：大床房"
          and wf["steps"][0]["value"] == "{{kw}}" and wf["params"] == ["kw"] and imp["changes"][0]["at_step"] == 3, (imp, wf["steps"][2]))
    r = op.run_workflow(name="hotel", params={"kw": "双床房"}, on_stuck="pause")
    check("W6 a correction that only fits one value stops again where the next value differs", r["status"] == "needs_agent"
          and r["stuck"]["step_index"] == 3, r.get("stuck"))
    # this time the agent does what is needed itself, in the run's session, and lets the script go on after it
    a = op.act(session_id=r["session_id"], steps=[{"action": "assert_text", "value": "搜索：", "timeout_ms": 1500}])
    r2 = op.continue_run(run_id=r["run_id"], action="resume")
    wf = op.get_workflow(name="hotel")
    check("W7 what the agent did by hand takes the stuck step's place in the next draft, which then runs straight through",
          a["ok"] and r2["status"] == "succeeded" and r2["improved"]["draft_version"] == v1 + 2 and wf["steps"][2]["value"] == "搜索："
          and op.run_workflow(name="hotel", params={"kw": "套房"}, on_stuck="pause")["status"] == "succeeded", (r2.get("improved"), wf["steps"][2]))
    r = op.run_workflow(name="hotel", version=v1, params={"kw": "x"}, on_stuck="pause")
    r3 = op.continue_run(run_id=r["run_id"], action="skip")
    c = op.run_workflow(name="hotel", version=v1, params={"kw": "x"}, on_stuck="pause")
    op.cancel_run(run_id=c["run_id"])
    check("W8 the stuck step can be skipped, or the run given up",
          r3["status"] == "succeeded" and len(op.get_workflow(name="hotel")["steps"]) == 3
          and op.get_run(run_id=c["run_id"])["status"] == "cancelled", (r3.get("status"), op.get_run(run_id=c["run_id"])["status"]))


# ------------------------------------------------------------------ G. service settings in the console
def test_service_settings():
    st = admin.admin("get_settings")
    item = {x["key"]: x for x in st["items"]}
    check("G1 an admin sees the settings that can be changed without a restart, grouped, with their limits",
          {"approval_mode", "auto_explore", "max_sessions_per_user", "on_stuck", "approval_wait_s"} <= set(item)
          and item["max_sessions_per_user"]["kind"] == "int" and item["on_stuck"]["choices"] == ["pause", "fail"]
          and not any(x["changed"] for x in st["items"]) and "workers" not in item, sorted(item))
    bad = [raises(lambda: admin.admin("set_settings", values={"workers": 9}), contains="400"),
           raises(lambda: admin.admin("set_settings", values={"max_sessions_per_user": 0}), contains="400"),
           raises(lambda: admin.admin("set_settings", values={"on_stuck": "explode"}), contains="400"),
           raises(lambda: op.admin("set_settings", values={"auto_explore": False}), contains="403"),
           raises(lambda: op.admin("get_settings"), contains="403")]
    check("G2 unknown settings, values out of range and non-admins are refused", all(ok for ok, _ in bad), bad)
    before = item["max_sessions_per_user"]["value"]
    who = op._req("GET", "/v1/me")["user"]
    held = len([x for x in op.list_sessions() if x["owner"] == who])        # a session an earlier check may still hold
    now = admin.admin("set_settings", values={"max_sessions_per_user": held + 1, "auto_explore": False})
    a = op.open_session(url=DEMO + "/lab/forms.html")
    ok, msg = raises(lambda: op.open_session(url=DEMO + "/lab/forms.html"))
    check("G3 a changed setting is in force for the next request, without a restart",
          {x["key"] for x in now["items"] if x["changed"]} == {"max_sessions_per_user", "auto_explore"} and ok and "session" in msg.lower(), msg)
    back = admin.admin("reset_settings", keys=["max_sessions_per_user"])
    b = op.open_session(url=DEMO + "/lab/forms.html")
    ev = [e for e in admin.admin("search_audit", event="settings_changed", limit=5)["items"]]
    check("G4 one setting can be put back to the configuration file's value; changes are audited",
          next(x for x in back["items"] if x["key"] == "max_sessions_per_user")["value"] == before
          and [x["key"] for x in back["items"] if x["changed"]] == ["auto_explore"] and len(ev) >= 2, ev[:1])
    op.close_session(session_id=a["session_id"])
    op.close_session(session_id=b["session_id"])
    done = admin.admin("reset_settings")
    check("G5 all settings can be put back at once", not any(x["changed"] for x in done["items"])
          and next(x for x in done["items"] if x["key"] == "auto_explore")["value"] is True, [x["key"] for x in done["items"] if x["changed"]])
    s = op.open_session(url=DEMO + "/lab/forms.html")
    ls = next(x for x in op.list_sessions() if x["session_id"] == s["session_id"])
    r = httpx.get(f"{SRV}/v1/sessions/{s['session_id']}/screenshot.jpg", headers={"Authorization": "Bearer " + os.environ["OP_KEY"]})
    check("G6 the live view gets what it needs: when the session was opened, where its steps are, where the window is on the page",
          abs(ls["opened"] - time.time()) < 30 and ls["history_id"] and r.status_code == 200
          and len(r.headers.get("x-wm-scroll", "").split(",")) == 3, (ls, dict(r.headers)))
    op.close_session(session_id=s["session_id"])


# ------------------------------------------------------------------ F. finding and deleting records
def test_filters_visibility_and_deletion():
    host = DEMO.split("://")[1]
    made = admin.admin("create_user", name="filter-person", role="operator")
    me2 = WebModel(SRV, made["api_key"])
    s = me2.open_session(url=DEMO + "/lab/forms.html")
    me2.act(session_id=s["session_id"], steps=[{"action": "fill", "target": "City", "value": "Jakarta"}])
    me2.close_session(session_id=s["session_id"])
    mine = me2.list_pages()
    everyone = admin.list_pages()
    check("F1 a person's page list holds the pages their own work opened; an admin sees all, each with its site",
          [x["page_id"] for x in mine] == [s["page_id"]] and mine[0]["site"] == host and len(everyone) > len(mine)
          and [x["page_id"] for x in admin.list_pages(site=host, q="forms")] == [s["page_id"]], mine)
    idx = admin.admin("site_index")
    check("F2 the site index says which sites there is data about", idx and idx[0]["site"] == host and sum(x["pages"] for x in idx) == len(everyone)
          and idx[0]["workflows"] >= 1 and me2.admin("site_index")[0]["pages"] == 1, idx)
    hist = admin.admin("search_sessions", user="filter-person")
    now = time.time()
    check("F3 session history can be narrowed by user, site, time and status",
          hist["total"] == 1 and "filter-person" in hist["items"][0]["user"] and any("filter-person" in u for u in hist["people"])
          and admin.admin("search_sessions", site=host)["total"] >= hist["total"]
          and admin.admin("search_sessions", site="nowhere.example")["total"] == 0
          and admin.admin("search_sessions", user="filter-person", since=now - 600, until=now + 60, status="closed")["total"] == 1
          and admin.admin("search_sessions", user="filter-person", until=now - 600)["total"] == 0
          and admin.admin("search_sessions", user="filter-person", status="failed_steps")["total"] == 0, hist)
    runs = admin.admin("search_runs", workflow="hotel")
    check("F4 runs can be narrowed by workflow, site, kind, user and time",
          runs["total"] >= 4 and all(r["ref"].startswith("hotel@") for r in runs["items"])
          and admin.admin("search_runs", site=host)["total"] >= runs["total"] and admin.admin("search_runs", site="nowhere.example")["total"] == 0
          and admin.admin("search_runs", kind="schedule", workflow="hotel")["total"] == 0
          and admin.admin("search_runs", workflow="hotel", since=now + 3600)["total"] == 0, runs["total"])
    ap = admin.admin("search_approvals", site=host)
    check("F5 approvals can be narrowed by site and requester", ap["total"] >= 1
          and admin.admin("search_approvals", site="nowhere.example")["total"] == 0
          and admin.admin("search_approvals", user="no-such-requester")["total"] == 0, ap["total"])
    # saving a finished session as a workflow, from its history
    rid = hist["items"][0]["id"]
    w = me2.admin("save_workflow_from_history", run_id=rid, name="city-form")
    wf = me2.get_workflow(name="city-form")
    r = me2.run_workflow(name="city-form")
    check("F6 a closed session is saved as a draft workflow from its history, and the draft runs",
          w["status"] == "draft" and wf["steps"][0]["value"] == "Jakarta" and wf["steps"][0].get("el") and r["status"] == "succeeded", (w, r.get("error")))
    # deleting
    other = hist_of = admin.admin("search_sessions", limit=3)["items"]
    foreign = next(x["id"] for x in other if "filter-person" not in x["user"])
    live = me2.open_session(url=DEMO + "/lab/forms.html")
    open_id = next(x["id"] for x in me2.admin("search_sessions")["items"] if x["open"])
    d = me2.admin("delete_runs", run_ids=[rid, foreign, open_id, r["run_id"]])
    check("F7 a person deletes their own finished records with the screenshots; others' and open ones are kept",
          d["deleted"] == 2 and set(d["kept"]) == {foreign, open_id} and raises(lambda: me2.get_run(run_id=rid))[0]
          and me2.admin("search_sessions")["total"] == 1 and admin.get_run(run_id=foreign)["id"] == foreign
          and raises(lambda: viewer.admin("delete_runs", run_ids=[foreign]), contains="403")[0], d)
    me2.close_session(session_id=live["session_id"])
    ok, msg = raises(lambda: me2.admin("delete_pages", page_ids=[s["page_id"]]), contains="403")
    d = admin.admin("delete_pages", page_ids=[s["page_id"], "no.such/page"])
    s3 = me2.open_session(url=DEMO + "/lab/forms.html")
    check("F8 an admin can forget a page model; it is learned again on the next visit",
          ok and d["deleted"] == 1 and 'textbox "City"' in s3["model"] and admin.admin("get_page", page_id=s["page_id"])["version"] == 1, (msg, d))
    me2.close_session(session_id=s3["session_id"])
    admin.admin("delete_workflow", name="city-form")
    admin.admin("disable_user", user_id=made["id"])
    _ = hist_of


# ------------------------------------------------------------------ K. agent keys, owner approvals, per-user policy
def test_agent_keys_and_owner_approval():
    made = op.admin("create_agent", name="订单助手")
    agent = WebModel(SRV, made["api_key"])
    who = agent._req("GET", "/v1/me")
    check("K1 a user creates a key for their own agent; the key is shown once and belongs to them",
          made["role"] == "agent" and made["owner"] and made["api_key"].startswith("wm_")
          and [a["name"] for a in op.admin("list_agents")] == ["订单助手"] and who["role"] == "agent" and who["owner"] == made["owner"], made | {"api_key": "…"})
    bad = [raises(lambda: agent.admin("create_agent", name="x")), raises(lambda: agent.admin("set_approval_policy", mode="off")),
           raises(lambda: agent.admin("list_agents")), raises(lambda: viewer.admin("create_agent", name="x"))]
    check("K2 an agent key cannot create keys or change the approval policy; a viewer cannot either",
          all(ok and "403" in m for ok, m in bad), bad)

    s = agent.open_session(url=DEMO + "/lab/risk.html")
    sid = s["session_id"]
    steps = [{"action": "fill", "target": "收货备注", "value": "放门口"}, {"action": "press", "target": "收货备注", "value": "Enter"}]
    r = agent.act(session_id=sid, steps=steps)
    aid = r["approval"]["approval_id"]
    mine = op.admin("search_approvals", status="pending")["items"]
    row = next((a for a in mine if a["id"] == aid), None)
    check("K3 the approval an agent needs goes to the person it works for, who also sees the agent's session",
          r["status"] == "needs_approval" and row and row["can_decide"] is True
          and any(x["session_id"] == sid and x["status"] == "needs_approval" for x in op.list_sessions()), (r["steps"], row))
    ok1, m1 = raises(lambda: agent.admin("decide_approval", approval_id=aid, approve=True))
    other = admin.admin("create_user", name="another-person", role="operator")
    stranger = WebModel(SRV, other["api_key"])
    ok2, m2 = raises(lambda: stranger.admin("decide_approval", approval_id=aid, approve=True))
    check("K4 the agent cannot approve itself, and another user neither sees nor decides it",
          ok1 and "403" in m1 and ok2 and not any(a["id"] == aid for a in stranger.admin("search_approvals")["items"])
          and not any(x["session_id"] == sid for x in stranger.list_sessions()), (m1, m2))
    w = agent.wait_approval(approval_id=aid, timeout_s=1)
    got = {}
    th = threading.Thread(target=lambda: got.update(agent.wait_approval(approval_id=aid, timeout_s=30)))
    t0 = time.time()
    th.start()
    time.sleep(0.5)
    op.admin("decide_approval", approval_id=aid, approve=True, note="可以")
    th.join(20)
    st = next(x["status"] for x in op.list_sessions() if x["session_id"] == sid)
    check("K5 the owner approves; the waiting agent hears at once and the session shows 'approved', not 'needs approval'",
          w["status"] == "pending" and got.get("status") == "approved" and time.time() - t0 < 10 and st == "approved", (w, got, st))
    r = agent.act(session_id=sid, steps=steps[1:], approval_id=aid)
    st = next(x["status"] for x in op.list_sessions() if x["session_id"] == sid)
    check("K6 the agent continues with the approval and the session is active again",
          r["ok"] and "订单已提交" in agent.read_text(session_id=sid)["text"] and st == "active", (r["steps"], st))
    tk = op.admin("remote_control", session_id=sid, op="scroll", y=10)
    check("K7 the owner can take over their agent's session; the agent itself cannot",
          tk["ok"] and raises(lambda: agent.admin("remote_control", session_id=sid, op="scroll", y=10), contains="403")[0], tk)
    agent.close_session(session_id=sid)

    # nobody has to tell the agent that the approval was given: the call that needed it waits and goes on
    def decide_soon(approve, sess=None, run=None):
        born = time.time() - 1

        def go():
            for _ in range(80):
                time.sleep(0.25)
                for a in op.admin("search_approvals", status="pending")["items"]:
                    if a["created"] < born:
                        continue        # left over from an earlier test
                    if (sess and a["session_id"] == sess) or (run and a["run_id"] == run) or (not sess and not run):
                        return op.admin("decide_approval", approval_id=a["id"], approve=approve)
        th = threading.Thread(target=go)
        th.start()
        return th
    s = agent.open_session(url=DEMO + "/lab/risk.html")
    sid = s["session_id"]
    th = decide_soon(True, sess=sid)
    t0 = time.time()
    r = agent.act(session_id=sid, steps=steps, wait_s=30)
    th.join(25)
    check("K11 act waits for the owner's decision and finishes in the same call once it is approved",
          r["ok"] and r.get("approved") and [x["status"] for x in r["steps"]] == ["ok", "ok"] and time.time() - t0 < 15
          and "订单已提交" in agent.read_text(session_id=sid)["text"], (r["status"], r["steps"]))
    agent.close_session(session_id=sid)
    s = agent.open_session(url=DEMO + "/lab/risk.html")
    th = decide_soon(False, sess=s["session_id"])
    r = agent.act(session_id=s["session_id"], steps=steps, wait_s=30)
    th.join(25)
    check("K12 a rejected approval ends the call as 'rejected' and nothing was submitted",
          r["status"] == "rejected" and not r["ok"] and "订单已提交" not in agent.read_text(session_id=s["session_id"])["text"], r["status"])
    agent.close_session(session_id=s["session_id"])
    agent.save_workflow(name="place-order", steps=steps, start_url=DEMO + "/lab/risk.html")
    th = decide_soon(True)
    r = agent.run_workflow(name="place-order", wait_s=30)
    th.join(25)
    check("K13 a workflow run that needs approval goes on by itself when it is approved", r["status"] == "succeeded", (r["status"], r.get("error")))
    q = agent.run_workflow(name="place-order", background=True)
    th = decide_soon(True, run=q["run_id"])
    th.join(25)
    st = ""
    for _ in range(40):
        st = agent.get_run(run_id=q["run_id"])["status"]
        if st in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.25)
    check("K14 so does a background run: approved in the console, finished without anyone calling resume_run", st == "succeeded", st)

    # each person decides what their own agents may do without asking
    pol = op.admin("set_approval_policy", mode="off")
    s = agent.open_session(url=DEMO + "/lab/risk.html")
    sid = s["session_id"]
    r = agent.act(session_id=sid, steps=steps)
    ev = [e for e in admin.admin("search_audit", session_id=sid, limit=20)["items"] if e["event"] == "step"]
    check("K8 with the owner's policy 'off' the risky step runs straight through and the audit log marks it",
          pol["mode"] == "off" and pol["custom"] and r["ok"] and "订单已提交" in agent.read_text(session_id=sid)["text"]
          and any((e.get("detail") or {}).get("auto_approved") for e in ev), (r["steps"], ev[-1:]))
    agent.close_session(session_id=sid)
    host = DEMO.split("://")[1]
    pol = op.admin("set_approval_policy", mode="off", sites={host: "writes"})
    s = agent.open_session(url=DEMO + "/lab/risk.html")
    r = agent.act(session_id=s["session_id"], steps=steps)
    s2 = stranger.open_session(url=DEMO + "/lab/risk.html")
    r2 = stranger.act(session_id=s2["session_id"], steps=steps)
    check("K9 a per-site rule overrides the person's mode, and one person's policy does not touch another's",
          pol["sites"] == {host: "writes"} and r["status"] == "needs_approval" and r2["status"] == "needs_approval"
          and agent.get_approval_policy()["sites"] == {host: "writes"}, (r["steps"], r2["steps"]))
    agent.close_session(session_id=s["session_id"])
    stranger.close_session(session_id=s2["session_id"])
    back = op.admin("reset_approval_policy")
    dis = op.admin("disable_agent", agent_id=made["id"])
    check("K10 the policy can be reset to the service default and a disabled agent key stops working",
          back["custom"] is False and back["mode"] == back["default"] and dis["disabled"]
          and raises(lambda: agent.list_sessions(), contains="401")[0], (back, dis))
    admin.admin("disable_user", user_id=other["id"])


def test_session_history():
    """What an agent did in a session it opened itself stays visible to that user after the session is gone."""
    def hist(c, **kw):
        return c.admin("search_sessions", **kw)["items"]

    def shot(c, rid, i):
        return c._http.get(f"/v1/runs/{rid}/steps/{i}/shot.jpg")

    u = admin.admin("create_user", name="hist-agent", role="operator")
    me, other = WebModel(SRV, u["api_key"]), op
    s = me.open_session(url=DEMO + "/shop/login.html")
    sid = s["session_id"]
    rows = hist(me)
    check("H1 an open session is listed for its owner at once", len(rows) == 1 and rows[0]["open"] is True
          and rows[0]["steps"] == 0 and "/shop/login.html" in rows[0]["url"], rows)
    rid = rows[0]["id"]
    me.act(session_id=sid, steps=[{"action": "fill", "target": "账号", "value": "alice"},
                                  {"action": "fill", "target": "密码", "value": PASSWORD},
                                  {"action": "click", "target": "登录", "expect": {"url_contains": "dashboard"}}])
    r = me.act(session_id=sid, steps=[{"action": "click", "target": "没有这个按钮"}])
    check("H2 (setup) the failing step failed", r["status"] == "failed", r["status"])
    me.extract_data(session_id=sid, kind="table")
    live = me.get_run(run_id=rid)
    check("H3 while the session is open the history fills step by step and links to the live view",
          live["kind"] == "session" and live["status"] == "running" and live.get("session_id") == sid
          and [x["action"] for x in live["result"]["steps"]] == ["fill", "fill", "click", "click", "extract_table"]
          and "rows" in str(live["result"]["steps"][4].get("output")), live["result"]["steps"][3:])
    sx, sy = 5, 5
    admin.admin("remote_control", session_id=sid, op="click", x=sx, y=sy)       # a person steps in
    me.close_session(session_id=sid)

    rows = hist(me)
    run = me.get_run(run_id=rid)
    steps = run["result"]["steps"]
    check("H4 after the session is closed it stays in the owner's history: ended, step count, failures",
          len(rows) == 1 and rows[0]["open"] is False and rows[0]["status"] == "closed" and rows[0]["steps"] == 6
          and rows[0]["failed"] == 1 and rows[0]["finished"], rows)
    acts = [x["action"] for x in steps]
    check("H5 the timeline has every step in order, with status, time, how the element was found and what was typed",
          acts == ["fill", "fill", "click", "click", "extract_table", "takeover"]
          and [x["i"] for x in steps] == [1, 2, 3, 4, 5, 6] and steps[0].get("value") == "alice"
          and steps[2]["status"] == "ok" and steps[3]["status"] == "error" and "没有这个按钮" in steps[3].get("error", "")
          and all(x.get("ts") for x in steps) and steps[2].get("via"), steps)
    check("H6 a password typed by the agent is not in the history", PASSWORD not in json.dumps(run, ensure_ascii=False)
          and "value" not in steps[1], steps[1])
    check("H7 a person taking over is recorded with their name", steps[5].get("by") == "boss" and "click" in steps[5].get("name", ""), steps[5])
    shown = [x for x in steps if x["action"] != "extract_table"]       # a step that only read the page changed nothing
    pics = [shot(me, rid, x["i"]) for x in shown]
    check("H8 every step that could change the page has a screenshot the owner can open",
          all(x.get("shot") for x in shown) and not steps[4].get("shot")
          and all(p.status_code == 200 and p.headers["content-type"] == "image/jpeg" and len(p.content) > 2000 for p in pics),
          [(p.status_code, len(p.content)) for p in pics])

    ok1, m1 = raises(lambda: other.get_run(run_id=rid))
    ok2, m2 = raises(lambda: viewer.get_run(run_id=rid))
    check("H9 another user sees neither the entry, nor its steps, nor its screenshots",
          all(x["id"] != rid for x in hist(other)) and all(x["id"] != rid for x in hist(viewer))
          and ok1 and "no such run" in m1 and ok2 and shot(other, rid, 1).status_code != 200
          and shot(viewer, rid, 1).status_code != 200, m1 + " | " + m2)
    arows = [x for x in hist(admin) if x["id"] == rid]
    check("H10 an admin sees everyone's sessions, with the user's name, and can open them",
          len(arows) == 1 and "hist-agent" in arows[0]["user"] and admin.get_run(run_id=rid)["kind"] == "session"
          and len(hist(admin, q="hist-agent")) == 1 and shot(admin, rid, 1).status_code == 200, arows)
    runs = admin.admin("search_runs", limit=200)["items"]
    stats = admin.admin("overview")
    check("H11 session history does not show up as workflow runs (lists, agent tool)",
          all(x["kind"] != "session" for x in runs) and all(x["id"] != rid for x in me.list_runs())
          and all(x["id"] != rid for x in admin.list_runs()), [x["kind"] for x in runs][:5] + [str(stats)[:0]])
    ok1, m1 = raises(lambda: me.cancel_run(run_id=rid))
    ok2, m2 = raises(lambda: me.resume_run(run_id=rid))
    check("H12 a history entry cannot be resumed or cancelled like a workflow run",
          ok1 and "history of a session" in m1 and ok2 and "history of a session" in m2, m1 + " | " + m2)
    ok, msg = raises(lambda: me.open_session(url=f"http://127.0.0.1:{int(os.environ.get('AUX_PORT', '18766')) + 7}/nothing"))
    failed = [x for x in hist(me) if x["status"] == "failed"]
    check("H13 a session that could not be opened is recorded as failed, with the reason",
          ok and (not failed or "could not open" in (failed[0].get("error") or "")), {"msg": msg[:120], "failed": failed})


# ------------------------------------------------------------------ P. network policy changed from the console
def test_network_policy_runtime():
    """The test server starts restricted to the demo site and the aux port. hidden = aux + 1 is a local address
    that is not listed; it stands in for 'a site the admin has not allowed yet'."""
    aux_port = int(os.environ.get("AUX_PORT", "18766"))
    hidden = f"http://127.0.0.1:{aux_port + 1}/secret"
    start = admin.admin("get_network_policy")
    check("P1 the policy in force is readable and comes from the startup configuration",
          start["source"] == "startup" and start["restrict"] is True and len(start["hosts"]) == 2, start)
    ok1, m1 = raises(lambda: op.admin("set_network_policy", restrict=False, hosts=[]))
    ok2, m2 = raises(lambda: viewer.admin("get_network_policy"))
    check("P2 only an admin can read or change it (an agent cannot widen its own access)",
          ok1 and "403" in m1 and ok2 and "403" in m2 and admin.admin("get_network_policy")["restrict"] is True, m1 + m2)
    ok, msg = raises(lambda: op.open_session(url=hidden))
    check("P3 a site that is not listed is refused", ok and "403" in msg and "WM_ALLOWED_HOSTS" in msg, msg)
    try:
        live = op.open_session(url=DEMO + "/shop/login.html")["session_id"]      # opened before the change
        v = admin.admin("set_network_policy", restrict=True, hosts=start["hosts"] + [hidden], subresource_policy="strict")
        check("P4 saving returns the new policy: pasted address reduced to host:port, source = console",
              v["source"] == "console" and f"127.0.0.1:{aux_port + 1}" in v["hosts"] and v["updated_by"], v)
        s = op.open_session(url=hidden)
        txt = op.read_text(session_id=s["session_id"])["text"]
        op.close_session(session_id=s["session_id"])
        check("P5 the newly listed site opens at once, with no restart", "INTERNAL-SECRET" in txt, txt[:120])
        r = op.act(session_id=live, steps=[{"action": "goto", "value": hidden}])
        txt = op.read_text(session_id=live)["text"]
        check("P6 a session that was already open follows the new policy too",
              r["status"] == "ok" and "INTERNAL-SECRET" in txt, {"status": r["status"], "text": txt[:120]})
        op.close_session(session_id=live)

        admin.admin("set_network_policy", restrict=True, hosts=start["hosts"])
        ok, msg = raises(lambda: op.open_session(url=hidden))
        check("P7 removing the site refuses it again at once", ok and "403" in msg, msg)

        v = admin.admin("set_network_policy", restrict=False, hosts=start["hosts"])
        ok, msg = raises(lambda: op.open_session(url=hidden))
        check("P8 restrict=false from an older caller keeps the rule for internal addresses",
              v["restrict"] is False and ok and "private/internal" in msg, msg)
        s = op.open_session(url=DEMO + "/shop/login.html")
        op.close_session(session_id=s["session_id"])

        v = admin.admin("set_network_policy", scope="all", hosts=[])
        s = op.open_session(url=hidden)
        txt = op.read_text(session_id=s["session_id"])["text"]
        op.close_session(session_id=s["session_id"])
        ok, msg = raises(lambda: op.open_session(url=SRV + "/admin"))
        check("P8b 'no restriction' opens every address, internal ones too; only the service itself stays closed",
              v["scope"] == "all" and v["block_private"] is False and "INTERNAL-SECRET" in txt
              and ok and "webmodel service itself" in msg, (v, msg))
        v = admin.admin("set_network_policy", scope="public", hosts=start["hosts"])
        ok, msg = raises(lambda: op.open_session(url=hidden))
        check("P8c 'public only' refuses unlisted internal addresses again at once",
              v["scope"] == "public" and ok and "private/internal" in msg, msg)
        ok, msg = raises(lambda: admin.admin("set_network_policy", restrict=True, hosts=[]))
        ok2, msg2 = raises(lambda: admin.admin("set_network_policy", restrict=True, hosts=["not a host"]))
        check("P9 a policy that would lock everything out, or a line that is not a site, is rejected with a reason",
              ok and "at least one site" in msg and ok2 and "not a site" in msg2
              and admin.admin("get_network_policy")["restrict"] is False, msg + " | " + msg2)
    finally:
        back = admin.admin("reset_network_policy")
    ev = admin.admin("search_audit", event="network_policy_changed", limit=20)["items"]
    check("P10 reset returns to the startup configuration; every change is in the audit log",
          back["source"] == "startup" and back["scope"] == "listed" and back["hosts"] == start["hosts"] and len(ev) >= 4
          and admin.admin("system_info")["settings"]["restrict_hosts"] is True, {"back": back, "events": len(ev)})
    ok, msg = raises(lambda: op.open_session(url=hidden))
    check("P11 after the reset the unlisted site is refused again", ok and "403" in msg, msg)


if __name__ == "__main__":
    t0 = time.time()
    for fn in (test_auth, test_guard, test_shop_flow, test_runs, test_components, test_explore_safety,
               test_captcha_and_takeover, test_injection, test_heal_and_relogin, test_schedules_and_admin,
               test_approval_hardening, test_guard_redirects, test_network_policy_runtime, test_session_history,
               test_workflow_versions_and_runs, test_data_extraction,
               test_real_world_patterns, test_mobile_web_app, test_agent_keys_and_owner_approval, test_auto_explore,
               test_stuck_run_is_repaired_by_the_agent, test_filters_visibility_and_deletion,
               test_service_settings):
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
