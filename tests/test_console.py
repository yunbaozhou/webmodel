"""End-to-end test of the admin console (/admin) in a real browser.

Runs after tests/test_production.py against the same server (see tests/run_all.sh): it needs the workflows, runs and
page models those tests leave behind, and creates what it needs on top (a pending approval, a run with screenshots).

  WM_URL=http://127.0.0.1:18800 DEMO=http://127.0.0.1:18765 ADMIN_KEY=... OP_KEY=... VIEW_KEY=... python tests/test_console.py
  SHOTS=/tmp/console-shots   also saves a screenshot of every screen
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from playwright.sync_api import sync_playwright  # noqa: E402

from webmodel.analyzer import chrome_path  # noqa: E402
from webmodel.client import WebModel  # noqa: E402

SRV = os.environ.get("WM_URL", "http://127.0.0.1:8800")
DEMO = os.environ.get("DEMO", "http://127.0.0.1:8765")
SHOTS = os.environ.get("SHOTS")
admin = WebModel(SRV, os.environ["ADMIN_KEY"])
op = WebModel(SRV, os.environ["OP_KEY"])
results: list[tuple[str, bool]] = []
errors: list[str] = []


def check(label, cond, extra=""):
    results.append((label, bool(cond)))
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + (f"   {str(extra)[:240]}" if extra and not cond else ""))
    return cond


def shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=os.path.join(SHOTS, name + ".png"))


def sign_in(page, key, lang="zh-Hant", theme="dark"):
    page.goto(SRV + "/admin")
    page.evaluate("([l, t]) => { localStorage.setItem('wm.lang', l); localStorage.setItem('wm.theme', t); sessionStorage.clear(); }",
                  [lang, theme])
    page.goto(SRV + "/admin")
    page.fill("input[type=password]", key)
    page.click("button[type=submit]")
    page.wait_for_selector(".shell")


def go(page, path, wait=None):
    page.evaluate("p => { location.hash = '#/' + p }", path)
    if wait:
        page.wait_for_selector(wait, timeout=10000)
    page.wait_for_timeout(350)


def seed():
    """A pending approval on a live session, and a finished run with per-step screenshots."""
    s = op.open_session(url=DEMO + "/lab/risk.html")
    r = op.act(session_id=s["session_id"], steps=[{"action": "fill", "target": "退款金额", "value": "25"},
                                                 {"action": "click", "target": "提交退款"}])
    aid = r["approval"]["approval_id"]
    if not any(w["name"] == "flight_prices" for w in op.list_workflows()):
        f = op.open_session(url=DEMO + "/lab/flights.html")
        time.sleep(0.6)
        op.extract_data(session_id=f["session_id"], pages=3, next_target="下一页", save_as="jkt_lax")
        op.save_workflow(name="flight_prices", session_id=f["session_id"])
        op.close_session(session_id=f["session_id"])
    run = op.run_workflow(name="flight_prices")
    return s["session_id"], aid, run["run_id"]


def main():
    sid, aid, rid = seed()
    with sync_playwright() as pw:
        exe = chrome_path()
        browser = pw.chromium.launch(headless=True, **({"executable_path": exe} if exe else {}))
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error"
                and "Failed to load resource" not in m.text else None)

        # ---- sign in
        page.goto(SRV + "/admin")
        page.fill("input[type=password]", "wm_not-a-real-key")
        page.click("button[type=submit]")
        page.wait_for_timeout(600)
        check("C1 a wrong key is refused with an explanation", page.locator(".signin").count() == 1
              and page.locator(".signin p").nth(1).inner_text() != "")
        shot(page, "00-signin")
        sign_in(page, os.environ["ADMIN_KEY"])
        csp = page.request.get(SRV + "/admin").headers.get("content-security-policy", "")
        check("C2 console is served with a strict content security policy", "default-src 'self'" in csp and "frame-ancestors 'none'" in csp, csp)

        # ---- overview
        page.wait_for_selector(".stat .value")
        check("C3 overview shows the pending approval count and the runs chart", page.locator(".stat .value").first.inner_text().strip().isdigit()
              and int(page.locator(".stat .value").first.inner_text()) >= 1 and page.locator(".chart svg rect").count() > 5)
        check("C4 pending approvals are counted in the navigation", page.locator(".nav .count").inner_text().strip().isdigit())
        page.locator(".chart svg g").nth(8).hover()
        shot(page, "01-overview")

        # ---- approvals: see form values + screenshot, approve
        go(page, "approvals", f"[data-approval='{aid}']")
        card = page.locator(f"[data-approval='{aid}']")
        card.locator(".shot-frame img").wait_for(timeout=10000)
        check("C5 approval card shows what will be submitted and the screenshot", "退款金额 = 25" in card.inner_text()
              and card.locator(".shot-frame img").count() == 1, card.inner_text()[:200])
        shot(page, "02-approvals")
        card.locator("input").fill("console e2e")
        card.locator("button.primary").click()
        page.wait_for_timeout(800)
        a = next(x for x in admin.admin("search_approvals", status="decided", limit=50)["items"] if x["id"] == aid)
        check("C6 approving in the console approves (with the note)", a["status"] == "approved" and a["note"] == "console e2e", a["status"])
        r = op.act(session_id=sid, steps=[{"action": "click", "target": "提交退款", "expect": {"text": "已退款 ¥25"}}], approval_id=aid)
        check("C7 the agent continues with the approval granted in the console", r["ok"], r["steps"])

        # ---- runs: list, filter, timeline with screenshots, playback
        go(page, "runs", "tbody tr")
        page.locator("[data-filters] select").first.select_option("failed")
        page.wait_for_timeout(500)
        only_failed = all("失敗" in t for t in page.locator("tbody tr .badge").all_inner_texts())
        page.locator("[data-filters] select").first.select_option("")
        page.fill("input[aria-label]", "flight_prices")
        page.keyboard.press("Enter")
        page.wait_for_timeout(500)
        check("C8 runs can be filtered by status and searched", only_failed and page.locator("tbody tr").count() >= 1
              and "flight_prices" in page.locator("tbody tr").first.inner_text())
        shot(page, "03-runs")
        go(page, f"runs/{rid}", ".rail .step")
        page.locator(".viewer .shot-frame img").wait_for(timeout=10000)
        n_steps = page.locator(".rail .step").count()
        page.locator(".rail .step").nth(1).click()
        page.locator(".viewer .shot-frame img").wait_for(timeout=10000)
        check("C9 run timeline lists every step with timing and a screenshot per step", n_steps >= 5
              and page.locator(".rail .step .ms").count() >= 5 and "下一页" in page.locator(".rail").inner_text(), n_steps)
        check("C10 step details show how the element was located", "role=button" in page.locator(".viewer").inner_text()
              or "定位方式" in page.locator(".viewer").inner_text(), page.locator(".viewer").inner_text()[:200])
        shot(page, "04-run-timeline")

        # ---- sessions: live view and take-over click
        go(page, f"sessions/{sid}", ".live img")
        page.wait_for_timeout(600)
        box = admin.get_element(page_id=op.observe(session_id=sid)["page_id"],
                                element_id=next(l.split()[0] for l in op.observe(session_id=sid)["model"].splitlines() if "搜索" in l and "button" in l))["box"]
        img = page.locator(".live img")
        bb = img.bounding_box()
        nat = img.evaluate("i => [i.naturalWidth, i.naturalHeight]")
        img.click(position={"x": (box[0] + box[2] / 2) / nat[0] * bb["width"], "y": (box[1] + box[3] / 2) / nat[1] * bb["height"]})
        page.wait_for_timeout(1200)
        check("C11 clicking the live picture clicks the page (take-over)", "搜索：" in op.read_text(session_id=sid)["text"],
              op.read_text(session_id=sid)["text"][-80:])
        kw = admin.get_element(page_id=op.observe(session_id=sid)["page_id"],
                               element_id=next(l.split()[0] for l in op.observe(session_id=sid)["model"].splitlines() if '"关键词"' in l))["box"]
        img.click(position={"x": (kw[0] + kw[2] / 2) / nat[0] * bb["width"], "y": (kw[1] + kw[3] / 2) / nat[1] * bb["height"]})
        page.wait_for_timeout(500)
        page.keyboard.type("显示器abc")
        page.wait_for_timeout(1500)
        line = next(l for l in op.observe(session_id=sid)["model"].splitlines() if '"关键词"' in l)
        check("C11b after a click on the picture the keyboard types into the page: no text box in between",
              "显示器abc" in line and page.locator(".live.keys").count() == 1 and page.locator("[data-live] form input").count() == 1, line)
        page.wait_for_selector("[data-progress] .mini-step")
        clock = page.locator("[data-elapsed]").first.inner_text()
        page.wait_for_timeout(1300)
        check("C11c the session page shows the steps so far and a running clock, and the picture uses the width there is",
              page.locator("[data-progress] .mini-step").count() >= 2 and page.locator("[data-elapsed]").first.inner_text() != clock
              and bb["width"] > 700 and "總耗時" in page.locator(".bench-head").inner_text(), (clock, bb["width"]))
        shot(page, "05-session-live")
        with page.expect_popup() as pop_info:
            page.locator(".bench-head .btn", has_text="新窗口").click()
        pop = pop_info.value
        pop.wait_for_selector("[data-bench] .live img", timeout=15000)
        pop.wait_for_selector("[data-progress] .mini-step")
        check("C11d 'new window' opens the session alone: the page and its progress, without the console around it",
              pop.locator("nav").count() == 0 and pop.locator("header.top").count() == 0 and pop.locator("[data-elapsed]").count() >= 1
              and pop.locator(".live img").bounding_box()["width"] > 0, pop.url)
        pop.set_viewport_size({"width": 1560, "height": 980})
        pop.wait_for_timeout(500)
        shot(pop, "05b-session-window")
        pop.close()
        op.close_session(session_id=sid)

        # ---- session history: what agents did in sessions that are gone
        go(page, "sessions", ".tabs")
        page.locator(".tabs button").nth(1).click()
        page.wait_for_selector("[data-session-history] tbody tr", timeout=10000)
        rows = page.locator("[data-session-history] tbody tr")
        head = page.locator("[data-session-history] thead").inner_text()
        check("C29 the Sessions page has a History tab listing finished sessions with their step counts",
              "#/sessions/history" in page.url and rows.count() >= 5 and "發起人" in head
              and "agent1" in page.locator("[data-session-history] tbody").inner_text(), rows.count())
        shot(page, "18-session-history")
        hid = next(x["id"] for x in admin.admin("search_sessions", limit=100)["items"] if x["steps"] >= 3 and not x["open"])
        go(page, f"sessions/history/{hid}", ".rail .step")
        page.locator(".viewer .shot-frame img").wait_for(timeout=10000)
        check("C30 a finished session opens as a timeline with a screenshot per step",
              page.locator(".rail .step").count() >= 3 and "會話歷史" in page.locator(".page").inner_text()
              and page.locator("a[href='#/sessions/history']").count() == 1, page.locator(".rail").inner_text()[:160])
        shot(page, "19-session-timeline")

        # ---- saving the session as a workflow, from its history
        page.get_by_role("button", name="存為工作流").click()
        page.locator("[data-wf-name]").fill("from-history")
        page.locator(".modal .btn.primary").click()
        page.wait_for_function("() => location.hash.includes('#/workflows/from-history')", timeout=10000)
        made = admin.get_workflow(name="from-history")
        check("C34 a session in the history is saved as a draft workflow with one button",
              made["status"] == "draft" and len(made["steps"]) >= 1, (made["status"], len(made["steps"])))
        admin.admin("delete_workflow", name="from-history")

        # ---- filters, the site switch and deleting records
        go(page, "sessions/history", "[data-session-history] tbody tr")
        total = admin.admin("search_sessions")["total"]
        page.locator("[data-filters] select").first.select_option("failed_steps")
        page.wait_for_timeout(700)
        fewer = admin.admin("search_sessions", status="failed_steps")["total"]
        shown = page.locator("[data-session-history] tbody tr").count() if fewer else 0
        check("C35 the history list is narrowed with the filter row (status, person, time)",
              fewer < total and shown == min(fewer, 25) and page.locator("[data-filters] select").count() >= 3, (total, fewer, shown))
        page.get_by_role("button", name="清除篩選").click()
        page.wait_for_selector("[data-session-history] tbody tr")
        page.wait_for_timeout(400)
        page.locator("[data-session-history] tbody input[type=checkbox]").first.check()
        page.once("dialog", lambda d: d.accept())
        page.get_by_role("button", name="刪除所選").click()
        page.wait_for_timeout(900)
        check("C36 selected records are deleted from the list", admin.admin("search_sessions")["total"] == total - 1, total)
        sw = page.locator("[data-site-switch]")
        host = sw.locator("option").nth(1).get_attribute("value")
        sw.select_option(host)
        go(page, "pages", "tbody[data-site]")
        groups = page.locator("tbody[data-site]")
        check("C37 page models are grouped by site, and the site switch in the top bar narrows the lists",
              groups.count() == 1 and groups.first.get_attribute("data-site") == host and host in page.locator(".panel").inner_text(), groups.count())
        shot(page, "20-pages-by-site")
        page.locator("[data-site-switch]").select_option("")

        # ---- workflows: list, editor saves a draft without touching the published version, version compare
        go(page, "workflows", "tbody tr")
        shot(page, "06-workflows")
        before = op.get_workflow(name="orders")
        go(page, "workflows/orders", ".wstep")
        page.locator(".wstep-head").first.click()
        shot(page, "07-workflow-editor")
        desc = page.locator("label.field input").first
        desc.fill("每日訂單導出（控制台編輯）")
        page.locator(".wstep-body input").nth(0).wait_for()
        page.get_by_role("button", name="保存為新草稿").click()
        page.wait_for_timeout(900)
        after = op.get_workflow(name="orders")
        latest = op.get_workflow(name="orders", version=after["latest_version"])
        check("C12 editor saves a new draft; the published version stays in force", after["version"] == before["version"]
              and after["status"] == "published" and after["latest_version"] == before["latest_version"] + 1
              and latest["description"] == "每日訂單導出（控制台編輯）" and len(latest["steps"]) == len(before["steps"])
              and all(s.get("el") for s in latest["steps"] if s.get("element")), (after["version"], after["latest_version"]))
        page.get_by_role("tab", name="版本與對比").click()
        page.wait_for_selector(".diff-row, .muted")
        page.wait_for_timeout(500)
        check("C13 versions are listed and can be compared", page.locator("table tbody tr").count() >= 2
              and page.locator("select").count() >= 2)
        shot(page, "08-workflow-versions")
        ok_forge = False
        try:  # the editor API never takes element identity from the caller
            admin.admin("update_workflow", name="orders", steps=[{"action": "click", "element": "e999", "page": "nope",
                                                                  "el": {"name": "查看", "role": "link", "locators": [{"by": "text", "value": "删除"}]}}])
        except Exception as e:  # noqa: BLE001
            ok_forge = "not in the page store" in str(e)
        check("C14 a forged element snapshot is rejected by update_workflow", ok_forge)

        # ---- page models: picture with element boxes
        pid = DEMO.split("://")[1] + "/shop/login.html"
        go(page, "pages", "tbody tr")
        go(page, "pages/" + pid.replace("/", "%2F"), ".el-row")
        page.wait_for_selector(".overlay img", timeout=10000)
        n_boxes = page.locator(".overlay .box").count()
        page.locator(".el-row").nth(1).click()
        check("C15 page model is drawn over the page picture", n_boxes >= 3 and page.locator(".box[aria-selected=true]").count() == 1, n_boxes)
        shot(page, "09-page-model")

        # ---- schedules, secrets, audit, users, system, data
        go(page, "schedules", "tbody tr")
        shot(page, "10-schedules")
        go(page, "secrets", ".panel")
        page.wait_for_timeout(400)
        check("C16 secret values never reach the console", "S3cret-pa55!" not in page.content() and "{{secret:shop_pw}}" in page.content())
        go(page, "audit", "tbody tr")
        page.fill("input[aria-label]", "refund")
        page.keyboard.press("Enter")
        page.wait_for_timeout(500)
        check("C17 audit log can be searched", page.locator("tbody tr").count() >= 1 and "refund" in page.locator("tbody").inner_text())
        shot(page, "11-audit")
        go(page, "users", "tbody tr")
        page.fill("input[aria-label]", "e2e-agent")
        page.locator("form button[type=submit]").click()
        page.wait_for_selector("[data-issued-key]")
        key = page.locator("[data-issued-key]").inner_text().strip()
        check("C18 creating a user shows a working key once", key.startswith("wm_") and WebModel(SRV, key).list_workflows() is not None)
        shot(page, "12-users")
        page.locator(".modal .btn.primary").click()
        go(page, "system", "[data-network-policy] textarea")
        np = page.locator("[data-network-policy]")
        check("C19 system page shows the settings in effect", "WM_APPROVAL_MODE" in page.content()
              and DEMO.split("://")[1] in np.locator("textarea").input_value() and np.locator("input[type=radio]").nth(2).is_checked())
        shot(page, "13-system")
        # allowed sites are changed here, not in a config file: saved, in force at once, kept after a reload, resettable
        np.locator("input[type=radio]").nth(1).check()      # 只允許公網網站
        np.locator("textarea").fill(np.locator("textarea").input_value() + "\nhttps://ERP.example.com/login")
        np.locator(".btn.primary").click()
        page.wait_for_timeout(700)
        pol = admin.admin("get_network_policy")
        page.reload()
        go(page, "system", "[data-network-policy] textarea")
        np = page.locator("[data-network-policy]")
        check("C27 allowed sites can be changed in the console and apply without a restart",
              pol["source"] == "console" and pol["scope"] == "public" and "erp.example.com" in pol["hosts"]
              and np.locator("input[type=radio]").nth(1).is_checked() and "erp.example.com" in np.locator("textarea").input_value()
              and np.locator(".btn.primary").is_disabled(), pol)
        shot(page, "13b-system-unrestricted")
        page.once("dialog", lambda d: d.accept())
        np.locator(".btn.sm").click()                     # 恢復為啟動配置
        page.wait_for_timeout(700)
        pol = admin.admin("get_network_policy")
        check("C28 the console setting can be dropped to return to the startup configuration",
              pol["source"] == "startup" and pol["scope"] == "listed" and np.locator("input[type=radio]").nth(2).is_checked(), pol)
        # ---- service settings an admin changes in the console
        go(page, "system", "[data-settings] [data-setting=auto_explore]")
        page.locator("[data-setting=auto_explore] .switch").click()
        page.locator("[data-setting=approval_wait_s] input").fill("30")
        page.locator("[data-settings] .save-bar .btn.primary").click()
        page.wait_for_timeout(700)
        got = {x["key"]: x for x in admin.admin("get_settings")["items"]}
        shot(page, "13c-system-settings")
        check("C38 service settings are changed in the console and are in force without a restart",
              got["auto_explore"]["value"] is False and got["approval_wait_s"]["value"] == 30 and got["auto_explore"]["changed"]
              and page.locator("[data-settings] .save-bar").count() == 0 and page.locator("[data-setting=auto_explore] .dot").count() == 1, got["auto_explore"])
        admin.admin("reset_settings")

        # ---- my agents: a key for an agent, and what it may do without asking
        go(page, "agents", "[data-approval-policy]")
        page.locator("form input").first.fill("報銷助手")
        page.locator("form .btn.primary").click()
        page.wait_for_selector("[data-issued-key]")
        key = page.locator("[data-issued-key]").inner_text().strip()
        page.get_by_role("button", name="我已保存").click()
        page.wait_for_selector("[data-agents] tbody tr")
        mine = admin.admin("list_agents")
        check("C32 a person creates a key for their agent in the console; it is shown once",
              key.startswith("wm_") and [a["name"] for a in mine] == ["報銷助手"] and "報銷助手" in page.locator("[data-agents]").inner_text(), mine)
        ap = page.locator("[data-approval-policy]")
        ap.locator("input[type=radio]").first.check()        # 全部放行
        ap.locator(".btn.primary").click()
        page.wait_for_timeout(600)
        pol = WebModel(SRV, key).get_approval_policy()
        shot(page, "15-agents")
        check("C33 the approval policy is set per person in the console and reaches their agent at once",
              pol["mode"] == "off" and pol["custom"] and ap.locator(".btn.primary").is_disabled(), pol)
        admin.admin("reset_approval_policy")
        admin.admin("disable_agent", agent_id=mine[0]["id"])

        go(page, "data", ".panel")
        page.wait_for_timeout(400)
        page.get_by_role("button", name="預覽").first.click()
        page.wait_for_selector(".drawer table")
        check("C20 datasets can be previewed", page.locator(".drawer tbody tr").count() >= 5)
        shot(page, "14-dataset")
        page.keyboard.press("Escape")

        # ---- live updates: a new approval shows up without reloading
        go(page, "approvals", ".panel")
        s2 = op.open_session(url=DEMO + "/lab/risk.html")
        r2 = op.act(session_id=s2["session_id"], steps=[{"action": "click", "target": "提交退款"}])
        try:
            page.wait_for_selector(f"[data-approval='{r2['approval']['approval_id']}']", timeout=6000)
            live = True
        except Exception:  # noqa: BLE001
            live = False
        check("C21 a new approval appears live (server-sent events)", live)
        op.close_session(session_id=s2["session_id"])

        # ---- language, theme, narrow screens
        page.locator("header .btn.icon").nth(1).click()
        page.get_by_text("English").click()
        go(page, "", ".stat")
        check("C22 switching to English translates the interface", "Overview" in page.locator(".nav").inner_text()
              and "Waiting for approval" in page.locator(".stat").first.inner_text(), page.locator(".nav").inner_text()[:120])
        page.locator("header .btn.icon").nth(2).click()
        check("C23 light theme can be switched on", page.evaluate("document.documentElement.dataset.theme") == "light")
        shot(page, "15-overview-en-light")
        go(page, f"runs/{rid}", ".rail .step")
        shot(page, "16-run-light")
        page.set_viewport_size({"width": 390, "height": 800})
        go(page, "runs", "tbody tr")
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check("C24 usable on a phone-width screen (no sideways scrolling, menu button)", overflow <= 2
              and page.locator(".menu-btn").is_visible(), overflow)
        shot(page, "17-mobile")
        page.set_viewport_size({"width": 1440, "height": 900})

        # ---- roles
        p2 = ctx.new_page()
        sign_in(p2, os.environ["VIEW_KEY"])
        go(p2, "sessions/history", ".panel")
        p2.wait_for_timeout(600)
        check("C31 another user's session history is not shown to someone who is not an admin",
              p2.locator("[data-session-history] tbody tr").count() == 0 and "還沒有會話記錄" in p2.locator(".panel").inner_text(),
              p2.locator(".panel").inner_text()[:160])
        nav = p2.locator(".nav").inner_text()
        go(p2, "approvals", ".panel")
        p2.wait_for_timeout(500)
        check("C25 a viewer sees no admin sections and cannot approve", "審計日誌" not in nav and "用戶" not in nav
              and p2.locator("[data-approval] button.primary").count() == 0, nav.replace("\n", " "))
        p2.close()
        check("C26 no script errors on any screen", not errors, errors[:3])
        browser.close()
    failed = [l for l, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILED:", *failed, sep="\n  ")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
