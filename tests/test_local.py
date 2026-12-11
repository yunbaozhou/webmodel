"""The local install helper (`python -m webmodel local start|stop|status`) in a scratch project folder.
This is what the start scripts in scripts/macos and scripts/windows run, so it is the part of an installation that
can be tested automatically on every system:  LOCAL_PORT=18801 python tests/test_local.py
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PY = os.environ.get("PYTHON") or sys.executable
if os.path.dirname(PY):
    PY = os.path.abspath(PY)      # it is started from the scratch folder (not resolve(): keep the virtual environment)
PORT = int(os.environ.get("LOCAL_PORT", 18801))
results: list[tuple[str, bool]] = []


def check(label, cond, extra=""):
    results.append((label, bool(cond)))
    print(f"{'PASS' if cond else 'FAIL'}  {label}" + (f"   {str(extra)[:300]}" if extra and not cond else ""), flush=True)
    return cond


def local(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("WM_") or k in ("WM_USE_BUNDLED", "WM_CHROME")}
    env.update(PYTHONUTF8="1", PYTHONPATH=str(ROOT), WM_NO_BROWSER="1")
    return subprocess.run([PY, "-m", "webmodel", "local", *args, "--root", str(root)], cwd=str(root), env=env,
                          capture_output=True, encoding="utf-8", errors="replace", timeout=300)


def get(path, key=None):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", method="POST" if key else "GET",
                                 data=b"{}" if key else None,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"} if key else {})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def up():
    try:
        return get("/health").get("ok") is True
    except Exception:
        return False


def main():
    root = Path(tempfile.mkdtemp(prefix="wm_local_"))
    # as Notepad on Windows would save it: BOM, CRLF, quotes, a comment
    (root / "config.env").write_bytes("﻿# 本機配置\r\nWM_ALLOWED_HOSTS=\"example.test:8443,127.0.0.1:8765\"\r\n"
                                      "WM_SUBRESOURCE_POLICY=strict   # 注釋\r\nWM_TZ='Asia/Jakarta'\r\n".encode("utf-8"))
    sleeper = None
    try:
        r = local(root, "start", "--port", str(PORT), "--no-demo")
        check("L1 start: installs nothing twice, creates users, service answers /health", r.returncode == 0 and up(),
              r.stdout[-600:] + r.stderr[-600:])
        keys = dict(l.split("=", 1) for l in (root / "keys.txt").read_text(encoding="utf-8").split()) \
            if (root / "keys.txt").exists() else {}
        private = os.name == "nt" or stat.S_IMODE((root / "keys.txt").stat().st_mode) == 0o600
        check("L2 keys.txt has the three keys, is readable only by the owner, and the keys are not printed",
              set(keys) == {"ADMIN_KEY", "OP_KEY", "VIEW_KEY"} and private
              and not any(v in r.stdout + r.stderr for v in keys.values()), sorted(keys))
        info = get("/v1/admin/system_info", keys.get("ADMIN_KEY", "")).get("result", {})
        st = info.get("settings", {})
        check("L3 config.env is applied (BOM, CRLF, quotes and comments handled)",
              st.get("allowed_hosts") == ["example.test:8443", "127.0.0.1:8765"] and st.get("subresource_policy") == "strict"
              and st.get("restrict_hosts") is False,      # a local install does not restrict public websites by default
              st)
        check("L4 data, log and pid files live in the project folder", (root / "wm_data" / "webmodel.db").exists()
              and (root / "server.log").exists() and (root / ".server.pid").exists())
        check("L5 status reports the running service", local(root, "status", "--port", str(PORT)).returncode == 0)

        pid1 = (root / ".server.pid").read_text()
        before = (root / "keys.txt").read_bytes()
        r = local(root, "start", "--port", str(PORT), "--no-demo")
        check("L6 start again: replaces the running instance, keeps users and keys", r.returncode == 0 and up()
              and (root / ".server.pid").read_text() != pid1 and (root / "keys.txt").read_bytes() == before,
              r.stdout[-400:] + r.stderr[-400:])
        try:
            ok = get("/v1/admin/system_info", keys.get("ADMIN_KEY", "")).get("result", {}).get("version")
        except Exception as e:
            ok = None
            print("   ", e)
        check("L7 the first key still works after the restart", bool(ok))

        r = local(root, "stop")
        time.sleep(1)
        check("L8 stop: service is gone, pid file removed", r.returncode == 0 and not up()
              and not (root / ".server.pid").exists(), r.stdout + r.stderr)
        check("L9 status reports a stopped service", local(root, "status", "--port", str(PORT)).returncode == 1)

        sleeper = subprocess.Popen([PY, "-c", "import time; time.sleep(120)"])
        (root / ".server.pid").write_text(str(sleeper.pid))
        time.sleep(0.5)
        r = local(root, "stop")
        check("L10 a stale pid file that now points at another program: that program is left alone",
              sleeper.poll() is None and not (root / ".server.pid").exists(), r.stdout + r.stderr)

        from webmodel.local import build_env, ensure_config, read_env_file
        fresh = root / "fresh"
        fresh.mkdir()
        (fresh / "config.env.example").write_text("WM_PORT=8801\n", encoding="utf-8")
        ensure_config(fresh)
        made = (fresh / "config.env").read_text(encoding="utf-8")
        (fresh / "config.env").write_text("WM_PORT=9000\n", encoding="utf-8")
        ensure_config(fresh)
        check("L13 the first start makes config.env from config.env.example and never overwrites an existing one",
              made == "WM_PORT=8801\n" and (fresh / "config.env").read_text(encoding="utf-8") == "WM_PORT=9000\n", made)
        f = root / "x.env"
        f.write_text("export A=1\nB = two words \nC=\"quoted # not a comment\"\n# D=4\nbad line\n1X=no\n", encoding="utf-8")
        check("L11 env file syntax", read_env_file(f) == {"A": "1", "B": "two words", "C": "quoted # not a comment"},
              read_env_file(f))
        e = build_env(root, 9999, base={"WM_ALLOWED_HOSTS": "from-shell", "PATH": "x"})
        check("L12 config.env wins over built-in defaults and the shell; data goes to <root>/wm_data",
              e["WM_ALLOWED_HOSTS"].startswith("example.test") and e["WM_DATA"] == str(root / "wm_data")
              and e["WM_TZ"] == "Asia/Jakarta" and e["PYTHONUTF8"] == "1", {k: v for k, v in e.items() if k.startswith("WM_")})
    finally:
        local(root, "stop")
        if sleeper and sleeper.poll() is None:
            sleeper.kill()
        shutil.rmtree(root, ignore_errors=True)
    failed = [l for l, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILED:", *failed, sep="\n  ")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
