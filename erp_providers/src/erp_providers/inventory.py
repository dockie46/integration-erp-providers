"""An ERP's stock in one shape, read by a mapping (datasets products, locations, stocks, minimums).

The mapping comes from the caller (the platform's provider manifest plus a connection's override): for each dataset the
model, domain and fields to read and one template per output key. This module knows no business and no ERP; the
protocol (e.g. ``odoo-jsonrpc``) talks to the ERP.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

from .mapping import MappingError, apply_map


class ErpProtocol(Protocol):
    def search_count(self, model: str, domain: list) -> int: ...

    def search_read(
        self, model: str, domain: list, fields: list[str], *, offset: int = 0, limit: int | None = None
    ) -> list[dict]: ...


# Output keys and their types per dataset: the shape every caller gets.
CANONICAL: dict[str, dict[str, Callable[[Any], Any]]] = {}


def _text(limit: int | None = None) -> Callable[[Any], str]:
    def convert(value: Any) -> str:
        text = "" if value is None or value is False else str(value)
        return text[:limit] if limit else text

    return convert


def _number(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


CANONICAL.update(
    products={"externalId": _text(), "code": _text(64), "name": _text(256), "uomCode": _text(32),
              "uomName": _text(128), "active": bool},
    locations={"externalId": _text(), "key": _text(64), "name": _text(256)},
    stocks={"productId": _text(), "locationId": _text(), "quantity": _number},
    minimums={"productId": _text(), "minQty": _number},
)

DATASETS = ("products", "locations", "stocks", "minimums")
_PARALLEL_PAGES = 4


def _protocol(secret: Mapping[str, Any], protocol: str) -> ErpProtocol:
    if protocol == "odoo-jsonrpc":
        from .odoo_protocol import OdooJsonRpc

        return OdooJsonRpc.from_secret(secret)
    raise MappingError(f"Unsupported ERP protocol: {protocol}")


def _read(client: ErpProtocol, spec: Mapping[str, Any], domain: list) -> list[dict]:
    model, fields = spec["model"], list(spec.get("fields") or [])
    page = spec.get("page")
    if not page:
        return client.search_read(model, domain, fields)
    total = client.search_count(model, domain)
    offsets = list(range(0, max(total, 1), page)) if total else [0]
    with ThreadPoolExecutor(max_workers=min(_PARALLEL_PAGES, len(offsets))) as pool:
        pages = pool.map(lambda off: client.search_read(model, domain, fields, offset=off, limit=page), offsets)
        return [row for rows in pages for row in rows]


def _load(client: ErpProtocol, spec: Mapping[str, Any], locations: list[dict]) -> list[dict] | None:
    """The dataset's rows; None when an optional dataset failed."""
    domain = [list(term) for term in spec.get("domain") or []]
    if spec.get("only_locations"):
        ids = [int(loc["externalId"]) for loc in locations if str(loc["externalId"]).isdigit()]
        domain.append(["location_id", "in", ids or [0]])
    try:
        return _read(client, spec, domain)
    except Exception:
        if spec.get("optional"):
            return None
        raise


def _shape(dataset: str, items: list[dict]) -> list[dict]:
    schema = CANONICAL[dataset]
    missing = set(schema) - (set(items[0]) if items else set(schema))
    if missing:
        raise MappingError(f"{dataset}: the mapping lacks {sorted(missing)}")
    return [{key: convert(item.get(key)) for key, convert in schema.items()} for item in items]


def _sum(items: list[dict], by: tuple[str, ...], value: str) -> list[dict]:
    totals: dict[tuple, dict] = {}
    for item in items:
        if any(item[k] in ("", None) for k in by):
            continue
        key = tuple(item[k] for k in by)
        if key in totals:
            totals[key][value] += item[value]
        else:
            totals[key] = dict(item)
    return list(totals.values())


def import_inventory(
    secret: Mapping[str, Any], protocol: str, mapping: Mapping[str, Any], *, client: ErpProtocol | None = None
) -> dict[str, Any]:
    """The whole catalog with stock, in the canonical shape. Raises MappingError on a bad mapping."""
    erp = client or _protocol(secret, protocol)
    specs = {dataset: mapping.get(dataset) for dataset in DATASETS}
    # Datasets that need no other are read at the same time (products, locations, minimums); stock read only in the
    # read locations comes after them.
    first = [d for d in DATASETS if specs[d] and not specs[d].get("only_locations")]
    rows: dict[str, list[dict] | None] = {}
    with ThreadPoolExecutor(max_workers=max(len(first), 1)) as pool:
        reads = {d: pool.submit(_load, erp, specs[d], []) for d in first}
        rows = {d: read.result() for d, read in reads.items()}
    out: dict[str, list[dict]] = {d: _shape(d, apply_map(rows[d], specs[d]["map"])) for d in first if rows[d] is not None}
    for dataset in DATASETS:
        spec = specs[dataset]
        if dataset in rows:
            out.setdefault(dataset, [])
            continue
        if not spec:
            out[dataset] = []
            continue
        read = _load(erp, spec, out.get("locations", []))
        rows[dataset] = read
        out[dataset] = [] if read is None else _shape(dataset, apply_map(read, spec["map"]))
    raw_stock_rows = len(rows.get("stocks") or [])

    out["stocks"] = _sum(out["stocks"], ("productId", "locationId"), "quantity")
    out["minimums"] = sorted(_sum(out["minimums"], ("productId",), "minQty"), key=lambda m: m["productId"])
    return {
        "ok": True,
        "provider": str(secret.get("provider") or protocol),
        **out,
        "materialsCount": len(out["products"]),
        "locationsCount": len(out["locations"]),
        "stockQuantsCount": raw_stock_rows,
    }


def verify_inventory(
    secret: Mapping[str, Any], protocol: str, mapping: Mapping[str, Any], *, client: ErpProtocol | None = None
) -> dict[str, Any]:
    """Counts only: proves the login and the models work without reading everything."""
    erp = client or _protocol(secret, protocol)

    def count(dataset: str) -> int:
        spec = mapping.get(dataset) or {}
        return erp.search_count(spec["model"], [list(t) for t in spec.get("domain") or []]) if spec else 0

    return {
        "ok": True,
        "provider": str(secret.get("provider") or protocol),
        "materialsCount": count("products"),
        "locationsCount": count("locations"),
        "stockQuantsCount": count("stocks"),
    }
