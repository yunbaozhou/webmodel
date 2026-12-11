# Security

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's private reporting for this repository
(Security -> Report a vulnerability) so the report stays confidential until a fix is available. Include what you
did, what happened, and the version (`/health` shows it).

Fixes are made on the latest release only.

## What webmodel protects, and how

webmodel lets AI agents operate real web applications, so the things that matter are: where a browser session can
connect, what an agent may do without a person, and what leaves the system. The design and its settings are described
in [docs/operations.md](docs/operations.md) (section 3, 安全模型); the measures and the tests that cover them are
listed in [docs/production-checklist.md](docs/production-checklist.md). In short:

- every call is authenticated with an API key that maps to a user, a role and a tenant;
- browser sessions can only reach allowed sites; internal addresses are refused unless listed; this is enforced for
  every request and again at connection level by an egress proxy;
- risky actions wait for approval by a person other than the requester, bound to the form contents that were shown;
- secrets are stored encrypted, typed into pages by reference, and redacted from results, logs and history;
- everything is written to an audit log.

## Deploying it safely

Put the service behind TLS, restrict allowed sites on any server that touches internal data, keep `WM_SECRET_KEY`
outside the data directory and its backups, and give agents operator keys only. See
[docs/install-server.md](docs/install-server.md).
