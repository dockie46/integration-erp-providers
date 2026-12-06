"""The odoo-jsonrpc protocol speaks Odoo's external API (/jsonrpc), so API keys and 2FA users log in as they did."""

from __future__ import annotations

import pytest
from odoo_read import OdooAuthError

from erp_providers.odoo_protocol import OdooJsonRpc

SECRET = {"url": "https://erp.example.com/", "db": "prod", "login": "sync@example.com", "password": "api-key-1"}


class _Response:
    def __init__(self, body: dict) -> None:
        self._body = body

    def raise_for_status(self) -> None:
        pass

    def json(self) -> dict:
        return self._body


class _Session:
    """Answers authenticate with the uid and execute_kw with the queued results; keeps every post."""

    def __init__(self, uid=7, results=None, error=None) -> None:
        self.uid, self.results, self.error = uid, list(results or []), error
        self.posts: list[dict] = []

    def post(self, url, json, auth=None, timeout=None):
        self.posts.append({"url": url, "params": json["params"], "auth": auth, "timeout": timeout})
        if json["params"]["method"] == "authenticate":
            return _Response({"jsonrpc": "2.0", "id": 1, "result": self.uid})
        if self.error:
            return _Response({"jsonrpc": "2.0", "id": 1, "error": {"message": self.error}})
        return _Response({"jsonrpc": "2.0", "id": 1, "result": self.results.pop(0)})


def test_logs_in_and_reads_through_the_external_api():
    session = _Session(results=[[{"id": 1, "name": "Kabel"}], 42])
    erp = OdooJsonRpc.from_secret(SECRET, session=session)

    rows = erp.search_read("product.product", [["active", "=", True]], ["id", "name"], offset=200, limit=100)
    count = erp.search_count("stock.quant", [])

    assert rows == [{"id": 1, "name": "Kabel"}]
    assert count == 42
    assert [p["url"] for p in session.posts] == ["https://erp.example.com/jsonrpc"] * 3
    login, read, counted = (p["params"] for p in session.posts)
    assert login == {"service": "common", "method": "authenticate", "args": ["prod", "sync@example.com", "api-key-1", {}]}
    assert read == {
        "service": "object",
        "method": "execute_kw",
        "args": ["prod", 7, "api-key-1", "product.product", "search_read", [[["active", "=", True]]],
                 {"fields": ["id", "name"], "order": "id", "offset": 200, "limit": 100}],
    }
    assert counted["args"][3:6] == ["stock.quant", "search_count", [[]]]
    assert all(p["timeout"] == 120 for p in session.posts)


def test_basic_auth_only_when_both_the_http_user_and_password_are_set():
    only_user = _Session(results=[0])
    OdooJsonRpc.from_secret({**SECRET, "http_user": "proxy"}, session=only_user).search_count("res.users", [])
    both = _Session(results=[0])
    OdooJsonRpc.from_secret({**SECRET, "http_user": "proxy", "http_password": "pw"}, session=both).search_count("res.users", [])

    assert {p["auth"] for p in only_user.posts} == {None}
    assert {p["auth"] for p in both.posts} == {("proxy", "pw")}


def test_a_refused_login_says_so():
    with pytest.raises(OdooAuthError, match="sync@example.com"):
        OdooJsonRpc.from_secret(SECRET, session=_Session(uid=False)).search_count("res.users", [])


def test_an_rpc_error_names_the_model_and_method():
    erp = OdooJsonRpc.from_secret(SECRET, session=_Session(error="Invalid field 'qty'"))

    with pytest.raises(RuntimeError, match=r"stock\.quant\.search_read: Invalid field 'qty'"):
        erp.search_read("stock.quant", [], ["qty"])
