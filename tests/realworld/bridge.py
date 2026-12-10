"""Real-website test bridge (runs on the machine that can reach the public internet).

It starts an isolated webmodel instance (own port, own data directory under tests/realworld/.run) and then executes
requests that are dropped into tests/realworld/inbox as JSON files, writing each answer to tests/realworld/outbox.
This lets an agent that can only reach the project folder - not this machine's network - drive real websites through
webmodel exactly the way any agent would: with an OPERATOR key and the agent tools only.

  inbox/<id>.json   {"tool": "open_session", "args": {...}}          -> outbox/<id>.json  {"ok": true, "result": ...}
                    {"op": "screenshot", "session_id": "s_..."}       -> outbox/<id>.jpg + outbox/<id>.json
                    {"op": "stop"}                                    -> shuts the instance down

Approvals and captcha take-over are for a person: open http://127.0.0.1:<port>/admin with the ADMIN_KEY written to
tests/realworld/.run/keys.env (the bridge itself never uses the admin key for agent requests and never approves).
Allowed hosts come from tests/realworld/hosts.txt (one per line). The bridge exits after 40 idle minutes.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
RUN, INBOX, OUTBOX = HERE / ".run", HERE / "inbox", HERE / "outbox"
PORT = int(os.environ.get("RW_PORT", "18900"))
IDLE_LIMIT = int(os.environ.get("RW_IDLE_MIN", "40")) * 60


def log(*a):
    line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(line, flush=True)
    with open(RUN / "bridge.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def main():
    for d in (RUN, INBOX, OUTBOX):
        d.mkdir(parents=True, exist_ok=True)
    for f in list(INBOX.glob("*.json")):
        f.unlink()
    hosts = [h.strip() for h in (HERE / "hosts.txt").read_text(encoding="utf-8").splitlines() if h.strip() and not h.startswith("#")]
    if os.environ.get("RW_HOSTS"):  # for testing the bridge itself against the local demo site
        hosts = [h.strip() for h in os.environ["RW_HOSTS"].split(",") if h.strip()]
    data = RUN / ("data-" + time.strftime("%Y%m%d-%H%M%S"))
    env = {**os.environ, "WM_DATA": str(data), "WM_ALLOWED_HOSTS": ",".join(hosts), "WM_SUBRESOURCE_POLICY": "public",
           "WM_LOG_JSON": "0", "WM_IDLE_TIMEOUT": "3600", "WM_STEP_TIMEOUT_MS": "15000", "WM_MAX_ELEMENTS": "500",
           "WM_HEADED": os.environ.get("RW_HEADED", "0")}
    py = sys.executable

    def user(name, role):
        out = subprocess.run([py, "-m", "webmodel", "user", "add", name, "--role", role], cwd=ROOT, env=env,
                             capture_output=True, text=True, check=True).stdout
        return out.strip().splitlines()[-1].split()[-1]
    admin_key, op_key = user("realworld-admin", "admin"), user("realworld-agent", "operator")
    keys = RUN / "keys.env"
    keys.write_text(f"ADMIN_KEY={admin_key}\nOP_KEY={op_key}\n")
    os.chmod(keys, 0o600)
    server = subprocess.Popen([py, "-m", "webmodel", "serve", "--port", str(PORT)], cwd=ROOT, env=env,
                              stdout=open(RUN / "server.log", "w"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{PORT}"
    http = httpx.Client(base_url=base, headers={"Authorization": f"Bearer {op_key}"}, timeout=300)
    for _ in range(120):
        try:
            if httpx.get(base + "/health", timeout=2).status_code == 200:
                break
        except Exception:
            time.sleep(0.5)
    else:
        log("server did not start; see", RUN / "server.log")
        server.kill()
        return 1
    (OUTBOX / "_ready.json").write_text(json.dumps({"ready": True, "port": PORT, "hosts": hosts, "started": time.time(),
                                                    "health": httpx.get(base + "/health").json()}, ensure_ascii=False))
    log(f"bridge ready on :{PORT}; allowed hosts: {hosts}")
    log(f"admin console for approvals / take-over: {base}/admin  (ADMIN_KEY is in {keys})")
    last = time.time()
    try:
        while time.time() - last < IDLE_LIMIT and server.poll() is None:
            reqs = sorted(INBOX.glob("*.json"), key=lambda p: p.stat().st_mtime)
            if not reqs:
                time.sleep(0.3)
                continue
            for f in reqs:
                last = time.time()
                rid = f.stem
                try:
                    req = json.loads(f.read_text(encoding="utf-8"))
                except Exception as e:  # noqa: BLE001 - half-written file: try again next round
                    if time.time() - f.stat().st_mtime < 2:
                        continue
                    req = {"op": "bad", "error": str(e)}
                f.unlink()
                t0 = time.time()
                out: dict = {"id": rid}
                try:
                    if req.get("op") == "stop":
                        log("stop requested")
                        (OUTBOX / f"{rid}.json").write_text(json.dumps({"id": rid, "ok": True, "stopped": True}))
                        return 0
                    if req.get("op") == "screenshot":
                        r = http.get(f"/v1/sessions/{req['session_id']}/screenshot.jpg", params={"quality": 60})
                        r.raise_for_status()
                        (OUTBOX / f"{rid}.jpg").write_bytes(r.content)
                        out.update(ok=True, file=f"{rid}.jpg", bytes=len(r.content))
                    elif req.get("tool"):
                        r = http.post("/v1/call", json={"name": req["tool"], "arguments": req.get("args") or {}})
                        body = r.json()
                        out.update(ok=r.status_code < 400, status=r.status_code, **({"result": body.get("result")}
                                   if r.status_code < 400 else {"error": body.get("error") or body.get("detail")}))
                    else:
                        out.update(ok=False, error=f"bad request: {req}")
                except Exception as e:  # noqa: BLE001
                    out.update(ok=False, error=f"{type(e).__name__}: {e}")
                out["seconds"] = round(time.time() - t0, 2)
                tmp = OUTBOX / f"{rid}.tmp"
                tmp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
                tmp.rename(OUTBOX / f"{rid}.json")
                log(req.get("tool") or req.get("op"), "->", "ok" if out.get("ok") else f"ERROR {str(out.get('error'))[:120]}",
                    f"({out['seconds']}s)")
        log("idle limit reached or server exited; shutting down")
        return 0
    finally:
        server.terminate()
        try:
            server.wait(10)
        except Exception:
            server.kill()
        (OUTBOX / "_ready.json").unlink(missing_ok=True)
        log("bridge stopped")


if __name__ == "__main__":
    sys.exit(main())
