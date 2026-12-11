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


def _split_entry(entry: str) -> tuple[str, int | None]:
    """'erp.corp.com' -> (host, None = any port); 'erp.corp.com:8443' -> (host, 8443); '[::1]:80' -> ('::1', 80)."""
    e = entry.strip().lower()
    if e.startswith("["):
        h, _, rest = e[1:].partition("]")
        return h, (int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit() else None)
    if e.count(":") == 1:
        h, _, p = e.partition(":")
        if p.isdigit():
            return h, int(p)
    return e, None


def _host_allowed_explicitly(host: str, allowed: list[str], port: int | None = None) -> bool:
    """Allowlist entries: host, *.domain, and either of them with :port (then only that port matches)."""
    for raw in allowed:
        a, aport = _split_entry(raw)
        if aport is not None and port is not None and aport != port:
            continue
        if a.startswith("*.") and (host.endswith(a[1:]) or host == a[2:]):
            return True
        if host == a or host.endswith("." + a):
            return True
    return False


def _default_port(scheme: str) -> int:
    return 443 if scheme in ("https", "wss") else 80


def _is_self(host: str, port: int, ips: list[str] | None = None) -> bool:
    """True when host:port is this webmodel service (its admin UI / API must not be driven through a session)."""
    s = settings()
    if s.allow_self or port != s.port:
        return False
    h = host.strip("[]")
    if h in ("localhost", s.host.lower()):
        return True
    for ip in ([h] if _is_ip(h) else (ips or [])):
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.is_loopback or a.is_unspecified or ip == s.host:
            return True
    return False


def _is_private(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_multicast or a.is_unspecified


def check_host(host: str, port: int, *, relaxed: bool = False, ips: list[str] | None = None) -> None:
    """The one policy decision, shared by check_url (request level) and the egress proxy (connection level).
    relaxed=True is the 'public sub-resource' case: the allowlist is not required, internal addresses still are refused."""
    s = settings()
    host = host.lower().strip("[]")
    if not host:
        raise Blocked("no host")
    if _is_self(host, port, ips):
        raise Blocked(f"{host}:{port} is the webmodel service itself; sessions may not open it")
    explicit = _host_allowed_explicitly(host, s.allowed_hosts, port)
    if s.restrict_hosts and not explicit and not relaxed:
        shown = host if port in (80, 443) else f"{host}:{port}"
        raise Blocked(f"host {shown} not in WM_ALLOWED_HOSTS")
    if s.block_private and not explicit:
        if ips is None:
            ips = [host] if _is_ip(host) else _resolve(host)
        if any(_is_private(ip) for ip in ips):
            raise Blocked(f"host {host} resolves to a private/internal address; add it to WM_ALLOWED_HOSTS to allow")


# --- the network policy can be changed while the service runs (admin console). policy_gen tells per-session
#     request guards that their cached decisions are stale.
policy_gen = 0
_HOST_ENTRY = re.compile(r"^(\*\.)?[a-z0-9_]([a-z0-9_.-]*[a-z0-9_])?(:\d{1,5})?$|^\[[0-9a-f:.]+\](:\d{1,5})?$")


def normalize_hosts(entries) -> list[str]:
    """Clean a list of allowed sites typed by a person: 'erp.corp.com', '*.corp.com', 'host:8443', '10.0.0.5', '[::1]:80'.
    A pasted address ('https://erp.corp.com/login') is reduced to its host (and port, if it names one).
    Raises ValueError naming the first entry that is not a host."""
    out: list[str] = []
    for raw in entries or []:
        e = str(raw).strip().lower()
        if not e:
            continue
        if "://" in e:
            parts = urlsplit(e)
            try:
                port = parts.port
            except ValueError:
                raise ValueError(f"not a site: {raw!r}") from None
            host = parts.hostname or ""
            if ":" in host:
                host = f"[{host}]"
            e = host + (f":{port}" if port else "")
        e = e.rstrip("/")
        if not _HOST_ENTRY.match(e) or ".." in e:
            raise ValueError(f"not a site: {raw!r} (write a host such as erp.corp.com, *.corp.com or host:8443)")
        _, port = _split_entry(e)
        if port is not None and not 0 < port < 65536:
            raise ValueError(f"bad port in {raw!r}")
        if e not in out:
            out.append(e)
    if len(out) > 500:
        raise ValueError("too many sites (limit: 500)")
    return out


def apply_network_policy(restrict: bool, hosts: list[str], subresource_policy: str) -> None:
    """Make a network policy the one in force, for requests and connections from now on (no restart)."""
    global policy_gen
    if subresource_policy not in ("strict", "public"):
        raise ValueError("subresource_policy must be 'strict' or 'public'")
    s = settings()
    s.restrict_hosts, s.allowed_hosts, s.subresource_policy = bool(restrict), list(hosts), subresource_policy
    policy_gen += 1


def check_url(url: str, *, for_navigation: bool = True, relaxed: bool = False) -> None:
    """Raise Blocked unless the URL may be loaded. Rules:
    - only http(s)/ws(s) (plus data:/blob:/about: for sub-resources);
    - if the allowed-sites list is enforced (restrict_hosts), host (and port, when the entry names one) must match it;
    - hosts resolving to private/loopback/link-local/metadata addresses are refused unless listed explicitly;
    - the webmodel service's own port is never reachable from a session."""
    parts = urlsplit(url)
    if parts.scheme in ("data", "blob", "about") and not for_navigation:
        return
    if parts.scheme in ("about",) and url == "about:blank":
        return
    if parts.scheme not in ("http", "https") and not (parts.scheme in ("ws", "wss") and not for_navigation):
        raise Blocked(f"scheme {parts.scheme!r} not allowed")
    host = (parts.hostname or "").lower()
    if not host:
        raise Blocked("no host")
    try:
        port = parts.port or _default_port(parts.scheme)
    except ValueError:
        raise Blocked("bad port") from None
    check_host(host, port, relaxed=relaxed)


async def resolve_async(host: str) -> list[str]:
    """Non-blocking DNS for the request guard and the proxy; fills the same 60 s cache _resolve() uses."""
    import asyncio
    hit = _dns_cache.get(host)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None)
        ips = sorted({ai[4][0] for ai in infos})
    except (socket.gaierror, OSError):
        ips = []
    _dns_cache[host] = (time.time(), ips)
    return ips


