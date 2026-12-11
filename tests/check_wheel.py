"""Build the wheel and check that an installation from it would be complete (CI runs this on Linux).

An editable install (pip install -e .) finds every file in the source tree, so a packaging mistake - a sub-package or
the console build left out - only shows when the project is installed for real, as the Dockerfile does.

  python tests/check_wheel.py
"""
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NEEDED = ["webmodel/__init__.py", "webmodel/version.py", "webmodel/extract.js", "webmodel/console/index.html",
          "webmodel/engine/core.py", "webmodel/engine/actions.py", "webmodel/db/core.py", "webmodel/security/network.py",
          "webmodel/tools/registry.py"]


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from webmodel.version import VERSION
    had_build = (ROOT / "build").exists()
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([sys.executable, "-m", "pip", "wheel", str(ROOT), "--no-deps", "-q", "-w", d],
                           capture_output=True, text=True)
        if not had_build:                       # the build leaves a build/ folder in the source tree: remove ours
            shutil.rmtree(ROOT / "build", ignore_errors=True)
        if r.returncode:
            print(r.stdout + r.stderr)
            return 1
        wheel = next(Path(d).glob("webmodel-*.whl"))
        names = set(zipfile.ZipFile(wheel).namelist())
    missing = [n for n in NEEDED if n not in names]
    assets = [n for n in names if n.startswith("webmodel/console/assets/")]
    stray = [n for n in names if n.split("/")[0] not in ("webmodel",) and ".dist-info" not in n]
    ok = not missing and len(assets) >= 2 and not stray and wheel.name.startswith(f"webmodel-{VERSION}-")
    print(f"{wheel.name}: {len(names)} files, {len(assets)} console assets"
          + (f"; MISSING {missing}" if missing else "") + (f"; UNEXPECTED top-level {stray[:5]}" if stray else "")
          + ("" if wheel.name.startswith(f"webmodel-{VERSION}-") else f"; version is not {VERSION}"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
