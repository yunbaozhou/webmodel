"""How dangerous a step is (read / input / write / risky), whether it needs approval, and prompt-injection hints in page text."""
from __future__ import annotations

import re
from typing import Any

from ..config import settings

RISKY = (r"删除|刪除|\bdelete\b|\bremove\b|移除|清空|支付|付款|\bpay\b|购买|購買|\bbuy\b|purchase|下单|下單|"
         r"place order|checkout|转账|轉賬|transfer|退款|refund|提交|\bsubmit\b|确认|確認|\bconfirm\b|"
         r"审批|審批|\bapprove\b|同意|驳回|駁回|\breject\b|发送|發送|\bsend\b|发布|發布|\bpublish\b|"
         r"注销|註銷|作废|作廢|撤销|撤銷|\bvoid\b|重置|\breset\b|\bdeactivate\b|解绑|解綁|授权|授權|\bgrant\b")


def risky_regex() -> re.Pattern:
    extra = settings().risky_words.strip()
    return re.compile(RISKY + (("|" + extra) if extra else ""), re.I)

_SUBMIT_KEY = re.compile(r"(^|\+)(enter|numpadenter|return)$", re.I)


# buttons whose own label says nothing: their risk is the risk of the dialog they confirm
AFFIRMATIVE = re.compile(r"^\s*(确定|確定|是|是的|好|好的|ok|okay|yes|继续|繼續|continue|proceed|同意|agree|i agree|accept|"
                         r"完成|done|finish|保存|儲存|save|应用|應用|apply|下一步|next)\s*$", re.I)

_CLICKABLE_ROLES = ("button", "link", "menuitem", "tab", "option", "generic-clickable", "checkbox", "radio", "switch")


def classify(action: str, el: dict | None, value: Any = None) -> str:
    """'read' | 'input' | 'write' | 'risky'.
    input: changes only the page (fill/select/check). write: may send data (submit, Enter).
    risky: write whose label - or whose form's submit button, or whose dialog - says delete/pay/submit/approve/send/..."""
    if action in ("extract_text", "extract_table", "extract_list", "read", "assert_text", "wait", "wait_for", "scroll",
                  "scroll_until", "hover", "goto", "back", "reload", "screenshot"):
        return "read"
    if action in ("fill", "type", "select", "check", "uncheck", "set_value", "upload"):
        return "input"
    rx = risky_regex()
    if action == "press":
        key = str(value or "")
        if not _SUBMIT_KEY.search(key) and key.strip().lower() not in ("", "space"):
            return "input"   # Tab, Escape, arrows ...: cannot submit anything
        if not el:
            return "write"   # the engine refines this with the focused element (Engine._act_locked)
        if el.get("role") not in _CLICKABLE_ROLES:
            # Enter inside a field submits its form: it is exactly as risky as that form's submit button
            ctx = " ".join(str(el.get(k) or "") for k in ("form_submit", "dialog"))
            return "risky" if rx.search(ctx) else "write"
        action = "click"     # Enter/Space on a button is a click
    if not el:
        return "input"
    label = " ".join(str(el.get(k) or "") for k in ("name", "text", "label", "html_name", "html_id"))
    if action in ("click", "dblclick") and (el.get("haspopup") or el.get("expanded") in ("false", "true")) \
            and el.get("type") != "submit":
        return "input"  # opens a menu/dialog; the action inside it is classified on its own
    if action in ("click", "dblclick"):
        if rx.search(label):
            return "risky"
        if el.get("dialog") and AFFIRMATIVE.match(str(el.get("name") or "")) and rx.search(str(el["dialog"])):
            return "risky"  # "确定" inside "确定要删除全部记录吗？"
        if el.get("type") == "submit" or (el.get("tag") == "button" and el.get("in_form") and not el.get("type")):
            return "risky" if rx.search(str(el.get("form_submit") or "")) else "write"
        return "input"
    return "input"


def needs_approval(risk: str, mode: str | None = None) -> bool:
    """mode: 'off' (nothing waits), 'risky' (risky actions wait), 'writes' (every write waits).
    None = the service default (WM_APPROVAL_MODE)."""
    mode = mode or settings().approval_mode
    if mode == "off":
        return False
    if mode == "writes":
        return risk in ("write", "risky")
    return risk == "risky"

_INJ = re.compile(r"(ignore (all |any )?(previous|prior|above) (instructions|prompts)|disregard .{0,20}instructions|"
                  r"system prompt|you are now|new instructions|忽略(之前|以上|上面|先前)的?(所有)?(指令|指示|提示)|"
                  r"系统提示|系統提示|你现在是|你現在是|请立即|請立即执行|<\s*/?\s*(system|assistant)\s*>)", re.I)


def injection_suspect(text: str | None) -> bool:
    return bool(text and _INJ.search(text))