def _is_ip(h: str) -> bool:
    try:
        ipaddress.ip_address(h.strip("[]"))
        return True
    except ValueError:
        return False


async def install_guard(context, *, block_writes: bool = False, on_block=None):
    """Intercept every request of a browser context: enforce check_url; optionally abort
    non-GET requests (used while exploring so clicks cannot change server data)."""
    decided: dict[tuple, str | None] = {}
    seen_gen = policy_gen

    async def handler(route, request):
        nonlocal seen_gen
        url = request.url
        try:
            if seen_gen != policy_gen:      # the policy was changed in the admin console: decide again
                decided.clear()
                seen_gen = policy_gen
            public = settings().subresource_policy == "public"
            parts = urlsplit(url)
            relaxed = False
            if public and request.method in ("GET", "HEAD", "OPTIONS"):
                # read-only sub-resources (and iframes) of an allowed page may come from any public host;
                # top-level navigations and every write request still need the allowlist
                try:
                    top_nav = request.is_navigation_request() and request.frame.parent_frame is None
                except Exception:
                    top_nav = True
                relaxed = not top_nav
            key = (parts.scheme, parts.hostname, parts.port, relaxed)
            if key not in decided:
                try:
                    if parts.hostname and not _is_ip(parts.hostname):
                        await resolve_async(parts.hostname.lower())
                    check_url(url, for_navigation=False, relaxed=relaxed)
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


def private_file(path) -> bool:
    """Let only the current user read a file that holds a key or a login session.
    POSIX: mode 0600. Windows: grant the current user full control, then drop the permissions inherited from the
    folder (in that order, so a failure can never leave the file unreadable). Returns False if it could not be done."""
    try:
        if os.name == "nt":
            import subprocess
            user = os.environ.get("USERNAME")
            if not user:
                return False
            if os.environ.get("USERDOMAIN"):
                user = os.environ["USERDOMAIN"] + "\\" + user
            for args in (["/grant:r", f"{user}:F"], ["/inheritance:r"]):
                subprocess.run(["icacls", str(path), *args], capture_output=True, timeout=20, check=True)
        else:
            os.chmod(path, 0o600)
        return True
    except Exception:
        return False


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
                private_file(kp)
            key = kp.read_text(encoding="ascii").strip()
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
