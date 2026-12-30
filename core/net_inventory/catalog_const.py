"""Network inventory (PRIO 63, owner DEV-UserDB): value catalogues, ranks, limits and the config defaults.

Pure constants, no imports (R60 KOORDINATION>USERDB-79): cfg.net_inventory_cfg and the config schema read
AIS_DAY_MAX and DEFAULTS from here without loading the inventory. core.net_inventory.catalog re-exports
every name (same objects); source of truth: DEV-UserDB/berichte/DATENMODELL_NETZINVENTAR.md section 3.
A new value is added here first; values not in a catalogue are dropped and counted.
"""

TYP = frozenset(('NODE', 'BBS', 'DIGI', 'USER', 'APRS-WX', 'APRS-OBJ', 'APRS-STN', 'IGATE', 'BEACON', 'GW', 'DXC'))

# source (3 characters at most) -> allowed 'how' values
HOW = {
    'NR': frozenset(('neighbour', 'node', 'broadcast')),
    'MH': frozenset(('heard', 'via', 'digi')),
    'ARF': frozenset(('pos', 'wx', 'obj', 'status', 'msg')),
    'AIS': frozenset(('pos', 'wx', 'obj', 'status', 'msg')),
    'TRC': frozenset(('pos',)),
    'BBS': frozenset(('sid', 'fwd', 'rline')),
    'CON': frozenset(('in', 'out')),
    'SYS': frozenset(),
    'UDB': frozenset(),
    'FX': frozenset(('destination',)),
}
SRC = frozenset(HOW)

KIND = frozenset(('nr_neighbour', 'nr_route', 'nr_path', 'digi', 'heard', 'bbs_fwd', 'bbs_route', 'conn',
                  'aprs_path'))
REAL_KINDS = ('nr_neighbour', 'nr_path', 'digi', 'heard', 'conn', 'bbs_fwd')    # drawn on maps
LINK_DAY_KINDS = frozenset(('nr_route', 'digi', 'conn'))                        # net_link_day (O4)
QUALITY_KINDS = frozenset(('nr_route',))                                        # quality 0-255

# rank: higher overwrites lower, equal rank: newer wins; SYS never expires (section 3.4)
TYP_RANK = {'SYS': 6, 'BBS': 5, 'ARF': 4, 'AIS': 4, 'NR': 3, 'CON': 2, 'MH': 1, 'UDB': 1, 'TRC': 1, 'FX': 3}
POS_RANK = {'SYS': 6, 'ARF': 5, 'AIS': 4, 'TRC': 3, 'BBS': 2, 'MH': 1, 'UDB': 1, 'NR': 0, 'CON': 0, 'FX': 0}
NEVER_EXPIRES = frozenset(('SYS',))

EVENT_KINDS = frozenset(('new_station', 'typ_change', 'alias_change', 'pos_jump', 'software_change',
                         'link_new', 'link_gone'))

# keys a supplier may send (section 4); anything else is dropped and logged once
SIGHT_KEYS = frozenset(('call', 'ts', 'src', 'port', 'typ', 'how', 'alias', 'hidden', 'software', 'first_seen',
                        'lat', 'lon', 'loc', 'mobile', 'frames', 'bytes'))
LINK_KEYS = frozenset(('a', 'b', 'kind', 'ts', 'src', 'port', 'quality'))

# APRS-IS hard limits (DEV-DB review of SKIZZE_MH_USERDB_GUI section 6, R41 S4; used by ax25aprs/aprs_inventory)
AIS_DAY_MAX = 10000         # new (call, 'AIS') pairs per UTC day; above: only counted, one WARNING a day
AIS_FILTER_MAX_KM = 1000    # an IS filter counts as "set" only if every range part is at most this wide
AIS_TICK_MAX = 2500         # AIS sightings per take (below batch_max_items, a bigger batch is dropped whole)

NO_PORT = -1                # port_id without a port (APRS-IS, nr_route, nr_path ...): never NULL in a key
WINDOW_S = 600              # one counted window: 10 minutes, all sources (U1)

ALIAS_MAX = 10
SOFTWARE_MAX = 20
CALL_MAX = 12

# switches of the config key 'net_inventory' (section 9); schema and normaliser at DEV-Config (B2)
DEFAULTS = {
    'enabled': False,           # factory: off (KOORDINATION, B2); the sysop turns it on
    'src_nr': True, 'src_mh': True, 'src_aprs_rf': True, 'src_bbs': True, 'src_conn': True,
    'src_aprs_is': False,       # APRS-IS: only a place where a call was seen (call audit), off by default (R41 S4)
    'ais_day_max': 10000,       # new APRS-IS calls per UTC day, at most AIS_DAY_MAX
    'pull_s': 60,
    'pos_min_move_m': 500, 'pos_track_s': 300, 'pos_jump_km': 50, 'pos_confirm_n': 3,
    'rank_expire_d': 90,
    'buffer_max': 20000, 'batch_max_items': 5000,
    'tx_max_items': 1000, 'tx_pause_ms': 50,
    # retention in days, 0 = never delete (SKIZZE_NETZINVENTAR_TABELLEN N1-N4; core/net_inventory/retention.py)
    'keep_station_d': 400, 'keep_link_d': 400, 'keep_seen_day_d': 90, 'keep_link_day_d': 90,
    'keep_pos_hist_d': 365, 'keep_event_d': 365,
    'keep_seen_ais_d': 30, 'keep_pos_mobile_d': 30,     # APRS-IS day rows, positions of mobile stations
    'udb_wx_age_d': 180,        # B18: pure APRS-WX user DB entries without a sighting (UserDB/wx_age)
}
# source -> switch
SRC_SWITCH = {'NR': 'src_nr', 'MH': 'src_mh', 'ARF': 'src_aprs_rf', 'AIS': 'src_aprs_is', 'BBS': 'src_bbs',
              'CON': 'src_conn'}
