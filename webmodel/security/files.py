"""Files that hold keys or belong to one tenant: owner-only permissions and safe paths."""
from __future__ import annotations

import os
import re
from pathlib import Path

from ..config import settings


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
