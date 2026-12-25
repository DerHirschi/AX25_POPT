"""Network inventory (PRIO 63, owner DEV-UserDB): value catalogues and ranks.

Source of truth: DEV-UserDB/berichte/DATENMODELL_NETZINVENTAR.md section 3 (planung/NETZ_LAGEBILD/SKIZZE.md).
Core constants, Tk-free. The values live in core.net_inventory.catalog_const (R60, pure, no imports); this
module keeps every old name - the same objects.
"""
from core.net_inventory.catalog_const import (TYP, HOW, SRC, KIND, REAL_KINDS, LINK_DAY_KINDS, QUALITY_KINDS,
    TYP_RANK, POS_RANK, NEVER_EXPIRES, EVENT_KINDS, SIGHT_KEYS, LINK_KEYS, AIS_DAY_MAX, AIS_FILTER_MAX_KM,
    AIS_TICK_MAX, NO_PORT, WINDOW_S, ALIAS_MAX, SOFTWARE_MAX, CALL_MAX, DEFAULTS, SRC_SWITCH)  # noqa: F401

