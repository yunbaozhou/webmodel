# Contributing

How to work on webmodel. If you are an AI assistant, read [AGENTS.md](AGENTS.md) first.

## Set up

```bash
git clone https://github.com/yunbaozhou/webmodel && cd webmodel
python -m venv .venv && . .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
playwright install chromium                           # only if Google Chrome is not installed
cd console && npm ci && cd ..                         # only if you change the admin console
```

Python 3.10 or newer (3.12 is what CI uses); Node 22 for the console.

## Check your change

```bash
ruff check .                  # lint; must be clean
python tests/run_all.py       # unit + integration + admin console + local install helper, about 5 minutes
```

`tests/run_all.py` starts its own demo site and server on its own ports with a temporary data directory, so it does not
touch a webmodel service that is already running. It runs on Windows, macOS and Linux.

| Stage | What it covers |
| --- | --- |
| `tests/unit/` (pytest) | pure logic: network policy, risk classes, storage, scheduling, packaging helpers |
| `tests/test_production.py` | the service end to end through its API against the demo site in `demo/` |
| `tests/test_console.py` | the admin console in a real browser |
| `tests/test_local.py` | the local install helper the start scripts call |
| `tests/check_wheel.py` (CI) | the built wheel contains every sub-package and the console build |

Changed the console? Run `npm run build` in `console/` and commit the result in `webmodel/console/`; CI fails if the
committed build does not match the source. New interface text goes into `console/src/en.json` as well
(`python console/scripts/i18n.py` lists what is missing and regenerates Simplified Chinese).

A bug found on a real website gets a page in `demo/lab/` that reproduces it, and a test.

## Conventions

- **Layout.** Interfaces (`server.py`, `cli.py`) call `tools/`, which calls `engine/`, which uses the domain modules
  (`executor.py`, `analyzer.py`, `db/`, `security/`, ...). Dependencies only go in that direction; no import cycles.
  A new capability belongs in the engine module for its area, gets a tool in `tools/agent.py` or `tools/admin.py`,
  and every interface (MCP, REST, schemas, console) picks it up from the registry.
- **One implementation.** The start scripts for all systems call `webmodel/local.py`; do not re-implement its steps in
  shell or batch. The version number lives in `webmodel/version.py` only.
- **Three operating systems.** `pathlib` for paths, explicit `encoding=` for text files, `security.private_file` instead
  of `chmod`. `.bat` files are ASCII with CRLF line endings; `.command` and `.sh` files use LF (`.gitattributes`).
- **Nothing machine-specific or secret in git.** `config.env`, `keys.txt`, `wm_data/` and logs are ignored. No archives,
  backups or one-off scripts in the tree.
- **Say what was not verified.** Pull requests and the changelog state plainly what was tested where, and what was not.

## Commits and pull requests

[Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `ci:`,
`chore:`). One branch and one pull request per change; CI must be green on Linux, Windows and macOS before merging.
Update `CHANGELOG.md` and the affected manuals in `docs/` in the same pull request.

## Releasing

1. Set the version in `webmodel/version.py` (and `console/package.json`), add the section to `CHANGELOG.md`.
2. Merge to `main` with CI green.
3. Create the release and tag `vX.Y.Z` on GitHub.
