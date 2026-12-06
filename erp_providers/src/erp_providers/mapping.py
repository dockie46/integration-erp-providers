"""Mapping templates: one sandboxed Jinja2 expression per output key, evaluated over one ERP row.

Only expressions: ``{{ ... }}`` with the row's fields, conditions, comparisons, ``and``/``or``/``not``, ``in`` and the
filters below. No statements, no method calls, no private attributes. A template that breaks raises MappingError
naming the key.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from jinja2 import TemplateError, TemplateSyntaxError, Undefined, nodes
from jinja2.exceptions import SecurityError, UndefinedError
from jinja2.sandbox import ImmutableSandboxedEnvironment


class MappingError(ValueError):
    """A mapping template is not allowed or failed on a row."""


def _missing(value: Any) -> bool:
    return value is None or value is False or value == "" or isinstance(value, Undefined)


def _default(value: Any, fallback: Any = "") -> Any:
    # Odoo answers False for an empty field, so False counts as missing too.
    return fallback if _missing(value) else value


def _truncate(value: Any, length: int) -> str:
    return "" if _missing(value) else str(value)[:length]


def _regex(value: Any, pattern: str) -> str:
    match = re.search(pattern, "" if _missing(value) else str(value))
    if not match:
        return ""
    return match.group(1) if match.groups() else match.group(0)


def _rel_id(value: Any) -> int | None:
    if isinstance(value, (list, tuple)) and value:
        try:
            return int(value[0])
        except (TypeError, ValueError):
            return None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _rel_name(value: Any) -> str:
    if isinstance(value, (list, tuple)) and len(value) > 1 and value[1]:
        return str(value[1]).strip()
    return ""


_GENERIC_LOCATION_NAMES = {"stock", "sklad", "storage", "wh", "warehouse"}


def _odoo_location_label(complete_name: Any, name: Any = "", record_id: Any = None) -> str:
    """Odoo's location path without the root ("Physical Locations/…") and with the leaf's own name."""
    complete = "" if _missing(complete_name) else str(complete_name).strip()
    leaf = "" if _missing(name) else str(name).strip()
    for prefix in ("Physical Locations/", "Virtual Locations/", "Partner Locations/"):
        if complete.startswith(prefix):
            complete = complete[len(prefix):]
            break
    if complete and leaf and leaf.casefold() not in _GENERIC_LOCATION_NAMES:
        parts = complete.split("/")
        if parts and parts[-1] != leaf:
            parts[-1] = leaf
            complete = "/".join(parts)
    return (complete or leaf or f"Location {record_id}")[:256]


_FILTERS = {
    "default": _default,
    "trim": lambda v: "" if _missing(v) else str(v).strip(),
    "lower": lambda v: "" if _missing(v) else str(v).lower(),
    "upper": lambda v: "" if _missing(v) else str(v).upper(),
    "length": lambda v: 0 if _missing(v) else len(v),
    "truncate": _truncate,
    "regex": _regex,
    "rel_id": _rel_id,
    "rel_name": _rel_name,
    "odoo_location_label": _odoo_location_label,
}

_env = ImmutableSandboxedEnvironment()
_env.filters = dict(_FILTERS)
_env.tests = {}
_env.globals = {}

_EXPRESSION = re.compile(r"^\s*\{\{(.*)\}\}\s*$", re.S)
_compiled: dict[str, Any] = {}


def _compile(template: str) -> Any:
    found = _compiled.get(template)
    if found is not None:
        return found
    match = _EXPRESSION.match(template)
    if not match or "{{" in match.group(1) or "{%" in template or "{#" in template:
        raise MappingError(f"Only one expression {{{{ … }}}} is allowed: {template!r}")
    expression = match.group(1)
    try:
        tree = _env.parse("{{ " + expression + " }}")
    except TemplateSyntaxError as exc:
        raise MappingError(f"Template does not parse: {exc}") from exc
    for node in tree.find_all((nodes.Call, nodes.Getattr, nodes.Getitem)):
        if isinstance(node, nodes.Call):
            raise MappingError(f"Calls are not allowed in templates: {template!r}")
        attr = node.attr if isinstance(node, nodes.Getattr) else None
        if attr is not None and attr.startswith("_"):
            raise MappingError(f"Private attributes are not allowed: {template!r}")
    for node in tree.find_all(nodes.Filter):
        if node.name not in _FILTERS:
            raise MappingError(f"Unknown filter '{node.name}' in {template!r}")
    try:
        compiled = _env.compile_expression(expression, undefined_to_none=False)
    except TemplateError as exc:  # e.g. text after the expression, an unknown test (`is string`)
        raise MappingError(f"Template does not compile: {exc}") from exc
    _compiled[template] = compiled
    return compiled


def render(template: str, row: Mapping[str, Any]) -> Any:
    """The template's value for one row, as a native value (str, number, bool, None)."""
    try:
        value = _compile(template)(**row)
    except MappingError:
        raise
    except (SecurityError, UndefinedError, TypeError, ValueError, AttributeError) as exc:
        raise MappingError(f"Template {template!r} failed: {exc}") from exc
    return None if isinstance(value, Undefined) else value


def apply_map(rows: list[Mapping[str, Any]], mapping: Mapping[str, str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        item: dict[str, Any] = {}
        for key, template in mapping.items():
            try:
                item[key] = render(template, row)
            except MappingError as exc:
                raise MappingError(f"{key}: {exc}") from exc
        out.append(item)
    return out
