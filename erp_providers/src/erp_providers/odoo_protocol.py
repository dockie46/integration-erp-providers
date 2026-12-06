"""The ``odoo-jsonrpc`` protocol for inventory: search_count / search_read over Odoo's external API.

It logs in with ``common.authenticate`` and reads with ``object.execute_kw`` at ``{url}/jsonrpc``, not through the web
client's session (``/web/session/authenticate``): Odoo takes API keys and users with two-factor login only there, and
integrations are meant to use API keys.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import requests
from odoo_read import OdooAuthError, OdooCredentials

# A large catalog is read in pages; a slow Odoo (behind a proxy or VPN) gets this long per call.
TIMEOUT = 120


class OdooJsonRpc:
    def __init__(self, credentials: OdooCredentials, *, session: Any = None) -> None:
        self._credentials = credentials
        self._endpoint = credentials.url.rstrip("/") + "/jsonrpc"
        self._session = session or requests.Session()
        # Basic auth in front of Odoo (a proxy) only when both halves are there.
        self._auth = (
            (credentials.http_user, credentials.http_password)
            if credentials.http_user and credentials.http_password
            else None
        )
        self._uid: int | None = None

    @classmethod
    def from_secret(cls, secret: Mapping[str, Any], *, session: Any = None) -> OdooJsonRpc:
        return cls(OdooCredentials.from_secret(dict(secret)), session=session)

    def search_count(self, model: str, domain: list) -> int:
        return int(self._execute(model, "search_count", [domain]) or 0)

    def search_read(
        self, model: str, domain: list, fields: list[str], *, offset: int = 0, limit: int | None = None
    ) -> list[dict]:
        kwargs: dict[str, Any] = {"fields": fields, "order": "id", "offset": offset}
        if limit:
            kwargs["limit"] = limit
        return list(self._execute(model, "search_read", [domain], kwargs) or [])

    def _execute(self, model: str, method: str, args: list, kwargs: dict | None = None) -> Any:
        c = self._credentials
        uid = self._login()
        try:
            return self._call("object", "execute_kw", [c.db, uid, c.password, model, method, args, kwargs or {}])
        except _RpcError as error:
            raise RuntimeError(f"Odoo RPC error on {model}.{method}: {error}") from None

    def _login(self) -> int:
        if self._uid is None:
            c = self._credentials
            try:
                uid = self._call("common", "authenticate", [c.db, c.login, c.password, {}])
            except _RpcError as error:
                raise OdooAuthError(f"Odoo authentication failed for {c.login}: {error}") from None
            if not uid:
                raise OdooAuthError(f"Odoo authentication failed for {c.login}: wrong login, password or API key")
            self._uid = int(uid)
        return self._uid

    def _call(self, service: str, method: str, args: list) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {"service": service, "method": method, "args": args},
            "id": 1,
        }
        response = self._session.post(self._endpoint, json=payload, auth=self._auth, timeout=TIMEOUT)
        response.raise_for_status()
        body = response.json()
        if body.get("error"):
            error = body["error"]
            raise _RpcError((error.get("data") or {}).get("message") or error.get("message") or "unknown error")
        return body.get("result")


class _RpcError(Exception):
    """Odoo answered the call with an error."""
