"""Moved to core/map/tile_disk_cache.py (PRIO 66: the web map uses the tile cache too, agreed with DEV-GUI,
GUI>WEB-5). This name stays so existing imports keep working; it is the same module object."""
import sys

from core.map import tile_disk_cache as _moved

sys.modules[__name__] = _moved
