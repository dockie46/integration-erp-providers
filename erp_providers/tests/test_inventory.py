"""import_inventory over a fake Odoo: the default Odoo mapping gives today's lambda output."""

from __future__ import annotations

import re

from erp_providers.inventory import import_inventory

# The default Odoo mapping, as in the platform's odoo.yaml.
ODOO = {
    "products": {
        "model": "product.product",
        "domain": [["active", "=", True]],
        "fields": ["id", "default_code", "name", "uom_id", "active"],
        "map": {
            "externalId": "{{ id }}",
            "code": "{{ default_code | default('odoo-' ~ id) | truncate(64) }}",
            "name": "{{ name | default('Product ' ~ id) | truncate(256) }}",
            "uomCode": "{{ uom_id | rel_name | default('PCS') | truncate(32) }}",
            "uomName": "{{ uom_id | rel_name | default('PCS') | truncate(128) }}",
            "active": "{{ active }}",
        },
    },
    "locations": {
        "model": "stock.location",
        "domain": [["usage", "=", "internal"]],
        "fields": ["id", "complete_name", "name"],
        "map": {
            "externalId": "{{ id }}",
            "key": "{{ 'odoo-' ~ id }}",
            "name": "{{ complete_name | odoo_location_label(name, id) }}",
        },
    },
    "stocks": {
        "model": "stock.quant",
        "fields": ["product_id", "location_id", "quantity", "qty"],
        "page": 2,
        "only_locations": True,
        "map": {
            "productId": "{{ product_id | rel_id }}",
            "locationId": "{{ location_id | rel_id }}",
            "quantity": "{{ quantity | default(qty) | default(0) }}",
        },
    },
    "minimums": {
        "model": "stock.warehouse.orderpoint",
        "domain": [["active", "=", True]],
        "fields": ["product_id", "product_min_qty", "active"],
        "optional": True,
        "map": {"productId": "{{ product_id | rel_id }}", "minQty": "{{ product_min_qty | default(0) }}"},
    },
}

LOXONE_CODE = (
    r"{{ (name | regex('^(\\d{4,})\\b')) "
    r"if (name | regex('^(\\d{4,})\\b')) and ((default_code | default('') | lower) in ['', 'loxone', 'false'] "
    r"or (default_code | default('') | length) < 3) "
    r"else ((default_code | default('') | truncate(64)) or (name | regex('^(\\d{4,})\\b')) or 'odoo-' ~ id) }}"
)


class FakeOdoo:
    def __init__(self, tables: dict[str, list[dict]], failing: set[str] | None = None) -> None:
        self.tables = tables
        self.failing = failing or set()
        self.calls: list[tuple] = []

    def search_count(self, model: str, domain: list) -> int:
        return len(self._rows(model, domain))

    def search_read(self, model: str, domain: list, fields: list[str], *, offset: int = 0, limit: int | None = None) -> list[dict]:
        self.calls.append((model, domain, offset, limit))
        if model in self.failing:
            raise RuntimeError("no access")
        rows = self._rows(model, domain)
        return rows[offset: offset + limit] if limit else rows[offset:]

    def _rows(self, model: str, domain: list) -> list[dict]:
        rows = self.tables.get(model, [])
        for field, op, value in domain:
            if op == "in":
                rows = [r for r in rows if (r[field][0] if isinstance(r[field], list) else r[field]) in value]
        return rows


TABLES = {
    "product.product": [
        {"id": 7, "default_code": "A1", "name": "Kabel", "uom_id": [1, "Units"], "active": True},
        {"id": 8, "default_code": False, "name": "Relé", "uom_id": False, "active": True},
    ],
    "stock.location": [
        {"id": 3, "complete_name": "Physical Locations/WH/Stock", "name": "Stock"},
        {"id": 4, "complete_name": "WH/Shelf A", "name": "Shelf A"},
    ],
    "stock.quant": [
        {"product_id": [7, "Kabel"], "location_id": [3, "Stock"], "quantity": 2, "qty": False},
        {"product_id": [7, "Kabel"], "location_id": [3, "Stock"], "quantity": 1.5, "qty": False},
        {"product_id": [8, "Relé"], "location_id": [4, "Shelf A"], "quantity": False, "qty": 4},
        {"product_id": [8, "Relé"], "location_id": [99, "Vendors"], "quantity": 9, "qty": False},
    ],
    "stock.warehouse.orderpoint": [
        {"product_id": [7, "Kabel"], "product_min_qty": 2, "active": True},
        {"product_id": [7, "Kabel"], "product_min_qty": 3, "active": True},
    ],
}


def run(mapping=ODOO, tables=TABLES, failing=None) -> dict:
    return import_inventory({"provider": "odoo"}, "odoo-jsonrpc", mapping, client=FakeOdoo(tables, failing))


def test_import_matches_todays_lambda_output() -> None:
    result = run()

    assert result["ok"] is True
    assert result["products"] == [
        {"externalId": "7", "code": "A1", "name": "Kabel", "uomCode": "Units", "uomName": "Units", "active": True},
        {"externalId": "8", "code": "odoo-8", "name": "Relé", "uomCode": "PCS", "uomName": "PCS", "active": True},
    ]
    assert result["locations"] == [
        {"externalId": "3", "key": "odoo-3", "name": "WH/Stock"},
        {"externalId": "4", "key": "odoo-4", "name": "WH/Shelf A"},
    ]
    # Only internal locations; repeated pairs summed.
    assert sorted(result["stocks"], key=lambda s: s["productId"]) == [
        {"productId": "7", "locationId": "3", "quantity": 3.5},
        {"productId": "8", "locationId": "4", "quantity": 4.0},
    ]
    assert (result["materialsCount"], result["locationsCount"], result["stockQuantsCount"]) == (2, 2, 3)


def test_minimums_summed_per_product() -> None:
    assert run()["minimums"] == [{"productId": "7", "minQty": 5.0}]


def test_an_optional_dataset_that_fails_is_empty() -> None:
    assert run(failing={"stock.warehouse.orderpoint"})["minimums"] == []


def _old_product_code(row: dict) -> str:
    """Today's handler._product_code, the reference the override must reproduce."""
    code = str(row.get("default_code") or "").strip()
    name = str(row.get("name") or "").strip()
    m = re.match(r"^(\d{4,})\b", name)
    if m and (not code or code.lower() in {"loxone", "false"} or len(code) < 3):
        return m.group(1)[:64]
    if code:
        return code[:64]
    if m:
        return m.group(1)[:64]
    return f"odoo-{int(row['id'])}"


def test_loxone_override_reproduces_old_product_code() -> None:
    mapping = {**ODOO, "products": {**ODOO["products"], "map": {**ODOO["products"]["map"], "code": LOXONE_CODE}}}
    rows = [
        {"id": i, "default_code": code, "name": name, "uom_id": False, "active": True}
        for i, (code, name) in enumerate(
            [(c, n) for c in ["", False, "Loxone", "ab", "X-100"] for n in ["1234 Kabel", "Kabel", "12 Relé"]], start=1)
    ]
    result = run(mapping, {**TABLES, "product.product": rows})
    assert [p["code"] for p in result["products"]] == [_old_product_code(r) for r in rows]
