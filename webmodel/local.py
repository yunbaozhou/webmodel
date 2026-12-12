"""Run webmodel on one machine: the same steps on Windows, macOS and Linux.

  python -m webmodel local start  [--port 8800] [--demo-port 8765] [--no-demo] [--no-browser] [--root DIR]
  python -m webmodel local stop   [--root DIR]
  python -m webmodel local status [--root DIR]

ROOT (default: the current directory) is the project folder. It holds config.env (startup settings, created from
config.env.example on the first start), keys.txt (the API keys, created on the first start), wm_data/ (all data),
server.log / demo.log and the two pid files.
`start` is safe to repeat: it replaces a running instance and keeps the existing users and data.
The start scripts in scripts/macos and scripts/windows prepare Python and then call this.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PIDS = ((".server.pid", re.compile(r"-m\s+webmodel\s+serve\b")), (".demo.pid", re.compile(r"-m\s+http\.server\b")))
USERS = (("ADMIN_KEY", "admin", "admin"), ("OP_KEY", "my-agent", "operator"), ("VIEW_KEY", "viewer", "viewer"))


def read_env_file(path) -> dict:
    """KEY=VALUE lines as written in config.env: # comments, optional quotes, optional `export`."""
    out = {}
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():   # utf-8-sig: Notepad may add a BOM
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        k, sep, v = line.partition("=")
        k, v = k.strip(), v.strip()
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            continue
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        else:
            v = re.sub(r"\s+#.*$", "", v)
        out[k] = v
    return out


def build_env(root: Path, demo_port: int = 8765, base=None) -> dict:
    """Environment for the service: built-in local defaults, then config.env on top (it is the local configuration)."""
    env = dict(os.environ if base is None else base)
    env.update({"WM_DATA": str(root / "wm_data"), "WM_LOG_JSON": "0", "WM_RESTRICT_HOSTS": "0", "WM_BLOCK_PRIVATE": "0",
                "WM_ALLOWED_HOSTS": f"127.0.0.1:{demo_port},localhost:{demo_port}"})   # the demo site is a local address
    if (root / "config.env").is_file():
        env.update(read_env_file(root / "config.env"))
    env["PYTHONUTF8"] = "1"            # logs and piped output are UTF-8 on every system
    pkg_parent = str(Path(__file__).resolve().parent.parent)
    env["PYTHONPATH"] = os.pathsep.join(x for x in (pkg_parent, env.get("PYTHONPATH")) if x)
    return env


# ---------------------------------------------------------------------------------------------------- processes
def _cmdline(pid: int) -> str | None:
    """Command line of a running process, or None if there is no such process."""
    try:
        if os.name == "nt":
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                  f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"],
                                 capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL).stdout
        elif Path(f"/proc/{int(pid)}/cmdline").exists():
            out = Path(f"/proc/{int(pid)}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        else:
            out = subprocess.run(["ps", "-p", str(int(pid)), "-o", "command="], capture_output=True, text=True,
                                 timeout=10).stdout
        return out.strip() or None
    except Exception:
        return None


def _kill(pid: int, wait_s: float = 10.0) -> bool:
    """Stop a process we started, with its children (the browser). True when it is gone."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, stdin=subprocess.DEVNULL)
    else:
        try:
            os.killpg(pid, signal.SIGTERM)       # we start it as its own process group
        except (ProcessLookupError, PermissionError):
            try:
                os.kill(pid, signal.SIGTERM)     # started some other way (e.g. by the macOS script)
            except ProcessLookupError:
                return True
    end = time.time() + wait_s
    while time.time() < end:
        if _cmdline(pid) is None:
            return True
        time.sleep(0.3)
    if os.name != "nt":
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            return True
        time.sleep(0.5)
    return _cmdline(pid) is None


def _spawn(cmd: list, env: dict, cwd: Path, logfile: Path) -> subprocess.Popen:
    """Start a background process that keeps running after this command (and its window) is gone."""
    kw: dict = {}
    if os.name == "nt":
        # its own hidden console: no window pops up, and closing the install window does not stop the service
        kw["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    with open(logfile, "wb") as log:
        return subprocess.Popen(cmd, env=env, cwd=str(cwd), stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, **kw)


def _port_busy(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", int(port))) == 0


def _health(port: int) -> dict | None:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # never through a system proxy
        with opener.open(f"http://127.0.0.1:{int(port)}/health", timeout=2) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _tail(path: Path, n: int = 25) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
    except OSError:
        return ""


# ------------------------------------------------------------------------------------------------------- steps
def stop(root: Path, quiet: bool = False) -> int:
    stopped = 0
    for name, ours in PIDS:
        f = root / name
        if not f.exists():
            continue
        try:
            pid = int(f.read_text().strip())
        except (ValueError, OSError):
            pid = 0
        cl = _cmdline(pid) if pid > 0 else None
        if cl and ours.search(cl):
            if _kill(pid):
                stopped += 1
                if not quiet:
                    print(f"已停止 {pid}")
            else:
                print(f"進程 {pid} 沒有退出，請手動結束它", file=sys.stderr)
        elif cl and not quiet:
            print(f"{name} 裡的進程號 {pid} 現在屬於別的程序，沒有動它")
        try:
            f.unlink()
        except OSError:
            pass
    return stopped


def ensure_config(root: Path) -> None:
    """First start: config.env (this machine's startup settings, not in git) is made from config.env.example."""
    cfg, example = root / "config.env", root / "config.env.example"
    if not cfg.exists() and example.is_file():
        cfg.write_bytes(example.read_bytes())
        print("== 已從 config.env.example 生成 config.env（這台機器的啟動配置）")


def ensure_browser(env: dict) -> None:
    from .analyzer import chrome_path
    if env.get("WM_USE_BUNDLED"):
        return
    exe = chrome_path(env)
    if exe:
        print(f"== 瀏覽器：{exe}")
        return
    print("== 沒有找到 Google Chrome" + (" 或 Microsoft Edge" if os.name == "nt" else "")
          + "，下載 Playwright Chromium（約 150MB）")
    if subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], env=env).returncode:
        raise SystemExit("瀏覽器下載失敗。請安裝 Google Chrome 後再運行一次。")
    env["WM_USE_BUNDLED"] = "1"


