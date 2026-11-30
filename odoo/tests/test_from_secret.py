"""OdooCredentials.from_secret: today's keys and the ones older connections were saved with."""

from __future__ import annotations

import pytest

from odoo_read import OdooCredentials
from odoo_read.auth import OdooAuthError


def test_reads_the_manifest_keys() -> None:
    c = OdooCredentials.from_secret({"url": "https://erp", "db": "main", "login": "a", "password": "p", "http_user": "u", "http_password": "h"})
    assert (c.url, c.db, c.login, c.password, c.http_user, c.http_password) == ("https://erp", "main", "a", "p", "u", "h")


def test_reads_the_keys_older_connections_have() -> None:
    c = OdooCredentials.from_secret({"baseUrl": "https://erp", "database": "main", "username": "a", "Password": "p", "httpUser": "u"})
    assert (c.url, c.db, c.login, c.password, c.http_user) == ("https://erp", "main", "a", "p", "u")


def test_says_what_is_missing() -> None:
    with pytest.raises(OdooAuthError):
        OdooCredentials.from_secret({"url": "https://erp"})
