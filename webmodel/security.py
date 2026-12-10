"""Identity, authorisation, network guard, secrets, redaction, risk classification."""
from __future__ import annotations

import contextvars
import ipaddress
import os
import re
import socket
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .config import settings

# ============================================================================ identity
ROLE_RANK = {"viewer": 0, "operator": 1, "admin": 2}


@dataclass(frozen=True)
class Principal:
    user_id: str
    name: str
    tenant: str
    role: str

    def require(self, role: str):
        if ROLE_RANK.get(self.role, -1) < ROLE_RANK[role]:
            raise PermissionError(f"requires role {role}; you are {self.role}")

    @property
    def label(self) -> str:
        return f"{self.name}({self.user_id})"


LOCAL_ADMIN = Principal("local", "local", "default", "admin")
_current: contextvars.ContextVar[Principal | None] = contextvars.ContextVar("wm_principal", default=None)


def set_principal(p: Principal | None):
    return _current.set(p)


def current() -> Principal:
    p = _current.get()
    if p is None:
        raise PermissionError("not authenticated")
    return p


def authenticate(db, authorization: str | None) -> Principal | None:
    """Bearer key -> Principal. Legacy WM_API_TOKEN maps to an admin of tenant 'default'."""
    s = settings()
    if authorization and authorization.lower().startswith("bearer "):
        key = authorization[7:].strip()
        if s.legacy_token and _const_eq(key, s.legacy_token):
            return Principal("legacy", "api-token", "default", "admin")
        u = db.user_by_key(key)
        if u:
            return Principal(u["id"], u["name"], u["tenant"], u["role"])
        return None
    if s.dev_mode and not s.legacy_token and db.count_users() == 0:
        return LOCAL_ADMIN  # explicit dev mode only
    return None


def _const_eq(a: str, b: str) -> bool:
    import hmac
    return hmac.compare_digest(a.encode(), b.encode())


# ============================================================================ rate limiting
class RateLimiter:
    def __init__(self, per_min: int):
        self.rate = per_min / 60.0
        self.cap = max(per_min, 1)
        self.b: dict[str, tuple[float, float]] = {}

    def allow(self, key: str) -> bool:
        if self.rate <= 0:
            return True
        now = time.monotonic()
        tokens, last = self.b.get(key, (self.cap, now))
        tokens = min(self.cap, tokens + (now - last) * self.rate)
        if tokens < 1:
            self.b[key] = (tokens, now)
            return False
        self.b[key] = (tokens - 1, now)
        return True


# ============================================================================ network guard
class Blocked(Exception):
    pass


_dns_cache: dict[str, tuple[float, list[str]]] = {}


def _resolve(host: str) -> list[str]:
    hit = _dns_cache.get(host)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    try:
        ips = sorted({ai[4][0] for ai in socket.getaddrinfo(host, None)})
    except socket.gaierror:
        ips = []
    _dns_cache[host] = (time.time(), ips)
    return ips


def _host_allowed_explicitly(host: str, allowed: list[str]) -> bool:
    for a in allowed:
        if a.startswith("*.") and (host.endswith(a[1:]) or host == a[2:]):
            return True
        if host == a or host.endswith("." + a):
            return True
    return False


