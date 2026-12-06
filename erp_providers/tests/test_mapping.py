"""Mapping templates: sandboxed Jinja2 expressions over one ERP row."""

from __future__ import annotations

import pytest

from erp_providers.mapping import MappingError, apply_map, render


def test_render_returns_native_values() -> None:
    assert render("{{ id }}", {"id": 7}) == 7
    assert render("{{ active }}", {"active": False}) is False


def test_render_rejects_statements_and_method_calls() -> None:
    for template in ("{% if x %}a{% endif %}", "{{ name.upper() }}", "{{ name.__class__ }}", "{{ x | attr('y') }}"):
        with pytest.raises(MappingError):
            render(template, {"name": "a", "x": 1})


def test_default_treats_odoo_false_as_missing() -> None:
    assert render("{{ code | default('odoo-' ~ id) }}", {"code": False, "id": 3}) == "odoo-3"
    assert render("{{ code | default('x') }}", {"code": ""}) == "x"
    assert render("{{ missing | default('x') }}", {}) == "x"
    assert render("{{ code | default('x') }}", {"code": "A1"}) == "A1"


def test_regex_returns_first_group_or_empty() -> None:
    assert render(r"{{ name | regex('^(\\d{4,})\\b') }}", {"name": "1234 Kabel"}) == "1234"
    assert render(r"{{ name | regex('^(\\d{4,})\\b') }}", {"name": "Kabel"}) == ""


def test_relations_and_truncate() -> None:
    row = {"uom_id": [1, "Units"], "name": "abcdef"}
    assert render("{{ uom_id | rel_id }}", row) == 1
    assert render("{{ uom_id | rel_name }}", row) == "Units"
    assert render("{{ name | truncate(3) }}", row) == "abc"


def test_odoo_location_label() -> None:
    row = {"complete_name": "Physical Locations/WH/Stock", "name": "Stock", "id": 4}
    assert render("{{ complete_name | odoo_location_label(name, id) }}", row) == "WH/Stock"


def test_bad_template_raises_mapping_error() -> None:
    with pytest.raises(MappingError) as error:
        apply_map([{"id": 1}], {"code": "{{ id | nonsense }}"})
    assert "code" in str(error.value)


def test_a_template_jinja_cannot_compile_is_a_mapping_error() -> None:
    for template in ("{{ a }} }}", "{{ x is string }}"):
        with pytest.raises(MappingError):
            render(template, {"a": 1, "x": "y"})
