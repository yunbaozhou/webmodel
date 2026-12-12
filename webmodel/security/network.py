"""Which hosts a browser session may reach: the allowed-sites policy (changeable at runtime), the block on
internal addresses (SSRF), and the per-context request guard."""
from __future__ import annotations

import ipaddress
import re
import socket
import time
from urllib.parse import urlsplit

from ..config import settings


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


def host_listed(host: str, allowed: list[str], port: int | None = None) -> bool:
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
    for ip in ([h] if is_ip(h) else (ips or [])):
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
    if a in _FAKE_IP:
        return False
    return a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_multicast or a.is_unspecified


# Proxy clients in "fake IP" mode (Clash, Surge, sing-box) answer every DNS query from 198.18.0.0/15. The range is
# reserved for benchmarks and is not an intranet; treating it as internal would refuse every website on such machines.
_FAKE_IP = ipaddress.ip_network("198.18.0.0/15")


def policy_scope(s=None) -> str:
    """The network policy as one word: 'all' (any address), 'public' (public sites + listed), 'listed' (only listed)."""
    s = s or settings()
    return "listed" if s.restrict_hosts else ("public" if s.block_private else "all")


def check_host(host: str, port: int, *, relaxed: bool = False, ips: list[str] | None = None) -> None:
    """The one policy decision, shared by check_url (request level) and the egress proxy (connection level).
    relaxed=True is the 'public sub-resource' case: the allowlist is not required, internal addresses still are refused."""
    s = settings()
    host = host.lower().strip("[]")
    if not host:
        raise Blocked("no host")
    if _is_self(host, port, ips):
        raise Blocked(f"{host}:{port} is the webmodel service itself; sessions may not open it")
    explicit = host_listed(host, s.allowed_hosts, port)
    if s.restrict_hosts and not explicit and not relaxed:
        shown = host if port in (80, 443) else f"{host}:{port}"
        raise Blocked(f"host {shown} not in WM_ALLOWED_HOSTS")
    if s.block_private and not explicit:
        if ips is None:
            ips = [host] if is_ip(host) else _resolve(host)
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


def apply_network_policy(restrict: bool, hosts: list[str], subresource_policy: str, block_private: bool | None = None) -> None:
    """Make a network policy the one in force, for requests and connections from now on (no restart).
    block_private=None leaves the rule for internal addresses as it is."""
    global policy_gen
    if subresource_policy not in ("strict", "public"):
        raise ValueError("subresource_policy must be 'strict' or 'public'")
    s = settings()
    s.restrict_hosts, s.allowed_hosts, s.subresource_policy = bool(restrict), list(hosts), subresource_policy
    if block_private is not None:
        s.block_private = bool(block_private) or bool(restrict)   # 'only listed sites' never opens unlisted internal hosts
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


def is_ip(h: str) -> bool:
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
                    if parts.hostname and not is_ip(parts.hostname):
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