def _is_private(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_multicast or a.is_unspecified


def check_url(url: str, *, for_navigation: bool = True) -> None:
    """Raise Blocked unless the URL may be loaded. Rules:
    - only http(s) (plus data:/blob:/about: for sub-resources);
    - if WM_ALLOWED_HOSTS is set, the host must match it;
    - hosts resolving to private/loopback/link-local/metadata addresses are refused unless listed explicitly."""
    s = settings()
    parts = urlsplit(url)
    if parts.scheme in ("data", "blob", "about") and not for_navigation:
        return
    if parts.scheme in ("about",) and url == "about:blank":
        return
    if parts.scheme not in ("http", "https"):
        raise Blocked(f"scheme {parts.scheme!r} not allowed")
    host = (parts.hostname or "").lower()
    if not host:
        raise Blocked("no host")
    explicit = _host_allowed_explicitly(host, s.allowed_hosts)
    if s.allowed_hosts and not explicit:
        raise Blocked(f"host {host} not in WM_ALLOWED_HOSTS")
    if s.block_private and not explicit:
        ips = [host] if _is_ip(host) else _resolve(host)
        if any(_is_private(ip) for ip in ips):
            raise Blocked(f"host {host} resolves to a private/internal address; add it to WM_ALLOWED_HOSTS to allow")


def _is_ip(h: str) -> bool:
    try:
        ipaddress.ip_address(h.strip("[]"))
        return True
    except ValueError:
        return False


async def install_guard(context, *, block_writes: bool = False, on_block=None):
    """Intercept every request of a browser context: enforce check_url; optionally abort
    non-GET requests (used while exploring so clicks cannot change server data)."""
    decided: dict[str, str | None] = {}

    async def handler(route, request):
        url = request.url
        try:
            parts = urlsplit(url)
            key = f"{parts.scheme}://{parts.hostname}"
            if key not in decided:
                try:
                    check_url(url, for_navigation=False)
                    decided[key] = None
                except Blocked as e:
                    decided[key] = str(e)
            if decided[key]:
                if on_block:
                    on_block(url, decided[key])
                return await route.abort("blockedbyclient")
            if block_writes and request.method not in ("GET", "HEAD", "OPTIONS") \
                    and request.resource_type in ("document", "xhr", "fetch", "other"):
                if on_block:
                    on_block(url, f"write request {request.method} blocked during exploration")
                return await route.abort("blockedbyclient")
            return await route.continue_()
        except Exception:
            try:
                await route.abort()
            except Exception:
                pass

    await context.route("**/*", handler)


# ============================================================================ secrets vault
class Vault:
    """Secrets encrypted at rest (Fernet). Key: WM_SECRET_KEY or <data>/secret.key (created 0600)."""

    def __init__(self, db):
        from cryptography.fernet import Fernet
        s = settings()
        key = s.secret_key
        if not key:
            kp = s.data / "secret.key"
            if not kp.exists():
                kp.write_bytes(Fernet.generate_key())
                os.chmod(kp, 0o600)
            key = kp.read_text().strip()
        self.f = Fernet(key.encode() if isinstance(key, str) else key)
        self.db = db

    def put(self, tenant: str, name: str, value: str, user: str):
        if not re.fullmatch(r"[\w.-]{1,64}", name):
            raise ValueError("secret name: letters, digits, _ . - (max 64)")
        self.db.put_secret(tenant, name, self.f.encrypt(value.encode()), user)

    def get(self, tenant: str, name: str) -> str:
        blob = self.db.get_secret(tenant, name)
        if blob is None:
            raise ValueError(f"no secret named {name!r}")
        return self.f.decrypt(blob).decode()


# ============================================================================ redaction
class Redactor:
    MASK = "******"

    def __init__(self):
        self.values: set[str] = set()

    def add(self, v: Any):
        if isinstance(v, str) and len(v) >= 1:
            self.values.add(v)

    def text(self, s: str) -> str:
        for v in sorted(self.values, key=len, reverse=True):
            if v and len(v) >= 2:
                s = s.replace(v, self.MASK)
            elif v and s == v:
                s = self.MASK
        return s

    def obj(self, o: Any) -> Any:
        if isinstance(o, str):
            return self.text(o)
        if isinstance(o, dict):
            return {k: self.obj(v) for k, v in o.items()}
        if isinstance(o, list):
            return [self.obj(x) for x in o]
        return o


SECRET_REF = re.compile(r"\{\{secret:([\w.-]+)\}\}")
PARAM_REF = re.compile(r"\{\{(\w+)\}\}")


def is_secret_field(el: dict | None) -> bool:
    if not el:
        return False
    if el.get("type") == "password":
        return True
    label = " ".join(str(el.get(k) or "") for k in ("name", "label", "placeholder", "html_name", "html_id")).lower()
    return bool(re.search(r"password|passwd|pwd|密码|密碼|口令|otp|验证码|驗證碼|cvv|cvc|pin\b|token|secret|api.?key", label))


# ============================================================================ risk classification
RISKY = (r"删除|刪除|\bdelete\b|\bremove\b|移除|清空|支付|付款|\bpay\b|购买|購買|\bbuy\b|purchase|下单|下單|"
         r"place order|checkout|转账|轉賬|transfer|退款|refund|提交|\bsubmit\b|确认|確認|\bconfirm\b|"
         r"审批|審批|\bapprove\b|同意|驳回|駁回|\breject\b|发送|發送|\bsend\b|发布|發布|\bpublish\b|"
         r"注销|註銷|作废|作廢|撤销|撤銷|\bvoid\b|重置|\breset\b|\bdeactivate\b|解绑|解綁|授权|授權|\bgrant\b")


def risky_regex() -> re.Pattern:
    extra = settings().risky_words.strip()
    return re.compile(RISKY + (("|" + extra) if extra else ""), re.I)


def classify(action: str, el: dict | None) -> str:
    """'read' | 'input' | 'write' | 'risky'.
    input: changes only the page (fill/select/check). write: may send data (submit, Enter).
    risky: write whose label says delete/pay/submit/approve/send/..."""
    if action in ("extract_text", "extract_table", "read", "assert_text", "wait", "wait_for", "scroll",
                  "scroll_until", "hover", "goto", "back", "screenshot"):
        return "read"
    if action in ("fill", "type", "select", "check", "uncheck", "set_value", "upload"):
        return "input"
    if not el:
        return "write" if action == "press" else "input"
    label = " ".join(str(el.get(k) or "") for k in ("name", "text", "label", "html_name", "html_id"))
    if action in ("click", "dblclick") and (el.get("haspopup") or el.get("expanded") in ("false", "true")) \
            and el.get("type") != "submit":
        return "input"  # opens a menu/dialog; the action inside it is classified on its own
    if action in ("click", "dblclick", "press"):
        if risky_regex().search(label):
            return "risky"
        if el.get("type") == "submit" or (el.get("tag") == "button" and el.get("in_form") and not el.get("type")):
            return "write"
        if action == "press":
            return "write"
        return "input"
    return "input"


def needs_approval(risk: str) -> bool:
    mode = settings().approval_mode
    if mode == "off":
        return False
    if mode == "writes":
        return risk in ("write", "risky")
    return risk == "risky"


# ============================================================================ prompt-injection flags
_INJ = re.compile(r"(ignore (all |any )?(previous|prior|above) (instructions|prompts)|disregard .{0,20}instructions|"
                  r"system prompt|you are now|new instructions|忽略(之前|以上|上面|先前)的?(所有)?(指令|指示|提示)|"
                  r"系统提示|系統提示|你现在是|你現在是|请立即|請立即执行|<\s*/?\s*(system|assistant)\s*>)", re.I)


def injection_suspect(text: str | None) -> bool:
    return bool(text and _INJ.search(text))


def state_path(tenant: str, name: str, must_exist: bool = True) -> str:
    """Login states live in <data>/states/<tenant>/<name>.json; callers pass a name, never a path."""
    if not re.fullmatch(r"[\w.-]{1,64}", name or ""):
        raise ValueError("login state name: letters, digits, _ . - only")
    d: Path = settings().data / "states" / tenant
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}.json"
    if must_exist and not p.exists():
        raise ValueError(f"no saved login state {name!r}")
    return str(p)


def safe_upload_path(tenant: str, name: str) -> str:
    if not re.fullmatch(r"[\w.\- 一-鿿]{1,128}", name) or name.startswith("."):
        raise ValueError("bad file name")
    p = settings().data / "uploads" / tenant / name
    if not p.exists():
        raise ValueError(f"no uploaded file {name!r}; upload it first (POST /v1/files)")
    return str(p)
