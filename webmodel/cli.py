"""webmodel command line.

Service
  webmodel serve [--host 0.0.0.0] [--port 8800] [--stdio]
Users / admin (works directly on the data directory)
  webmodel user add NAME --role admin|operator|viewer [--tenant default]   -> prints the API key once
  webmodel user list | disable USER_ID | rotate USER_ID
  webmodel approvals [--tenant default]
  webmodel approve APPROVAL_ID [--note ...]  |  webmodel reject APPROVAL_ID [--note ...]
  webmodel secret set NAME [--tenant default]   (value read from stdin / prompt)
  webmodel purge
  webmodel backup [DIR]            consistent snapshot of the data directory (database, login states, uploads,
                                   page pictures) as one .tar.gz; safe while the service is running
One machine (Windows / macOS / Linux): install helper used by the start scripts
  webmodel local start|stop|status [--root DIR] [--port 8800]   reads config.env, creates keys.txt on first start
Local developer tools (no server)
  webmodel analyze URL -o page.kb.json | show page.kb.json | plan/do/run/codegen (see --help)
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys

from . import kb as K
from . import planner as P
from . import codegen as C


def _cli_admin(tenant: str):
    from .security import Principal
    return Principal("cli", "cli-admin", tenant, "admin")


def _out(obj, path=None):
    txt = json.dumps(obj, ensure_ascii=False, indent=2, default=str)
    if path:
        with open(path, "w", encoding="utf-8") as f:
            f.write(txt)
        print(f"saved -> {path}")
    else:
        print(txt)


def admin_main(argv) -> int:
    from .config import settings
    from .db import DB
    db = DB(settings().data / "webmodel.db")
    cmd = argv[0]
    ap = argparse.ArgumentParser(prog=f"webmodel {cmd}")
    if cmd == "user":
        ap.add_argument("op", choices=["add", "list", "disable", "rotate"])
        ap.add_argument("arg", nargs="?")
        ap.add_argument("--role", default="operator")
        ap.add_argument("--tenant", default="default")
        a = ap.parse_args(argv[1:])
        if a.op == "add":
            u, key = db.create_user(a.arg or "user", a.role, a.tenant)
            db.audit(a.tenant, "cli-admin", "create_user", u)
            print(json.dumps(u, ensure_ascii=False))
            print(f"API key (shown once): {key}")
        elif a.op == "list":
            _out(db.list_users())
        elif a.op == "disable":
            print("disabled" if db.disable_user(a.arg) else "no such user")
        elif a.op == "rotate":
            print(f"new API key: {db.rotate_key(a.arg)}")
        return 0
    if cmd in ("approve", "reject", "approvals"):
        ap.add_argument("id", nargs="?")
        ap.add_argument("--note", default="")
        ap.add_argument("--tenant", default="default")
        a = ap.parse_args(argv[1:])
        if cmd == "approvals":
            _out(db.list_approvals(a.tenant, "pending"))
            return 0
        r = db.decide_approval(a.tenant, a.id, "approved" if cmd == "approve" else "rejected", "cli-admin", a.note)
        db.audit(a.tenant, "cli-admin", "approval_decided", {"approval_id": a.id, "approved": cmd == "approve"})
        print(f"{a.id}: {r['status']}  (agent: re-send the step with approval_id, or resume_run)")
        return 0
    if cmd == "secret":
        ap.add_argument("op", choices=["set", "list", "delete"])
        ap.add_argument("name", nargs="?")
        ap.add_argument("--tenant", default="default")
        a = ap.parse_args(argv[1:])
        from .security import Vault
        if a.op == "set":
            val = sys.stdin.readline().rstrip("\n") if not sys.stdin.isatty() else getpass.getpass(f"value for {a.name}: ")
            Vault(db).put(a.tenant, a.name, val, "cli-admin")
            db.audit(a.tenant, "cli-admin", "put_secret", {"name": a.name})
            print(f"stored; use {{{{secret:{a.name}}}}}")
        elif a.op == "list":
            _out(db.list_secrets(a.tenant))
        else:
            print("deleted" if db.delete_secret(a.tenant, a.name) else "no such secret")
        return 0
    if cmd == "purge":
        _out(db.purge(settings().retention_days * 86400, settings().audit_retention_days * 86400))
        return 0
    if cmd == "backup":
        ap.add_argument("dest", nargs="?", default=".")
        a = ap.parse_args(argv[1:])
        print(backup(settings().data, a.dest))
        return 0
    return 2


def backup(data, dest) -> str:
    """Write <dest>/webmodel-backup-<time>.tar.gz. The database is copied with SQLite's online backup, so the service
    may keep running. The vault key (secret.key) is deliberately NOT included: keep it somewhere else, otherwise a
    stolen backup contains both the encrypted secrets and the key to them."""
    import sqlite3
    import tarfile
    import tempfile
    import time
    from pathlib import Path
    data, dest = Path(data), Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"webmodel-backup-{time.strftime('%Y%m%d-%H%M%S')}.tar.gz"
    with tempfile.TemporaryDirectory() as tmp:
        snap = Path(tmp) / "webmodel.db"
        src, dst = sqlite3.connect(str(data / "webmodel.db")), sqlite3.connect(str(snap))
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        with tarfile.open(out, "w:gz") as tar:
            tar.add(str(snap), arcname="webmodel.db")
            for sub in ("states", "uploads", "page_shots"):
                if (data / sub).exists():
                    tar.add(str(data / sub), arcname=sub)
    return str(out)


def _utf8_output():
    """Windows: output that goes to a file or a pipe would use the system code page (cp950, cp936, cp1252 ...), which
    cannot hold every character we print. Use UTF-8 there; a console window already shows Unicode correctly."""
    if os.name != "nt":
        return
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    _utf8_output()
    if argv and argv[0] == "serve":
        from .server import main as serve
        return serve(argv[1:])
    if argv and argv[0] == "local":
        from .local import main as local_main
        sys.exit(local_main(argv[1:]))
    if argv and argv[0] in ("user", "approve", "reject", "approvals", "secret", "purge", "backup"):
        sys.exit(admin_main(argv))

    ap = argparse.ArgumentParser(prog="webmodel", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="(local) analyse a URL into a knowledge-base file")
    a.add_argument("url")
    a.add_argument("-o", "--out", default="site.kb.json")
    a.add_argument("--no-explore", action="store_true")
    a.add_argument("--max-triggers", type=int, default=20)
    a.add_argument("--headed", action="store_true")
    s = sub.add_parser("show", help="print the compact page model")
    s.add_argument("kb")
    p = sub.add_parser("plan", help="instruction -> action plan")
    p.add_argument("kb")
    p.add_argument("instruction")
    p.add_argument("-o", "--out")
    p.add_argument("--rules", action="store_true")
    r = sub.add_parser("run", help="(local) execute a plan")
    r.add_argument("kb")
    r.add_argument("plan")
    d = sub.add_parser("do", help="(local) plan + run")
    d.add_argument("kb")
    d.add_argument("instruction")
    d.add_argument("--rules", action="store_true")
    d.add_argument("--save-plan")
    for x in (r, d):
        x.add_argument("--headed", action="store_true")
        x.add_argument("--slow", type=int, default=0)
        x.add_argument("--shots")
        x.add_argument("--report")
    g = sub.add_parser("codegen", help="plan -> standalone Playwright script")
    g.add_argument("kb")
    g.add_argument("plan")
    g.add_argument("-o", "--out", default="task.py")
    args = ap.parse_args(argv)

    if args.cmd == "analyze":
        from .analyzer import analyze
        kb = asyncio.run(analyze(args.url, explore=not args.no_explore, max_triggers=args.max_triggers,
                                 headless=not args.headed))
        K.save(kb, args.out)
        print(f"{len(kb['elements'])} elements, {len(kb['states'])} states -> {args.out}")
        print(K.to_text(kb))
    elif args.cmd == "show":
        print(K.to_text(K.load(args.kb)))
    elif args.cmd == "plan":
        kb = K.load(args.kb)
        pl = P.plan(kb, args.instruction, use_llm=False if args.rules else None)
        print(P.pretty(pl, kb))
        if pl.get("notes"):
            print("notes:", pl["notes"])
        if args.out:
            _out(pl, args.out)
    elif args.cmd in ("run", "do"):
        from .runner import run_plan
        kb = K.load(args.kb)
        if args.cmd == "run":
            pl = K.load(args.plan)
        else:
            pl = P.plan(kb, args.instruction, use_llm=False if args.rules else None)
            print(P.pretty(pl, kb))
            if args.save_plan:
                _out(pl, args.save_plan)
        rep = asyncio.run(run_plan(kb, pl, headless=not args.headed, kb_path=args.kb, slow_mo=args.slow,
                                   screenshot_dir=args.shots))
        print(f"{'OK' if rep['ok'] else 'FAILED'} in {rep['seconds']}s  outputs={json.dumps(rep['outputs'], ensure_ascii=False)}")
        if args.report:
            _out(rep, args.report)
        sys.exit(0 if rep["ok"] else 1)
    elif args.cmd == "codegen":
        kb, pl = K.load(args.kb), K.load(args.plan)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(C.generate(kb, pl, fname=args.out))
        print(f"saved -> {args.out}")


if __name__ == "__main__":
    main()
