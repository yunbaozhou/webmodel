"""Security: who is calling, where a session may connect, what is secret, and how dangerous a step is.

  identity.py   principals, roles, API-key authentication
  network.py    allowed sites (changeable at runtime), block on internal addresses, request guard
  vault.py      encrypted secrets, {{secret:name}} references, redaction
  risk.py       risk class of a step, approvals needed, prompt-injection hints
  files.py      owner-only files, tenant-safe paths
  ratelimit.py  per-user rate limit

Callers use this package as one namespace (`from . import security as S`); the names below are its public surface.
State that changes while the service runs (the policy generation counter, the DNS cache) lives in `network`.
"""
from . import network
from .files import private_file, safe_upload_path, state_path
from .identity import LOCAL_ADMIN, ROLE_RANK, Principal, authenticate, current, reset_principal, set_principal
from .network import (
           Blocked,
           apply_network_policy,
           check_host,
           check_url,
           host_listed,
           install_guard,
           is_ip,
           normalize_hosts,
           policy_scope,
           resolve_async,
)
from .ratelimit import RateLimiter
from .risk import AFFIRMATIVE, RISKY, classify, injection_suspect, needs_approval, risky_regex
from .vault import PARAM_REF, SECRET_REF, Redactor, Vault, is_secret_field

__all__ = ["network", "private_file", "safe_upload_path", "state_path", "LOCAL_ADMIN", "ROLE_RANK", "Principal", "authenticate",
           "current", "reset_principal", "set_principal", "Blocked", "apply_network_policy", "policy_scope", "check_host", "check_url",
           "host_listed", "install_guard", "is_ip", "normalize_hosts", "resolve_async", "RateLimiter", "AFFIRMATIVE", "RISKY",
           "classify", "injection_suspect", "needs_approval", "risky_regex", "PARAM_REF", "SECRET_REF", "Redactor", "Vault",
           "is_secret_field"]
