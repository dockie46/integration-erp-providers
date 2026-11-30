# integration-erp-providers

Public ERP integration library — **Odoo** first, more providers later.

Same pattern as [integration-tools](https://github.com/dockie46/integration-tools) (communication),
but for ERP master data.

```sh
make init
uv run python main.py
make test
```

```
integration-erp-providers/
  odoo/              # JSON-RPC client (odoo-read)
  erp_providers/     # ErpProviders factory
  credentials/       # secrets — never commit
  main.py
```

## API

```python
from erp_providers import ErpProviders

p = ErpProviders.discover()
materials = p.read_materials("odoo", limit=50)
materials = p.search_materials("cement", "odoo", limit=20)
locations = p.read_locations(limit=20)
stock = p.read_stock_quants(location_id="15", limit=50)
users = p.read_users(limit=20)
projects = p.read_projects(limit=20)
partners = p.read_partners(limit=20)
```

## Credentials

`credentials/odoo.json` (gitignored):

```json
{
  "url": "https://odoo.example.com",
  "db": "mydb",
  "login": "api@example.com",
  "password": "…",
  "http_user": "",
  "http_password": ""
}
```

Or env: `ODOO_URL`, `ODOO_DB`, `ODOO_LOGIN`, `ODOO_PASSWORD`
(+ optional `ODOO_HTTP_USER` / `ODOO_HTTP_PASSWORD`).

## Materials

Read from Odoo `product.product` (active variants): code, barcode, category, UoM.
Stock qty on the product is opt-in (slow); prefer `read_stock_quants` for location-aware qty.

## Locations & stock (e-ink ready)

- `read_locations` → Odoo `stock.location` (default `usage=internal`)
- `read_stock_quants` → Odoo `stock.quant` (product × location × quantity)

Based on the Odoo client used in Construction Diary Log, plus product/material and stock reads.



## Inventory import by a mapping

```python
from erp_providers import import_inventory

result = import_inventory(secret, "odoo-jsonrpc", mapping)
# {"ok": True, "products": [...], "locations": [...], "stocks": [...], "minimums": [...], counts}
```

`secret` is the connection's secret (`url`, `db`, `login`, `password`, optional `http_user`/`http_password`). The
`odoo-jsonrpc` protocol talks to Odoo's external API (`{url}/jsonrpc`: `common.authenticate`, `object.execute_kw`, 120 s
per call), so the password may be an Odoo API key; HTTP basic auth only when both `http_user` and `http_password` are set.
`mapping` names, per dataset (`products`, `locations`, `stocks`, `minimums`), the model, domain and fields to read and one
template per output key. Templates are single Jinja2 expressions in a sandbox (`{{ default_code | default('odoo-' ~ id) }}`):
conditions, comparisons and the filters `default` (Odoo's `False` counts as missing), `trim`, `lower`, `upper`, `length`,
`truncate`, `regex` (first group; write `\\d`, `\\b` inside the string), `rel_id`, `rel_name`, `odoo_location_label`. No
statements and no method calls. Options: `page` (read in pages), `only_locations` (stock only in the read locations),
`optional` (an error gives an empty dataset). Stocks are summed per (product, location), minimums per product.
