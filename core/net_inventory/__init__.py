"""Network inventory / Netz-Lagebild (PRIO 63, owner DEV-UserDB). Tk-free core package.

planung/NETZ_LAGEBILD/SKIZZE.md; data model DEV-UserDB/berichte/DATENMODELL_NETZINVENTAR.md.

The package loads nothing at import (R60 KOORDINATION>USERDB-79): a pure submodule such as catalog_const
stays pure. NetInventory and register_netrom come from .inventory at their first use (PEP 562).
"""

_LAZY = ('NetInventory', 'register_netrom')


def __getattr__(name: str):
    if name in _LAZY:
        from core.net_inventory import inventory
        return getattr(inventory, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