def ensure_users(root: Path, env: dict) -> bool:
    """First start: create one admin, one operator (for the agent) and one viewer; their keys go to keys.txt only."""
    from .security import private_file
    keys = root / "keys.txt"
    if keys.exists():
        return False
    print("== 創建用戶")
    lines = []
    for var, name, role in USERS:
        r = subprocess.run([sys.executable, "-m", "webmodel", "user", "add", name, "--role", role], env=env,
                           cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode or not r.stdout.strip():
            raise SystemExit(f"創建用戶 {name} 失敗：\n{r.stderr.strip()}")
        lines.append(f"{var}={r.stdout.strip().splitlines()[-1].split()[-1]}\n")
    keys.write_text("".join(lines), encoding="utf-8")
    if not private_file(keys):
        print("   注意：沒能把 keys.txt 設成只有你能讀，請自行檢查這個文件的權限", file=sys.stderr)
    return True


def start(root: Path, port: int | None, demo_port: int, demo: bool, browser: bool) -> int:
    print(f"== webmodel 本機啟動，目錄：{root}")
    ensure_config(root)
    env = build_env(root, demo_port)
    port = int(port or env.get("WM_PORT") or 8800)
    stop(root, quiet=True)
    for _ in range(20):                       # the old instance may need a moment to release the port
        if not _port_busy(port):
            break
        time.sleep(0.5)
    else:
        print(f"端口 {port} 被別的程序佔用。請先關掉它，或在 config.env 裡用 WM_PORT 換一個端口。", file=sys.stderr)
        return 2
    ensure_browser(env)
    ensure_users(root, env)
    print("== 允許訪問哪些網站：在管理台「系統」頁查看和修改，保存後立即生效（啟動配置在 config.env）")
    py = sys.executable
    has_demo = demo and (root / "demo").is_dir()
    if has_demo and _port_busy(demo_port):
        print(f"   端口 {demo_port} 已被佔用，跳過演示站")
        has_demo = False
    if has_demo:
        d = _spawn([py, "-m", "http.server", str(demo_port), "--bind", "127.0.0.1", "-d", "demo"], env, root,
                   root / "demo.log")
        (root / ".demo.pid").write_text(str(d.pid))
    srv = _spawn([py, "-m", "webmodel", "serve", "--port", str(port)], env, root, root / "server.log")
    (root / ".server.pid").write_text(str(srv.pid))
    print("== 等待服務啟動")
    h = None
    for _ in range(180):
        h = _health(port)
        if h or srv.poll() is not None:
            break
        time.sleep(0.5)
    if not h:
        print("服務沒有啟動成功。server.log 的最後幾行：\n" + _tail(root / "server.log"), file=sys.stderr)
        stop(root, quiet=True)
        return 1
    if has_demo:                              # "started" must mean the demo site answers too
        for _ in range(40):
            if _port_busy(demo_port):
                break
            time.sleep(0.25)
        else:
            print(f"   演示站沒有在端口 {demo_port} 上啟動，看 demo.log", file=sys.stderr)
            has_demo = False
    base = f"http://127.0.0.1:{port}"
    stop_hint = {"nt": r"雙擊 scripts\windows\stop.bat", "darwin": "雙擊 scripts/macos/stop.command"}.get(
        "nt" if os.name == "nt" else sys.platform, "python -m webmodel local stop")
    print(json.dumps(h, ensure_ascii=False))
    print(f"""
==================== webmodel 已啟動 ====================
 管理台   {base}/admin
 API 文檔 {base}/docs""" + (f"""
 演示站   http://127.0.0.1:{demo_port}/shop/login.html""" if has_demo else "") + f"""
 API Key  見本目錄 keys.txt（ADMIN_KEY 登錄管理台，OP_KEY 給 agent）
 日誌     server.log    停止：{stop_hint}
==========================================================""")
    if browser and not os.environ.get("WM_NO_BROWSER"):
        try:
            import webbrowser
            webbrowser.open(f"{base}/admin")
        except Exception:
            pass
    return 0


def status(root: Path, port: int | None) -> int:
    env = build_env(root)
    port = int(port or env.get("WM_PORT") or 8800)
    h = _health(port)
    if h:
        print(f"正在運行 http://127.0.0.1:{port}/admin  " + json.dumps(h, ensure_ascii=False))
        return 0
    print(f"沒有在運行（端口 {port}）")
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="webmodel local", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("op", choices=["start", "stop", "status"])
    ap.add_argument("--root", default=".", help="project folder (config.env, keys.txt, wm_data/); default: current directory")
    ap.add_argument("--port", type=int, help="service port (default: WM_PORT in config.env, else 8800)")
    ap.add_argument("--demo-port", type=int, default=8765)
    ap.add_argument("--no-demo", action="store_true", help="do not start the demo site")
    ap.add_argument("--no-browser", action="store_true", help="do not open the admin console in the browser")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    if a.op == "start":
        return start(root, a.port, a.demo_port, not a.no_demo, not a.no_browser)
    if a.op == "stop":
        stop(root)
        print("webmodel 已停止")
        return 0
    return status(root, a.port)
