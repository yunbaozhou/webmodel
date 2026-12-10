"""Egress proxy: the network guard enforced at connection level.

The request guard (security.install_guard) sees the requests a page *starts*. It does not see what happens after
that: redirect hops, WebSocket connections and requests answered through a service worker never reach a Playwright
route handler. So the browser is launched with this in-process forward proxy as its only way out, and every TCP
connection it opens - whatever caused it - is checked with the same policy (security.check_host):

  * allowlist (host, wildcard, optional :port) in strict mode;
  * internal / loopback / link-local / cloud-metadata addresses refused unless listed explicitly;
  * webmodel's own port refused;
  * for hosts that are not explicitly allowlisted the connection goes to the address that was checked
    (no second DNS lookup, which closes the DNS-rebinding window).

HTTPS is tunnelled (CONNECT), so the proxy sees host:port only; plain HTTP is forwarded one request per connection.
WM_UPSTREAM_PROXY=http://host:port chains to a corporate proxy.
"""
from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

from . import security as S
from .config import settings
from .obs import log, warn

_HOP = (b"proxy-connection", b"proxy-authorization", b"connection", b"keep-alive")


def _hostport(target: str, default: int) -> tuple[str, int]:
    t = target.strip()
    if t.startswith("["):
        h, _, rest = t[1:].partition("]")
        return h, int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit() else default
    h, sep, p = t.rpartition(":")
    if sep and p.isdigit():
        return h, int(p)
    return t, default


class EgressProxy:
    def __init__(self, on_block=None, upstream: str | None = "settings"):
        self.on_block = on_block
        self.upstream = settings().upstream_proxy if upstream == "settings" else upstream
        self.server: asyncio.AbstractServer | None = None
        self.port: int | None = None
        self.blocked = 0
        self._tasks: set[asyncio.Task] = set()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def start(self):
        if self.server is None:
            self.server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
            self.port = self.server.sockets[0].getsockname()[1]
            u = urlsplit(self.upstream) if self.upstream else None
            if u and u.port == self.port and (u.hostname or "") in ("127.0.0.1", "localhost", "::1"):
                self.upstream = None  # pointing at ourselves would loop forever
                warn("WM_UPSTREAM_PROXY points at webmodel's own egress proxy; ignoring it")
            log("egress proxy listening", port=self.port, policy=settings().subresource_policy,
                upstream=self.upstream or "")
        return self

    async def stop(self):
        if self.server is not None:
            self.server.close()
            for t in list(self._tasks):
                t.cancel()
            try:
                await asyncio.wait_for(self.server.wait_closed(), 2)
            except Exception:
                pass
            self.server = None

    async def _accept(self, reader, writer):
        t = asyncio.current_task()
        self._tasks.add(t)
        try:
            await self._serve(reader, writer)
        except (asyncio.CancelledError, ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, OSError):
            pass
        except Exception as e:  # noqa: BLE001
            warn(f"egress proxy error: {type(e).__name__}: {e}")
        finally:
            self._tasks.discard(t)
            _close(writer)

    async def decide(self, host: str, port: int) -> str:
        """Raise S.Blocked, or return the address to connect to."""
        s = settings()
        h = host.lower().strip("[]")
        ips = None if S._is_ip(h) else await S.resolve_async(h)
        S.check_host(h, port, relaxed=s.subresource_policy == "public", ips=ips)
        if S._host_allowed_explicitly(h, s.allowed_hosts, port) or not ips:
            return h
        v4 = [ip for ip in ips if ":" not in ip]
        return (v4 or ips)[0]  # connect to the address that passed the check

    async def _refuse(self, writer, host: str, port: int, why: str):
        self.blocked += 1
        if self.on_block:
            try:
                self.on_block(f"{host}:{port}", why)
            except Exception:
                pass
        body = f"webmodel blocked this connection: {why}\n".encode()
        writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain; charset=utf-8\r\nConnection: close\r\n"
                     b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        await writer.drain()

    async def _open(self, addr: str, port: int):
        return await asyncio.wait_for(asyncio.open_connection(addr, port), 20)

    async def _serve(self, reader, writer):
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
        lines = head[:-4].split(b"\r\n")
        try:
            method, target, version = lines[0].decode("latin-1").split(" ", 2)
        except ValueError:
            return
        up = self.upstream
        if method.upper() == "CONNECT":
            host, port = _hostport(target, 443)
            try:
                addr = await self.decide(host, port)
            except S.Blocked as e:
                return await self._refuse(writer, host, port, str(e))
            try:
                if up:
                    ur, uw = await self._via_upstream(up, host, port)
                else:
                    ur, uw = await self._open(addr, port)
            except Exception as e:  # noqa: BLE001
                writer.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                log("egress connect failed", host=host, port=port, error=str(e)[:120])
                return
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await writer.drain()
            return await _relay(reader, writer, ur, uw)

        parts = urlsplit(target)
        if parts.scheme not in ("http", "ws") or not parts.hostname:
            writer.write(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            return await writer.drain()
        host, port = parts.hostname, parts.port or 80
        try:
            addr = await self.decide(host, port)
        except S.Blocked as e:
            return await self._refuse(writer, host, port, str(e))
        upgrade = any(l.lower().startswith(b"upgrade:") for l in lines[1:])
        hdrs = [l for l in lines[1:] if l.split(b":", 1)[0].strip().lower() not in _HOP]
        hdrs.append(b"Connection: Upgrade" if upgrade else b"Connection: close")
        try:
            if up:
                u = urlsplit(up)
                ur, uw = await self._open(u.hostname, u.port or 8080)
                first = lines[0]  # absolute form goes to the next proxy unchanged
            else:
                ur, uw = await self._open(addr, port)
                path = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
                first = f"{method} {path} {version}".encode("latin-1")
        except Exception as e:  # noqa: BLE001
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            log("egress connect failed", host=host, port=port, error=str(e)[:120])
            return
        uw.write(first + b"\r\n" + b"\r\n".join(hdrs) + b"\r\n\r\n")
        await uw.drain()
        await _relay(reader, writer, ur, uw)

    async def _via_upstream(self, up: str, host: str, port: int):
        u = urlsplit(up)
        ur, uw = await self._open(u.hostname, u.port or 8080)
        hp = f"{host}:{port}"
        uw.write(f"CONNECT {hp} HTTP/1.1\r\nHost: {hp}\r\n\r\n".encode())
        await uw.drain()
        resp = await asyncio.wait_for(ur.readuntil(b"\r\n\r\n"), 20)
        if b" 200" not in resp.split(b"\r\n", 1)[0]:
            _close(uw)
            raise ConnectionError(f"upstream proxy refused {hp}: {resp[:60]!r}")
        return ur, uw


def _close(writer):
    try:
        writer.close()
    except Exception:
        pass


async def _pipe(reader, writer):
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError, asyncio.CancelledError):
        pass


async def _relay(cr, cw, ur, uw):
    a = asyncio.ensure_future(_pipe(cr, uw))
    b = asyncio.ensure_future(_pipe(ur, cw))
    try:
        await asyncio.wait({a, b}, return_when=asyncio.FIRST_COMPLETED)
        if a.done() and not b.done():  # client finished sending: let the response drain
            try:
                uw.write_eof()
            except Exception:
                pass
            await asyncio.wait({b}, timeout=30)
    finally:
        for t in (a, b):
            t.cancel()
        _close(uw)
        _close(cw)
