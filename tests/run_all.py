#!/usr/bin/env python3
"""Full test run on Windows, macOS and Linux: unit tests + integration tests against a fresh, isolated server.

  python tests/run_all.py [--report test-report.log]

It uses its own ports and its own temporary data directory, so a webmodel service that is already running on this
machine (8800 / 8765) and its data are never touched. Environment: PORT, DEMO_PORT, AUX_PORT, LOCAL_PORT (ports),
PY (interpreter for the child processes, default: the one running this script), SHOTS (console screenshots),
WM_TEST_TMP (where the temporary data directory is created).
tests/run_all.sh is a wrapper around this file.
"""
import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = os.environ.get("PY") or sys.executable
if os.path.dirname(PY):
    # ".venv/bin/python" from run_all.sh: some stages start it from another folder. abspath, not resolve():
    # following the symlink would leave the virtual environment.
    PY = os.path.abspath(PY)
_report = None


def say(text=""):
    print(text, flush=True)
    if _report:
        _report.write(text + "\n")
        _report.flush()


def run(cmd, env) -> int:
    """Run one stage, passing its output through (and into the report)."""
    p = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         encoding="utf-8", errors="replace")
    for line in p.stdout:
        say(line.rstrip("\n"))
    return p.wait()


def busy(port) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", int(port))) == 0


def healthy(port) -> bool:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def kill(p):
    if p is None or p.poll() is not None:
        return
    if os.name == "nt":      # the whole tree: python -> browser driver -> browser
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    else:
        p.terminate()
    try:
        p.wait(timeout=15)
    except subprocess.TimeoutExpired:
        p.kill()


def show_server_errors(log: Path, blocks: int = 3, lines: int = 45) -> None:
    """When a stage fails, the reason is often an exception inside the service: print the last few tracebacks from its
    log, so that a failure on a machine nobody can log in to (CI) can be understood from the job output."""
    try:
        text = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return
    starts = [i for i, line in enumerate(text) if "Traceback (most recent call last)" in line][-blocks:]
    if not starts:
        say("(no exception in the service log)")
    for i in starts:
        end = next((k for k in range(i + 1, min(len(text), i + 400)) if text[k][:1] not in (" ", "")), len(text) - 1)
        block = text[i:end + 1]
        # the frames inside this project say where it happened; the library frames around them are noise
        own = [k for k, line in enumerate(block) if "site-packages" not in line and line.lstrip().startswith("File ")]
        keep = sorted({0, len(block) - 1} | {k for o in own for k in (o, o + 1)})
        say(f"-- service log, line {i + 1}:")
        say("\n".join([*text[max(0, i - 2): i], *(block[k] for k in keep if k < len(block))][:lines]))


def main() -> int:
    global _report
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", help="also write everything printed to this file")
    a = ap.parse_args()
    if a.report:
        _report = open(a.report, "w", encoding="utf-8")
    port, demo_port, aux_port, local_port = (int(os.environ.get(k, d)) for k, d in
                                             (("PORT", 18800), ("DEMO_PORT", 18765), ("AUX_PORT", 18766),
                                              ("LOCAL_PORT", 18801)))
    for p in (port, demo_port, aux_port, local_port):
        if busy(p):
            say(f"port {p} is in use; set PORT / DEMO_PORT / AUX_PORT / LOCAL_PORT to free ports and run again")
            return 2
    data = Path(tempfile.mkdtemp(prefix="wm_test_", dir=os.environ.get("WM_TEST_TMP") or None))  # never an existing data directory
    logs = data / "logs"
    logs.mkdir()
    env = dict(os.environ, WM_DATA=str(data), PYTHONUTF8="1")
    env.pop("WM_TZ", None)
    demo = server = None
    try:
        demo = subprocess.Popen([PY, "-m", "http.server", str(demo_port), "--bind", "127.0.0.1", "-d", "demo"],
                                cwd=str(ROOT), env=env, stdout=open(logs / "demo.log", "wb"), stderr=subprocess.STDOUT)
        for var, name, role in (("ADMIN_KEY", "boss", "admin"), ("OP_KEY", "agent1", "operator"),
                                ("VIEW_KEY", "auditor", "viewer")):
            out = subprocess.run([PY, "-m", "webmodel", "user", "add", name, "--role", role], cwd=str(ROOT), env=env,
                                 capture_output=True, encoding="utf-8", errors="replace")
            if out.returncode:
                say(out.stdout + out.stderr)
                return 1
            env[var] = out.stdout.strip().splitlines()[-1].split()[-1]
        server = subprocess.Popen([PY, "-m", "webmodel", "serve", "--port", str(port)], cwd=str(ROOT),
                                  env=dict(env, WM_ALLOWED_HOSTS=f"127.0.0.1:{demo_port},127.0.0.1:{aux_port}",
                                           WM_LOG_JSON="1", WM_ON_STUCK="fail", WM_APPROVAL_WAIT="0"),   # runs fail at once unless a test asks to pause
                                  stdout=open(logs / "server.log", "wb"), stderr=subprocess.STDOUT)
        for _ in range(120):
            if healthy(port) or server.poll() is not None:
                break
            time.sleep(0.5)
        if not healthy(port):
            say(f"server did not start; see {logs / 'server.log'}")
            say("\n".join((logs / "server.log").read_text(encoding="utf-8", errors="replace").splitlines()[-20:]))
            return 1
        tenv = dict(env, WM_URL=f"http://127.0.0.1:{port}", DEMO=f"http://127.0.0.1:{demo_port}",
                    AUX_PORT=str(aux_port), LOCAL_PORT=str(local_port), PYTHON=PY)
        stages = (("unit tests", [PY, "-m", "pytest", "-q", "tests/unit"]),
                  (f"production integration (server :{port}, demo :{demo_port}, logs {logs})", [PY, "tests/test_production.py"]),
                  ("admin console in a real browser", [PY, "tests/test_console.py"]),
                  (f"local install helper (config.env, keys.txt, start / stop; :{local_port})", [PY, "tests/test_local.py"]))
        for title, cmd in stages:
            say(f"== {title}")
            rc = run(cmd, tenv)
            if rc:
                say(f"== FAILED: {title} (exit code {rc})")
                show_server_errors(logs / "server.log")
                return rc
        say("== all stages passed")
        return 0
    finally:
        kill(server)
        kill(demo)


if __name__ == "__main__":
    sys.exit(main())
