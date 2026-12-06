"""Odoo connection credentials (file or environment)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


class OdooAuthError(RuntimeError):
    """Raised when Odoo authentication fails."""


@dataclass(frozen=True, slots=True)
class OdooCredentials:
    url: str
    db: str
    login: str
    password: str
    http_user: str = ""
    http_password: str = ""

    @classmethod
    def from_secret(cls, secret: dict) -> OdooCredentials:
        """From a connection secret (Secrets Manager); older secrets used baseUrl, database and username."""

        def pick(*keys: str) -> str:
            lower = {str(k).lower(): v for k, v in secret.items()}
            for key in keys:
                value = lower.get(key.lower())
                if value is not None and str(value).strip():
                    return str(value).strip()
            return ""

        credentials = cls(
            url=pick("url", "baseUrl"),
            db=pick("db", "database"),
            login=pick("login", "username"),
            password=pick("password"),
            http_user=pick("http_user", "httpUser"),
            http_password=pick("http_password", "httpPassword"),
        )
        if not (credentials.url and credentials.db and credentials.login and credentials.password):
            raise OdooAuthError("The secret needs url, db, login and password (save the connection again).")
        return credentials


def load_credentials(path: Path | None = None) -> OdooCredentials:
    """Load from credentials/odoo.json or ODOO_* environment variables."""
    if path is not None and path.exists():
        data = json.loads(path.read_text())
        return OdooCredentials(
            url=(data.get("url") or "").strip(),
            db=(data.get("db") or "").strip(),
            login=(data.get("login") or "").strip(),
            password=(data.get("password") or "").strip(),
            http_user=(data.get("http_user") or "").strip(),
            http_password=(data.get("http_password") or "").strip(),
        )

    creds = OdooCredentials(
        url=(os.environ.get("ODOO_URL") or "").strip(),
        db=(os.environ.get("ODOO_DB") or "").strip(),
        login=(os.environ.get("ODOO_LOGIN") or "").strip(),
        password=(os.environ.get("ODOO_PASSWORD") or "").strip(),
        http_user=(os.environ.get("ODOO_HTTP_USER") or "").strip(),
        http_password=(os.environ.get("ODOO_HTTP_PASSWORD") or "").strip(),
    )
    if not (creds.url and creds.db and creds.login and creds.password):
        raise OdooAuthError(
            "Odoo credentials missing.\n"
            "Set credentials/odoo.json or env ODOO_URL, ODOO_DB, ODOO_LOGIN, ODOO_PASSWORD."
        )
    return creds
