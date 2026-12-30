"""
Switches of the network inventory (PRIO 63 B2, owner DEV-UserDB; planung/NETZ_LAGEBILD/SKIZZE.md section 9).
Tk-free core module. Config key 'net_inventory'.

    POPT_CFG.get_net_inventory_cfg() -> normalized copy

enabled            master switch, default OFF (a new install collects nothing until the sysop switches it on)
src_*              sources (NET/ROM, MH, APRS RF, APRS-IS, BBS, connects), default on, APRS-IS off
pull_s ...         intervals and limits, int, see LIMITS
keep_*_d           retention in days for the night job (0 = never delete), see core/net_inventory/retention.py

The values come from core/net_inventory/catalog_const.DEFAULTS (one source, re-exported by catalog); 'enabled' is always off here.
Normalizing: unknown keys are dropped, a value of the wrong type gives the default, numbers are clamped.
"""
from core.net_inventory.catalog_const import AIS_DAY_MAX as _AIS_DAY_MAX     # pure constants (R60 USERDB-79)
from core.net_inventory.catalog_const import DEFAULTS as _CATALOG_DEFAULTS

CFG_KEY = 'net_inventory'

LIMITS = {
    'pull_s':          (10, 3600),
    'pos_min_move_m':  (0, 100000),
    'pos_track_s':     (0, 86400),
    'pos_jump_km':     (1, 20000),     # 0: every move of a fixed station would be a jump
    'pos_confirm_n':   (1, 10),
    'rank_expire_d':   (1, 3650),      # 0: every rank expires at once, the type flips each cycle
    'buffer_max':      (1000, 200000),
    'batch_max_items': (100, 20000),
    'tx_max_items':    (100, 5000),
    'tx_pause_ms':     (0, 1000),
    'ais_day_max':     (100, _AIS_DAY_MAX),    # the hard limit of DEV-DB is the top
    # retention (days, 0 = never delete; core/net_inventory/retention.MIN_KEEP_D is the shortest other value)
    'keep_station_d':  (0, 3650),
    'keep_link_d':     (0, 3650),
    'keep_seen_day_d': (0, 3650),
    'keep_link_day_d': (0, 3650),
    'keep_pos_hist_d': (0, 3650),
    'keep_event_d':    (0, 3650),
    'keep_seen_ais_d': (0, 3650),
    'keep_pos_mobile_d': (0, 3650),
    # B18: pure APRS-WX entries of the user DB (UserDB/wx_age; 0 = off, other values at least AGE_MIN_D)
    'udb_wx_age_d':    (0, 3650),
}
SWITCHES = ('enabled', 'src_nr', 'src_mh', 'src_aprs_rf', 'src_aprs_is', 'src_bbs', 'src_conn')


def getNew_net_inventory_cfg() -> dict:
    cfg = dict(_CATALOG_DEFAULTS)
    cfg['enabled'] = False
    return cfg


def normalize_net_inventory_cfg(raw) -> dict:
    """ Config value -> a new, valid dict with exactly the known keys """
    raw = raw if isinstance(raw, dict) else {}
    result = getNew_net_inventory_cfg()
    for key in SWITCHES:
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]
    for key, (low, high) in LIMITS.items():
        value = raw.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            result[key] = min(max(value, low), high)
    return result
