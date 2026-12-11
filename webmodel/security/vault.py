"""Secrets: the encrypted vault, {{secret:name}} references, and redaction of secret values from anything that leaves."""
from __future__ import annotations

import re
from typing import Any

from ..config import settings
from .files import private_file


class Vault:
    """Secrets encrypted at rest (Fernet). Key: WM_SECRET_KEY or <data>/secret.key (created 0600)."""

    def __init__(self, db):
        from cryptography.fernet import Fernet
        s = settings()
        key = s.secret_key
        if not key:
            kp = s.data / "secret.key"
            if not kp.exists():
                kp.write_bytes(Fernet.generate_key())
                private_file(kp)
            key = kp.read_text(encoding="ascii").strip()
        self.f = Fernet(key.encode() if isinstance(key, str) else key)
        self.db = db

    def put(self, tenant: str, name: str, value: str, user: str):
        if not re.fullmatch(r"[\w.-]{1,64}", name):
            raise ValueError("secret name: letters, digits, _ . - (max 64)")
        self.db.put_secret(tenant, name, self.f.encrypt(value.encode()), user)

    def get(self, tenant: str, name: str) -> str:
        blob = self.db.get_secret(tenant, name)
        if blob is None:
            raise ValueError(f"no secret named {name!r}")
        return self.f.decrypt(blob).decode()


class Redactor:
    MASK = "******"

    def __init__(self):
        self.values: set[str] = set()

    def add(self, v: Any):
        if isinstance(v, str) and len(v) >= 1:
            self.values.add(v)

    def text(self, s: str) -> str:
        for v in sorted(self.values, key=len, reverse=True):
            if v and len(v) >= 2:
                s = s.replace(v, self.MASK)
            elif v and s == v:
                s = self.MASK
        return s

    def obj(self, o: Any) -> Any:
        if isinstance(o, str):
            return self.text(o)
        if isinstance(o, dict):
            return {k: self.obj(v) for k, v in o.items()}
        if isinstance(o, list):
            return [self.obj(x) for x in o]
        return o

SECRET_REF = re.compile(r"\{\{secret:([\w.-]+)\}\}")

PARAM_REF = re.compile(r"\{\{(\w+)\}\}")


def is_secret_field(el: dict | None) -> bool:
    if not el:
        return False
    if el.get("type") == "password":
        return True
    label = " ".join(str(el.get(k) or "") for k in ("name", "label", "placeholder", "html_name", "html_id")).lower()
    return bool(re.search(r"password|passwd|pwd|密码|密碼|口令|otp|验证码|驗證碼|cvv|cvc|pin\b|token|secret|api.?key", label))
