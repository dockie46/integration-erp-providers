"""The ``odoo-jsonrpc`` protocol for inventory: search_count / search_read over odoo_read's client."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from odoo_read import OdooClient, OdooCredentials


class OdooJsonRpc:
    def __init__(self, client: OdooClient) -> None:
        self._client = client

    @classmethod
    def from_secret(cls, secret: Mapping[str, Any]) -> OdooJsonRpc:
        return cls(OdooClient.from_credentials(OdooCredentials.from_secret(secret)))

    def search_count(self, model: str, domain: list) -> int:
        return int(self._client._call_kw(model, "search_count", [domain]) or 0)

    def search_read(
        self, model: str, domain: list, fields: list[str], *, offset: int = 0, limit: int | None = None
    ) -> list[dict]:
        kwargs: dict[str, Any] = {"fields": fields, "order": "id", "offset": offset}
        if limit:
            kwargs["limit"] = limit
        return list(self._client._call_kw(model, "search_read", [domain], kwargs) or [])
