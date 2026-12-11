"""快速演示：像 agent 一樣調用 webmodel（需要服務已啟動、keys.txt 存在）。"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from webmodel.client import WebModel  # noqa: E402


def _key(name):
    if os.environ.get(name):
        return os.environ[name]
    kf = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "keys.txt")
    for line in open(kf, encoding="utf-8"):
        k, _, v = line.strip().partition("=")
        if k == name:
            return v
    raise SystemExit(f"{name} not found; start webmodel first (scripts/macos/install-and-start.command or scripts\\windows\\install-and-start.bat)")


wm = WebModel("http://127.0.0.1:8800", _key("OP_KEY"))
DEMO = "http://127.0.0.1:8765/shop/"

print("1) 打開登錄頁，得到頁面模型：")
s = wm.open_session(url=DEMO + "login.html")
sid = s["session_id"]
print(s["model"], "\n")

print("2) 一次提交三步：填賬號、填密碼、點登錄（並要求跳到 dashboard）")
r = wm.act(session_id=sid, steps=[{"action": "fill", "target": "账号", "value": "alice"},
                                  {"action": "fill", "target": "密码", "value": "demo-pass"},
                                  {"action": "click", "target": "登录", "expect": {"url_contains": "dashboard"}}])
print("狀態:", r["status"], f"({r['seconds']}s)")
print(r["now"]["model"], "\n")

row = next(l.split()[0] for l in r["now"]["model"].splitlines() if "查看" in l and "1002" in l)
print(f"3) 點訂單 1002 的「查看」（{row}），並探索頁面上的彈窗")
wm.act(session_id=sid, steps=[{"action": "click", "element": row}])
v = wm.observe(session_id=sid, explore=True)
print(v["model"], "\n")

print("4) 申請退款：選原因、填備註、點提交（高風險操作 → 需要審批）")
r = wm.act(session_id=sid, steps=[{"action": "select", "target": "退款原因", "value": "发错货"},
                                  {"action": "fill", "target": "备注", "value": "颜色不对"},
                                  {"action": "click", "target": "提交退款", "expect": {"text": "退款已提交"}}])
print("狀態:", r["status"])
if r.get("approval"):
    print("審批單號:", r["approval"]["approval_id"])
    print("\n→ 現在去管理台「審批」看截圖並批准（用 ADMIN_KEY 登錄）。")
    print(f"→ 批准後在這個窗口按回車，agent 會帶審批單號繼續。會話：{sid}")
    try:
        input()
    except EOFError:      # no keyboard (run by a script or CI): the demo ends at the approval
        print("（沒有可輸入的窗口：演示停在審批這一步。到管理台批准後，重新運行本演示即可看到後半段。）")
        raise SystemExit(0) from None
    r = wm.act(session_id=sid, steps=[{"action": "click", "target": "提交退款", "expect": {"text": "退款已提交"}},
                                      {"action": "extract_text", "target": "msg", "as": "msg"}],
               approval_id=r["approval"]["approval_id"])
    print("狀態:", r["status"], json.dumps(r["outputs"], ensure_ascii=False))
    w = wm.save_workflow(name="refund", session_id=sid, description="登錄→訂單→退款",
                         params={"account": "alice", "order_no": "1002", "reason": "发错货", "note": "颜色不对"},
                         success={"text": "退款已提交"})
    print("\n5) 已保存工作流（草稿）:", json.dumps(w, ensure_ascii=False))
    print("→ 可以到管理台「工作流」查看步驟、導出腳本、發布。")
wm.close_session(session_id=sid)

print("\n6) 取數：打開航班列表，翻頁提取全部記錄，找出最便宜的一班")
s = wm.open_session(url="http://127.0.0.1:8765/lab/flights.html")
sid = s["session_id"]
d = wm.extract_data(session_id=sid, pages=5, next_target="下一页", save_as="demo_flights")
print(f"提取到 {d['count']} 條記錄（{d['pages']} 頁），數據集：{d.get('saved', {}).get('csv')}")
priced = [(int(f[1:]), row["fields"]) for row in d["rows"] for f in row["fields"] if f.startswith("¥") and f[1:].isdigit()]
if priced:
    price, fields = min(priced)
    print(f"最便宜：¥{price}  {' | '.join(fields[:5])}")
n = wm.network_data(session_id=sid, url_contains="flights.json")
if n["responses"]:
    api = wm.network_data(session_id=sid, index=n["responses"][-1]["index"], path="data.flights")
    best = min(api["data"], key=lambda f: f["price"])
    print(f"接口數據核對：{api['count']} 條，最便宜 {best['airline']} {best['flight_no']} ¥{best['price']}")
wm.close_session(session_id=sid)
