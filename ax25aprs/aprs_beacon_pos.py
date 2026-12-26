"""
Where the own APRS position beacon says it is (R69 L5, Security 432 KANN 2) - pure, no config access.

beacon_position_info(ais_cfg, own_locator) -> (lat, lon, locator):
  ais_lat/ais_lon when set (not 0/0): locator ''.
  else the middle of the APRS locator (ais_loc), then of the own locator of the station settings: that locator.
  else (None, None, ''): no position, the beacon is not sent.
locator_accuracy_km(locator, lat): half the diagonal of the locator square - how far the real place may be from
the middle that is sent.
"""
import math
import re

from fnc.loc_fnc import locator_to_coordinates

KM_PER_DEG = 111.2
# size of a locator square in degrees (lat, lon) by the number of characters
_CELL_DEG = {4: (1.0, 2.0), 6: (1 / 24, 2 / 24), 8: (1 / 240, 2 / 240), 10: (1 / 5760, 2 / 5760)}


def _clean(loc) -> str:
    return re.sub(r'[^A-Z0-9]', '', str(loc or '').upper())


def beacon_position_info(ais_cfg: dict, own_locator=''):
    try:
        lat, lon = float(ais_cfg.get('ais_lat', 0.0) or 0.0), float(ais_cfg.get('ais_lon', 0.0) or 0.0)
    except (TypeError, ValueError, AttributeError):
        lat, lon = 0.0, 0.0
    if lat or lon:
        return lat, lon, ''
    get = getattr(ais_cfg, 'get', None)
    for loc in ((get('ais_loc', '') if get else ''), own_locator):
        loc = str(loc or '').strip()
        if not loc:
            continue
        try:
            lat, lon = locator_to_coordinates(loc)
        except Exception:       # noqa: BLE001 - not a locator: try the next one
            continue
        if lat or lon:
            return float(lat), float(lon), _clean(loc)
    return None, None, ''


def locator_accuracy_km(locator, lat=0.0) -> float:
    """ 0.0 for no valid locator length """
    cell = _CELL_DEG.get(len(_clean(locator)))
    if cell is None:
        return 0.0
    half_lat = cell[0] / 2 * KM_PER_DEG
    half_lon = cell[1] / 2 * KM_PER_DEG * math.cos(math.radians(float(lat or 0.0)))
    return math.hypot(half_lat, half_lon)
