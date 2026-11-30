"""ERP provider factory (Odoo, …)."""

from .models import (
    LocationItem,
    MaterialItem,
    PartnerItem,
    ProjectItem,
    StockQuantItem,
    UserItem,
)
from .inventory import import_inventory, verify_inventory
from .mapping import MappingError
from .registry import ErpProviders

__all__ = [
    "ErpProviders",
    "MappingError",
    "import_inventory",
    "verify_inventory",
    "LocationItem",
    "MaterialItem",
    "PartnerItem",
    "ProjectItem",
    "StockQuantItem",
    "UserItem",
]

__version__ = "0.1.0"
