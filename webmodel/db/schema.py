"""Table definitions and the roles a user can have."""
from __future__ import annotations

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, tenant TEXT NOT NULL, role TEXT NOT NULL,
  key_hash TEXT UNIQUE NOT NULL, created REAL, disabled INTEGER DEFAULT 0, owner TEXT);
CREATE TABLE IF NOT EXISTS pages (
  tenant TEXT, page_id TEXT, version INTEGER, data TEXT, updated REAL, PRIMARY KEY (tenant, page_id));
CREATE TABLE IF NOT EXISTS page_versions (
  tenant TEXT, page_id TEXT, version INTEGER, data TEXT, reason TEXT, created REAL,
  PRIMARY KEY (tenant, page_id, version));
CREATE TABLE IF NOT EXISTS workflows (
  tenant TEXT, name TEXT, version INTEGER, status TEXT, data TEXT, created_by TEXT, updated REAL,
  PRIMARY KEY (tenant, name));
CREATE TABLE IF NOT EXISTS workflow_versions (
  tenant TEXT, name TEXT, version INTEGER, status TEXT, data TEXT, created_by TEXT, created REAL,
  PRIMARY KEY (tenant, name, version));
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, tenant TEXT, user TEXT, kind TEXT, ref TEXT, status TEXT, params TEXT,
  result TEXT, error TEXT, trace TEXT, created REAL, started REAL, finished REAL);
CREATE INDEX IF NOT EXISTS runs_t ON runs(tenant, created);
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY, tenant TEXT, user TEXT, session_id TEXT, run_id TEXT, page_id TEXT, url TEXT,
  step TEXT, element TEXT, reason TEXT, shot TEXT, status TEXT, decided_by TEXT, decided REAL,
  note TEXT, created REAL, owner TEXT);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, tenant TEXT, user TEXT, session_id TEXT, run_id TEXT,
  event TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS audit_t ON audit(tenant, ts);
CREATE TABLE IF NOT EXISTS schedules (
  id TEXT PRIMARY KEY, tenant TEXT, name TEXT, kind TEXT, target TEXT, params TEXT, cron TEXT,
  enabled INTEGER, last_run REAL, next_run REAL, last_status TEXT, created_by TEXT, created REAL);
CREATE TABLE IF NOT EXISTS secrets (
  tenant TEXT, name TEXT, value BLOB, created_by TEXT, created REAL, PRIMARY KEY (tenant, name));
CREATE TABLE IF NOT EXISTS changes (
  id TEXT PRIMARY KEY, tenant TEXT, page_id TEXT, detected REAL, summary TEXT);
CREATE TABLE IF NOT EXISTS page_visits (
  tenant TEXT, page_id TEXT, user TEXT, last REAL, PRIMARY KEY (tenant, page_id, user));
CREATE TABLE IF NOT EXISTS sites (
  tenant TEXT, host TEXT, config TEXT, PRIMARY KEY (tenant, host));
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY, value TEXT NOT NULL, updated REAL, updated_by TEXT);
"""


ROLES = ("admin", "operator", "viewer")
