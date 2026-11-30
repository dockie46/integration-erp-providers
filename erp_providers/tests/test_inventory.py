"""import_inventory over a fake Odoo: the default Odoo mapping gives today's lambda output."""

from __future__ import annotations

import threading

from erp_providers.inventory import import_inventory

# The default Odoo mapping, as in the platform's odoo.yaml.
ODOO = {
    "products": {
        "model": "product.product",
        "domain": [["active", "=", True]],
        "fields": ["id", "default_code", "name", "uom_id", "active"],
        "map": {
            "externalId": "{{ id }}",
            "code": "{{ default_code | trim | default('odoo-' ~ id) | truncate(64) }}",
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

# A connection override: the product's own code, else an article number at the start of its name, else odoo-{id}.
ARTICLE_NUMBER_CODE = (
    r"{{ (default_code | trim | truncate(64)) or (name | trim | regex('^(\\d{4,})\\b')) or 'odoo-' ~ id }}"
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


def test_default_code_is_trimmed_and_a_blank_one_falls_back() -> None:
    rows = [
        {"id": 1, "default_code": " X-100 ", "name": "Kabel", "uom_id": False, "active": True},
        {"id": 2, "default_code": "   ", "name": "Relé", "uom_id": False, "active": True},
    ]
    result = run(tables={**TABLES, "product.product": rows})
    assert [p["code"] for p in result["products"]] == ["X-100", "odoo-2"]


def test_an_override_can_take_the_article_number_from_the_name() -> None:
    mapping = {**ODOO, "products": {**ODOO["products"], "map": {**ODOO["products"]["map"], "code": ARTICLE_NUMBER_CODE}}}
    cases = [
        (" X-100 ", "1234 Kabel", "X-100"),
        (False, " 1234 Kabel", "1234"),
        ("", "Kabel", "odoo-3"),
        (False, "12 Relé", "odoo-4"),
    ]
    rows = [
        {"id": i, "default_code": code, "name": name, "uom_id": False, "active": True}
        for i, (code, name, _) in enumerate(cases, start=1)
    ]
    result = run(mapping, {**TABLES, "product.product": rows})
    assert [p["code"] for p in result["products"]] == [expected for *_, expected in cases]


def test_products_and_locations_are_read_at_the_same_time() -> None:
    both = threading.Barrier(2, timeout=2)

    class Together(FakeOdoo):
        def search_read(self, model, domain, fields, *, offset=0, limit=None):
            if model in ("product.product", "stock.location"):
                both.wait()  # read one after the other, the first would wait alone and break the barrier
            return super().search_read(model, domain, fields, offset=offset, limit=limit)

    result = import_inventory({"provider": "odoo"}, "odoo-jsonrpc", ODOO, client=Together(TABLES))
    assert (len(result["products"]), len(result["locations"]), len(result["stocks"])) == (2, 2, 2)
