"""
    PoPT - MH list (heard stations)

    One MyHeard entry per (port, call): last/first seen, counters, last and all
    digipeater routes, destinations, AXIP address, locator/distance (from UserDB)
    and the DX alarm that is triggered by new or long unseen stations.

    Threads
      * process_frame()  core tasker thread (MH.mh_task)
      * readers          GUI / CLI / port threads; they iterate over snapshots
                         (list(...)) because the tasker may add entries meanwhile.
"""
import copy
import hashlib
import os
import pickle
import shutil
import threading
import time
from types import SimpleNamespace
from collections import deque
from datetime import datetime

from UserDB.UserDBmain import USER_DB
from cfg.cfg_fnc import cleanup_obj_dict, set_obj_att, set_obj_att_fm_dict, write_file_atomic
from cfg.constant import CFG_mh_data_file, CLI_TYP_DIGI, MAX_PORTS
from core.station_alarm import WINDOW as HEARD_DAYS, StationAlarm, days_set, mark, station_alarm_event
from cfg.logger_config import logger, LOG_BOOK
from cfg.popt_config import POPT_CFG
from ax25.ax25_util.mh_retention import (MH_LIMITS, MH_MAX_ENTRIES, MH_MAX_ROUTES_PER_CALL,  # noqa: F401
                                         MH_MAX_TO_CALLS_PER_CALL, mh_limits)
from fnc.socket_fnc import check_ip_add_format
from fnc.str_fnc import conv_time_for_key

SHORT_MH_LEN = 40
DX_HIST_MAX = 500           # DX alarm history entries kept (perma history and marked calls)
DX_NOTIFY_MIN_SEC = 5.0     # flood brake: GUI/tracer are told at most every n s while the alarm is on
MAX_PORT_ID = MAX_PORTS - 1
OWN_CALLS_REFRESH_SEC = 60.0
# EAX.25/DAMA seen on air (PLAN_PROTOKOLL P0; source SSID bits, PE1CHL EXTENDED.txt)
DAMA_SLAVE_MIN_OBS = 5          # user decision P-13: 'DAMA slave' only as "likely" after >= 5 observations
DAMA_MASTER_KEEP_S = 24 * 3600  # a station counts as DAMA master this long after its last master frame
PROTO_KINDS = ('eax', 'dama_master', 'dama_slave')
# Retention (ROADMAP_CLEANUP 13g, user decision 2026-12-18): the MH no longer grows without limit
# Defaults and mh_cfg ranges (MH_LIMITS, cfg/schema/mh.py) in ax25/ax25_util/mh_retention.py
MH_PATHS_PER_CALL = 8           # path_stats per entry (route audit E1), the path heard longest ago goes first
MH_TRIM_EVERY_SEC = 600         # mh_task checks the limit at most this often (and save_mh_data always)
# Copy of the MH file made once before the first trim (KOORDINATION>CLEANUP-16)
MH_BACKUP_SUFFIX = '.pre_retention'
MH_BACKUP_RETRY_SEC = 600       # a failed copy is retried after this time; nothing is trimmed meanwhile


def base_call(call: str) -> str:
    """ 'MD1AAA-7' -> 'MD1AAA' """
    return str(call).split('-', 1)[0].upper()
_MUTABLE_ATTS = ('to_calls', 'route', 'all_routes', 'path_stats')


# upper limits of the whole-number alarm settings (same as cfg/schema/mh.py)
ALARM_INT_MAX = {'parm_distance_alarm': 20000, 'parm_lastseen_alarm': 3650, 'parm_alarm_auto_reset_min': 1440}
# station alarm (R41 S2): (low, high) per key; cfg/schema/mh.py gets them with S3 (DEV-Config)
ALARM_INT_RANGE = {'parm_rare_days': (0, 30), 'parm_rare_window': (7, 62), 'parm_alarm_per_call_h': (0, 168),
                   'parm_alarm_flood_h': (1, 1000)}
# station alarm (R41 S2, core/station_alarm.py): mh_cfg keys -> StationAlarm settings, with their defaults
ALARM_KEYS = (('parm_new_call_alarm', 'new', False), ('parm_lastseen_alarm', 'back_days', 30),
              ('parm_distance_alarm', 'dx_km', 50), ('parm_distance_direct_only', 'dx_direct_only', True),
              ('parm_rare_alarm', 'rare', True), ('parm_rare_days', 'rare_days', 2),
              ('parm_rare_window', 'rare_window', 30), ('parm_unknown_alarm', 'unknown', False),
              ('alarm_white', 'white', []), ('alarm_black', 'black', []),
              ('parm_alarm_per_call_h', 'per_call_h', 6), ('parm_alarm_flood_h', 'flood_h', 20))
ALARM_BOOL = ('parm_new_call_alarm', 'parm_distance_direct_only', 'parm_rare_alarm', 'parm_unknown_alarm')
ALARM_LISTS = ('alarm_white', 'alarm_black')
# 'unknown' (doc/specs/station_alarm.txt 2: "an entry without any data and never connected"): the user DB fields
# that count as data. The MH creates an entry for every heard station, so "no entry" alone would never alarm
# (Handbuch R81, KOORDINATION>CORE-238)
USERDB_DATA_FIELDS = ('Name', 'QTH', 'LOC', 'Land', 'ZIP', 'PRmail', 'Email', 'HTTP', 'Info', 'Sysop_Call', 'TYP',
                      'Alias', 'Software')


def userdb_blank(entry) -> bool:
    """ the station alarm's 'unknown': no user DB entry, or one without any data and never connected """
    if entry is None:
        return True
    try:
        if int(getattr(entry, 'Connects', 0) or 0) or getattr(entry, 'last_conn', None):
            return False
        return not any(str(getattr(entry, name, '') or '').strip() for name in USERDB_DATA_FIELDS)
    except (TypeError, ValueError):
        return False        # an odd entry is no alarm reason
# reasons as stored in the alarm history (CLI/GUI read 'new', 'lastseen', 'dist' since R9)
REASON_STORED = {'back': 'lastseen', 'dx': 'dist'}
ALARM_STATE_SUFFIX = '.alarm'       # day masks of the station alarm, next to the MH file
# reasons in the station alarm event: the core names
REASON_EVENT = {v: k for k, v in REASON_STORED.items()}
LASTSEEN_V2 = 30                    # user decision Q9: 'back again' goes to 30 days once, with a note


class MyHeard:
    """
    The class attributes are the defaults (and the attribute list used by the
    pickle/dict converters in cfg/cfg_fnc.py). __init__ gives every entry its own
    mutable containers and timestamps: before the 2026-12 refactoring all new
    entries shared ONE to_calls dict and ONE all_routes list (class attributes) and
    first_seen was the import time of the module.
    """
    own_call   = ''
    to_calls   = {}
    last_dest  = ''
    route              = []     # Last Route
    all_routes         = []
    # route audit E1: {'D1,D2' (digis as heard, '' = direct): [first heard, last heard, frames]}
    path_stats         = {}
    port               = ''
    port_id            = 0
    first_seen_port    = None
    first_seen         = datetime.now()
    last_seen          = datetime.now()
    pac_n      = 0  # N Packets
    byte_n     = 0  # N Bytes
    h_byte_n   = 0  # N Header Bytes
    rej_n      = 0  # N REJ
    axip_add   = '', 0  # IP, Port
    axip_fail  = 0  # Fail Counter
    locator    = ''
    distance   = -1
    # EAX.25/DAMA (PLAN_PROTOKOLL P0): time of the last frame with the hint, None = never
    eax_seen          = None    # source SSID bits '01': frame of a modulo-128 connection
    dama_master_seen  = None    # source SSID bits '10': sent by a DAMA master
    dama_slave_n      = 0       # frames of this station to a known DAMA master
    dama_slave_seen   = None
    # statistics H2: local days heard, [day ordinal of bit 0, mask] (bit i = day0 - i), HEARD_DAYS days kept
    heard_days        = None
    # PRIO 162: Dire Wolf receive quality (core/ext_process/rx_quality.apply_rxq: {'ts', 'last', 'fec', 'dec',
    # 'days', 'sid', 'base'}), only on ports with parm_ext_instance; put_rxq. An older PoPT drops it on load.
    rxq               = None

    def __init__(self):
        now = datetime.now()
        self.to_calls   = {}
        self.route      = []
        self.all_routes = []
        self.path_stats = {}
        self.first_seen = now
        self.last_seen  = now


def get_dx_tx_alarm_his_pack(
        port_id: int,
        call_str: str,
        via: str,
        path: list,
        locator: str,
        distance: float,
        typ: str,
):
    now = datetime.now()
    return {
        'ts': now,
        'port_id': port_id,
        'call_str': call_str,
        'via': via,
        'path': path,
        'loc': locator,
        'dist': distance,
        'typ': typ,
        'key': f"{conv_time_for_key(now)}{call_str}",

    }


def _time_key(value) -> datetime:
    """ Sort key for last_seen; entries without a readable time are the oldest. """
    return value if isinstance(value, datetime) else datetime.min


def _sort_num(value) -> float:
    """ sort key of a number field; not a number sorts lowest """
    if isinstance(value, bool):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return float('-inf')


def count_path(ent, key: str, when, keep: int = MH_PATHS_PER_CALL):
    """ route audit E1: one frame of ent heard over path key at when; at most keep paths per entry,
    the path heard longest ago goes first """
    stats = getattr(ent, 'path_stats', None)
    if not isinstance(stats, dict):
        stats = ent.path_stats = {}
    row = stats.get(key)
    if row is not None:
        row[1] = when
        row[2] += 1
        return
    while len(stats) >= keep:
        del stats[min(stats, key=lambda k: _time_key(stats[k][1]))]
    stats[key] = [when, when, 1]


def mark_heard_day(ent, when: datetime):
    """ statistics H2: ent heard on the local day of when (cheap when the bit is already set) """
    day = when.toordinal()
    rec = getattr(ent, 'heard_days', None)
    if not isinstance(rec, list) or len(rec) != 2:
        ent.heard_days = [day, 1]
        return
    if rec[0] == day and rec[1] & 1:
        return
    mark(rec, day)


def heard_in_days(ent, first: int, last: int) -> bool:
    """ ent heard on a local day first <= day <= last (day ordinals; False without a day mask) """
    rec = getattr(ent, 'heard_days', None)
    if not isinstance(rec, list) or len(rec) != 2:
        return False
    try:
        return days_set(rec, first, last) > 0
    except TypeError:
        return False


def _trim_to_calls(ent, keep: int = MH_MAX_TO_CALLS_PER_CALL):
    """ to_calls ({destination: {route: time}}) to keep entries: the newest stay. """
    newest = sorted(ent.to_calls.items(),
                    key=lambda kv: max((_time_key(t) for t in kv[1].values()), default=datetime.min)
                    if isinstance(kv[1], dict) else datetime.min)
    ent.to_calls = dict(newest[-keep:])


def _repair_shared_containers(mh_db: dict):
    """
    Entries saved by older versions may share to_calls/all_routes with other entries
    (see MyHeard). Shared containers hold the routes/destinations of *all* stations
    created in one session and cannot be attributed any more: they are rebuilt from
    the entry's own last route/destination. Returns the number of repaired entries.
    """
    usage = {}
    for port_db in mh_db.values():
        for ent in port_db.values():
            for att in ('to_calls', 'all_routes'):
                obj = getattr(ent, att, None)
                if obj is not None:
                    usage[id(obj)] = usage.get(id(obj), 0) + 1
    repaired = 0
    for port_db in mh_db.values():
        for ent in port_db.values():
            shared = any(usage.get(id(getattr(ent, att, None)), 0) > 1 for att in ('to_calls', 'all_routes'))
            if not shared:
                continue
            route = list(getattr(ent, 'route', []) or [])
            ent.all_routes = [route]
            ent.to_calls = {}
            if getattr(ent, 'last_dest', ''):
                ent.to_calls[ent.last_dest] = {','.join(route): ent.last_seen}
            repaired += 1
    return repaired


class MHList:
    # defaults (immutable) for the alarm state; __init__/_load_fm_cfg set the real values
    parm_alarm_auto_reset_min = 10
    parm_distance_direct_only = True
    parm_dx_alarm_on = True         # PRIO 170: the DX alarm of the station (off: no trigger, no DX mode start)
    _session_start = 0.0
    _downtime_sec = 0.0
    station_alarm = None            # core.station_alarm.StationAlarm (created in _load_fm_cfg or on first use)
    heard_days_since = None         # statistics H2: day ordinal the day masks started (_load_fm_cfg)
    _station_alarm_src = None
    _ssid_index = None
    _own_bases = (0.0, frozenset())
    _own_bases_err = False
    _mh_trim_next = 0.0
    _mh_lim = (MH_MAX_ENTRIES, MH_MAX_ROUTES_PER_CALL, MH_MAX_TO_CALLS_PER_CALL)
    _mh_backup_due = 0.0        # 0.0: no backup needed (made, or no old file), else monotonic() of the next try
    _mh_saved_digest = None     # PRIO 164 S4: sha256 of the bytes this run last wrote to the MH file
    _alarm_saved_digest = None  # PRIO 164 S8: ... to the station alarm days file (mh.popt.alarm)

    def __init__(self, popt_handler):
        self._port_handler                  = popt_handler
        self.dx_alarm_trigger               = False
        self.last_dx_alarm                  = time.time()
        self._MH_db: {int: {str: MyHeard}}  = {}
        self._short_MH                      = deque([], maxlen=SHORT_MH_LEN)
        # Held by the tasker while frames are processed and by save_mh_data() while copying.
        self._lock                          = threading.Lock()
        ############################
        # MH
        self._load_mh_file()
        self._init_short_MH()
        ##################
        # History Data
        self._dx_alarm_hist         = []       # For GUI MH
        self.dx_alarm_perma_hist    = {}       # CLI DX List
        ##################
        # Parameter
        self.parm_new_call_alarm    = False
        self.parm_distance_alarm    = 50
        self.parm_lastseen_alarm    = 1
        self.parm_alarm_ports       = []
        self.parm_alarm_auto_reset_min  = 10        # 0 = until reset
        self.parm_distance_direct_only  = True      # distance alarm only for directly heard stations
        self._session_start         = time.time()
        self._ssid_index            = None          # {port_id: {base call: {calls}}}, built lazily
        self._own_bases             = (0.0, frozenset())
        self._load_fm_cfg()
        self._mh_trim_next          = 0.0           # time.monotonic() of the next periodic trim
        self._mh_lim                = mh_limits(POPT_CFG.get_CFG_MH())
        # the backup is due only if the old file exists and no backup was made yet
        backup = CFG_mh_data_file + MH_BACKUP_SUFFIX
        self._mh_backup_due         = 0.0 if os.path.exists(backup) or not os.path.exists(CFG_mh_data_file) \
            else time.monotonic()
        with self._lock:
            self.trim_mh()                          # files of older versions may be larger
            self._rxq_limit()

    # ===========================
    @property
    def MH_db(self):
        return dict(self._MH_db)

    def path_stats(self) -> dict:
        """ route audit E1, copy for other threads: {(port_id, call): {path key: (first, last, frames)}} """
        with self._lock:
            return {(port_id, call): {k: tuple(v) for k, v in dict(getattr(ent, 'path_stats', None) or {}).items()}
                    for port_id, port_db in self._MH_db.items() for call, ent in port_db.items()
                    if getattr(ent, 'path_stats', None)}

    # ===========================
    # Load / Save
    def _load_mh_file(self):
        mh_load = {}
        logger.info(f"MH: loading MH fm {CFG_mh_data_file}")
        try:
            with open(CFG_mh_data_file, 'rb') as inp:
                mh_load = pickle.load(inp)
        except FileNotFoundError:
            logger.info("MH: no MH file yet, starting empty")     # first start: expected (LOGS-4)
        except EOFError as e:
            if os.path.getsize(CFG_mh_data_file):
                self._mh_file_broken(e)                 # cut off: broken, not missing
            else:
                logger.warning(f"MH: {CFG_mh_data_file} is empty. Creating new MH !")
            mh_load = {}
        except Exception as e:  # noqa: a damaged pickle raises nearly anything (UnicodeDecodeError, TypeError,
            # ValueError, MemoryError, OverflowError ...); PoPT must start anyway
            self._mh_file_broken(e)
            mh_load = {}
        if mh_load and not isinstance(mh_load, dict):
            self._mh_file_broken(TypeError(type(mh_load).__name__))
            mh_load = {}

        if mh_load:
            try:
                if type(list(mh_load.keys())[0]) is int:    # New (each Port own MH)
                    logger.info("MH: loading new MH")
                    self._load_MH_new(mh_load)
                else:
                    # Load old MH List Format VER < '2.101.4'
                    logger.info("MH: loading old MH")
                    self._load_MH_old(mh_load)
            except Exception as e:      # noqa: content of a damaged file, see above
                self._mh_file_broken(e)
                self._MH_db = {}
        self._load_MH_update_ent()
        repaired = _repair_shared_containers(self._MH_db)
        if repaired:
            logger.warning(f"MH: {repaired} entries had shared route/destination data (old bug), rebuilt")

    @staticmethod
    def _mh_file_broken(err):
        """ The MH file cannot be used: keep a copy (<file>.corrupt-<time>, never overwritten), start with an
            empty MH. Without the copy the next save would write over the only remaining data. """
        target = f"{CFG_mh_data_file}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}"
        n = 1
        while os.path.exists(target):
            target = f"{CFG_mh_data_file}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}-{n}"
            n += 1
        try:
            shutil.copy2(CFG_mh_data_file, target)
        except OSError as ex:
            target = f'none ({ex!r})'
        logger.error(f"MH: {CFG_mh_data_file} unreadable ({err!r}), copy: {target}. Creating new MH !")

    def _load_MH_old(self, mh_load):
        if not mh_load:
            return
        for call in mh_load:
            if type(mh_load[call]) is dict:
                load_ent = set_obj_att_fm_dict(new_obj=MyHeard(), input_obj=mh_load[call])
            else:
                load_ent = set_obj_att(new_obj=MyHeard(), input_obj=mh_load[call])
            port = int(load_ent.port_id)
            if port not in self._MH_db.keys():
                self._MH_db[port] = {}
            self._MH_db[port][call] = load_ent

    def _load_MH_new(self, mh_load):
        if not mh_load:
            return
        for port in list(mh_load.keys()):
            if not isinstance(port, int) or not isinstance(mh_load[port], dict):
                logger.warning(f"MH: port {port!r} of {CFG_mh_data_file} has no usable entries, skipped")
                continue
            if port not in self._MH_db.keys():
                self._MH_db[port] = {}
            for call in list(mh_load[port].keys()):
                if type(mh_load[port][call]) is dict:
                    try:
                        if type(mh_load[port][call]['to_calls']) is list:
                            # FIX old MH
                            mh_load[port][call]['to_calls'] = {}
                        self._MH_db[port][call] = set_obj_att_fm_dict(new_obj=MyHeard(), input_obj=mh_load[port][call])
                    except KeyError:
                        pass
                else:
                    if hasattr(mh_load[port][call], 'to_calls'):
                        if type(mh_load[port][call].to_calls) is list:
                            # FIX old MH
                            mh_load[port][call].to_calls = {}
                        self._MH_db[port][call] = set_obj_att(new_obj=MyHeard(), input_obj=mh_load[port][call])

    def _load_MH_update_ent(self):
        """ Add attributes introduced by newer versions (fresh containers per entry). """
        for port in list(self._MH_db.keys()):
            for call in list(self._MH_db[port].keys()):
                ent = self._MH_db[port][call]
                if not isinstance(getattr(ent, 'rxq', None), (dict, type(None))):
                    ent.rxq = None                  # PRIO 162: a damaged value starts anew
                defaults = None
                for att in dir(MyHeard):
                    if att.startswith('__') or hasattr(ent, att):
                        continue
                    defaults = defaults or MyHeard()
                    setattr(ent, att, copy.copy(getattr(defaults, att)))

    def save_mh_data(self):
        logger.info('MH: Save MH')
        self._save_to_cfg()
        with self._lock:
            self.trim_mh()
            tmp_mh = copy.deepcopy(self._MH_db)
        for k in list(tmp_mh.keys()):
            tmp_mh[k] = cleanup_obj_dict(tmp_mh[k])
        raw = pickle.dumps(tmp_mh, pickle.HIGHEST_PROTOCOL)
        digest = hashlib.sha256(raw).digest()
        if digest == self._mh_saved_digest and os.path.isfile(CFG_mh_data_file):
            # PRIO 164 S4 (M4): nothing changed since the last save - the same bytes are in the file
            logger.info('MH: unchanged, not written')
        else:
            # atomic: a failing dump no longer truncates the MH file
            write_file_atomic(CFG_mh_data_file, lambda outp: outp.write(raw))
            self._mh_saved_digest = digest
        with self._lock:
            self._station_alarm().trim()
            state_ok = True
        try:
            self._save_alarm_state()
        except OSError as ex:
            state_ok = False
            logger.error(f'MH: station alarm days not saved: {ex!r}')
        del state_ok
        logger.info('MH: Save MH complete')

    ###############################
    # Main CFG/PARAM
    def _load_fm_cfg(self):
        mh_cfg = POPT_CFG.get_CFG_MH()
        # older versions kept every alarm (duplicates, unbounded): unique, newest last, bounded
        self._dx_alarm_hist = list(dict.fromkeys(reversed(mh_cfg.get('dx_alarm_hist', []) or [])))[::-1][-DX_HIST_MAX:]
        perma = dict(mh_cfg.get('dx_alarm_perma_hist', {}) or {})
        self.dx_alarm_perma_hist = {k: perma[k] for k in sorted(perma)[-DX_HIST_MAX:]}
        self.parm_new_call_alarm = mh_cfg.get('parm_new_call_alarm', False)
        self.parm_distance_alarm = mh_cfg.get('parm_distance_alarm', 50)
        self.parm_lastseen_alarm = mh_cfg.get('parm_lastseen_alarm', 1)
        self.parm_alarm_ports = mh_cfg.get('parm_alarm_ports', [])
        self.parm_alarm_auto_reset_min = int(mh_cfg.get('parm_alarm_auto_reset_min', 10) or 0)
        self.parm_distance_direct_only = bool(mh_cfg.get('parm_distance_direct_only', True))
        self.alarm_notes = []               # one-time notes for the GUI/log (update of the alarm settings)
        self.parm_dx_alarm_on = self._dx_alarm_on_fm_cfg(mh_cfg)
        if not mh_cfg.get('alarm_v2'):
            # R41 (user decision Q9): 'back again' (formerly 'last seen') goes to 30 days once
            if self.parm_lastseen_alarm and int(self.parm_lastseen_alarm) < LASTSEEN_V2:
                note = (f'Station alarm: "back again" now after {LASTSEEN_V2} days without hearing '
                        f'(was {int(self.parm_lastseen_alarm)}); change it in the MH alarm settings')
                self.alarm_notes.append(note)
                logger.info(f'MH: {note}')
                LOG_BOOK.info(f'MH: {note}')
                self.parm_lastseen_alarm = LASTSEEN_V2
            mh_cfg['alarm_v2'] = True
            mh_cfg['parm_lastseen_alarm'] = int(self.parm_lastseen_alarm)
            POPT_CFG.set_CFG_MH(mh_cfg)
        for key, _att, default in ALARM_KEYS:
            if key in ('parm_new_call_alarm', 'parm_lastseen_alarm', 'parm_distance_alarm',
                       'parm_distance_direct_only'):
                continue
            value = mh_cfg.get(key, default)
            if key in ALARM_LISTS:
                value = [str(v) for v in (value or []) if isinstance(v, str)]
            elif key in ALARM_BOOL:
                value = bool(value)
            setattr(self, key, value)
        self.station_alarm = None
        for entry in self._station_alarm().invalid:
            logger.warning(f'MH: station alarm list entry {entry!r} is not a valid call pattern, ignored')
        self._load_alarm_state()
        if not getattr(self, 'heard_days_since', None):
            self.heard_days_since = datetime.now().toordinal()     # H2: first day with day masks (partial)
        # time PoPT was off before this start (last save of the previous run -> start of this one)
        last_alive = mh_cfg.get('last_alive') or 0
        start = getattr(self, '_session_start', time.time())
        self._downtime_sec = max(0.0, start - float(last_alive)) if last_alive else 0.0
        self._dx_notified = 0.0

    def _station_alarm_cfg(self) -> dict:
        return {att: getattr(self, key, default) for key, att, default in ALARM_KEYS}

    def _alarm_state_file(self) -> str:
        return CFG_mh_data_file + ALARM_STATE_SUFFIX

    def _load_alarm_state(self):
        """ day masks of the station alarm; first start: seeded from the MH (last heard day per station) """
        path = self._alarm_state_file()
        self.heard_days_since = None
        if os.path.exists(path):
            try:
                with open(path, 'rb') as inp:
                    state = pickle.load(inp)
                if isinstance(state, dict) and isinstance(state.get('heard_days_since'), int):
                    self.heard_days_since = state['heard_days_since']
                if self.station_alarm.from_state(state):
                    return
            except (OSError, pickle.UnpicklingError, EOFError, ValueError, TypeError, AttributeError) as ex:
                logger.warning(f'MH: station alarm days not readable ({ex!r}), seeded from the MH')
        heard = {}
        for port_db in list((getattr(self, '_MH_db', None) or {}).values()):
            for call, ent in list(port_db.items()):
                seen = getattr(ent, 'last_seen', None)
                if isinstance(seen, datetime):
                    base = base_call(call)
                    heard[base] = max(heard.get(base, 0.0), seen.timestamp())
        self.station_alarm.seed(heard.items())

    def _save_alarm_state(self):
        state = self._station_alarm().to_state()
        if getattr(self, 'heard_days_since', None):
            state['heard_days_since'] = int(self.heard_days_since)     # statistics H2, ignored by StationAlarm
        raw = pickle.dumps(state, pickle.HIGHEST_PROTOCOL)
        digest = hashlib.sha256(raw).digest()
        path = self._alarm_state_file()
        if digest == self._alarm_saved_digest and os.path.isfile(path):
            return                  # PRIO 164 S8: unchanged since the last save - no rewrite at every autosave
        write_file_atomic(path, lambda outp: outp.write(raw))
        self._alarm_saved_digest = digest

    # Alarm settings for GUI/CLI (checked, effective at once, saved at once)
    def get_alarm_cfg(self) -> dict:
        cfg = {
            'parm_new_call_alarm': bool(self.parm_new_call_alarm),
            'parm_distance_alarm': int(self.parm_distance_alarm),
            'parm_lastseen_alarm': int(self.parm_lastseen_alarm),
            'parm_alarm_ports': sorted(int(p) for p in self.parm_alarm_ports),
            'parm_alarm_auto_reset_min': int(self.parm_alarm_auto_reset_min),
            'parm_distance_direct_only': bool(self.parm_distance_direct_only),
            'parm_dx_alarm_on': bool(self.parm_dx_alarm_on),
        }
        for key, _att, default in ALARM_KEYS:
            if key not in cfg:
                value = getattr(self, key, default)
                cfg[key] = list(value) if key in ALARM_LISTS else (bool(value) if key in ALARM_BOOL else int(value))
        return cfg

    def set_alarm_cfg(self, cfg: dict) -> bool:
        """ Sets the given keys of get_alarm_cfg(). Distances in km, days as whole numbers >= 0
        (0 = off), ports 0..9; upper limits as in cfg/schema/mh.py. Invalid values -> False, nothing changed. """
        new = self.get_alarm_cfg()
        try:
            for key, top in ALARM_INT_MAX.items():
                if key in cfg:
                    val = int(cfg[key])
                    if not 0 <= val <= top:
                        return False
                    new[key] = val
            for key, (low, top) in ALARM_INT_RANGE.items():
                if key in cfg:
                    val = int(cfg[key])
                    if not low <= val <= top:
                        return False
                    new[key] = val
            for key in ALARM_BOOL + ('parm_dx_alarm_on',):
                if key in cfg:
                    new[key] = bool(cfg[key])
            for key in ALARM_LISTS:
                if key in cfg:
                    if not isinstance(cfg[key], (list, tuple)) or not all(isinstance(v, str) for v in cfg[key]):
                        return False
                    new[key] = [v.strip().upper() for v in cfg[key] if v.strip()]
            if 'parm_alarm_ports' in cfg:
                ports = sorted({int(p) for p in cfg['parm_alarm_ports']})
                if any(p < 0 or p > MAX_PORT_ID for p in ports):
                    return False
                new['parm_alarm_ports'] = ports
        except (TypeError, ValueError):
            return False
        self.parm_new_call_alarm = new['parm_new_call_alarm']
        self.parm_distance_alarm = new['parm_distance_alarm']
        self.parm_lastseen_alarm = new['parm_lastseen_alarm']
        self.parm_alarm_ports = list(new['parm_alarm_ports'])        # new list: readers keep a consistent one
        self.parm_alarm_auto_reset_min = new['parm_alarm_auto_reset_min']
        self.parm_distance_direct_only = new['parm_distance_direct_only']
        switched_off = bool(self.parm_dx_alarm_on) and not new['parm_dx_alarm_on']
        self.parm_dx_alarm_on = new['parm_dx_alarm_on']
        for key, _att, _default in ALARM_KEYS:
            setattr(self, key, list(new[key]) if key in ALARM_LISTS else new[key])
        self._station_alarm()                                          # new settings, clears the list cache
        mh_cfg = POPT_CFG.get_CFG_MH()
        mh_cfg.update(new)
        POPT_CFG.set_CFG_MH(mh_cfg)
        if switched_off and self.dx_alarm_trigger:
            self.acknowledge_dx_alarm()     # PRIO 170: off ends a running alarm (symbol, GPIO, DX mode tail)
        return True

    @staticmethod
    def _dx_alarm_on_fm_cfg(mh_cfg) -> bool:
        """ PRIO 170: the switch of the core; a config from before it: the local GUI's DX alarm switch once
            (gui_main_parm.gui_cfg_dx_alarm, on from the factory) - the next autosave stores it in mh_cfg """
        if 'parm_dx_alarm_on' in mh_cfg:
            return bool(mh_cfg['parm_dx_alarm_on'])
        try:
            gui = POPT_CFG.load_guiPARM_main() or {}
            on = bool(gui.get('gui_cfg_dx_alarm', True))
        except Exception:   # noqa: BLE001 - no GUI part in the config: the factory value
            on = True
        logger.info(f'MH: DX alarm switch taken over from the GUI settings: {"on" if on else "off"}')
        return on

    def _save_to_cfg(self):
        mh_cfg = POPT_CFG.get_CFG_MH()
        mh_cfg['dx_alarm_hist'] = list(self._dx_alarm_hist)
        mh_cfg['dx_alarm_perma_hist'] = dict(self.dx_alarm_perma_hist)
        mh_cfg['parm_new_call_alarm'] = bool(self.parm_new_call_alarm)
        mh_cfg['parm_distance_alarm'] = int(self.parm_distance_alarm)
        mh_cfg['parm_lastseen_alarm'] = int(self.parm_lastseen_alarm)
        mh_cfg['parm_alarm_ports'] = list(self.parm_alarm_ports)
        mh_cfg['parm_alarm_auto_reset_min'] = int(self.parm_alarm_auto_reset_min)
        mh_cfg['parm_distance_direct_only'] = bool(self.parm_distance_direct_only)
        for key, value in self.get_alarm_cfg().items():
            mh_cfg[key] = value
        # autosave and stop: end of the running time. After a crash the downtime is too long by at most
        # one autosave interval (fewer 'not heard' alarms, never more)
        mh_cfg['last_alive'] = time.time()
        POPT_CFG.set_CFG_MH(mh_cfg)

    #########################
    # DX Alarm
    def acknowledge_dx_alarm(self):
        """ Reset the alarm state (symbol, GPIO) - GUI click, CLI (sysop), auto reset """
        api = getattr(self._port_handler, 'api', None)
        if api is not None:
            api.set_dxAlarm(False)              # resets dx_alarm_trigger and the GUI symbol
        else:
            self.dx_alarm_trigger = False

    def dx_alarm_timeout_task(self):
        """ Tasker: auto reset n minutes after the last alarm (0 = until reset). Also marks today as a running
        day of the station alarm and logs its flood brake summary once per hour. """
        sa = self._station_alarm()
        sa.note_running()
        more = sa.take_more()
        if more is not None:
            self._emit_station_alarm(station_alarm_event(reason='more', more=more.more, ts=more.ts))
            LOG_BOOK.info(f'STATION-ALARM: +{int(more.more)} more alarms held back by the flood brake '
                          f'(limit {int(sa.cfg["flood_h"])}/h)')
        minutes = int(self.parm_alarm_auto_reset_min or 0)
        if not self.dx_alarm_trigger or minutes <= 0:
            return False
        if time.time() - float(self.last_dx_alarm) < minutes * 60:
            return False
        self.acknowledge_dx_alarm()
        return True

    def _own_base_calls(self) -> frozenset:
        """ Base calls of the own stations (all SSIDs are own), refreshed every minute """
        stamp, bases = self._own_bases
        now = time.monotonic()
        if not bases or now - stamp > OWN_CALLS_REFRESH_SEC:
            try:
                bases = frozenset(base_call(c) for c in POPT_CFG.get_stat_CFG_keys() if c)
                self._own_bases_err = False
            except Exception:
                logger.exception('MH: own station calls not readable')
                bases = frozenset()
                self._own_bases_err = True
            self._own_bases = (now, bases)
        return bases

    def _ssid_calls(self, port_id: int, base: str) -> set:
        """ Calls (all SSIDs) of a base call heard on a port """
        if self._ssid_index is None:
            index = {}
            for p_id, port_db in list(self._MH_db.items()):
                for call in list(port_db.keys()):
                    index.setdefault(p_id, {}).setdefault(base_call(call), set()).add(call)
            self._ssid_index = index
        return self._ssid_index.setdefault(port_id, {}).setdefault(base, set())

    def _known_anywhere(self, base: str, skip_port=None) -> bool:
        """ an SSID of the base call is in the MH on any port except skip_port """
        if self._ssid_index is None:
            self._ssid_calls(0, base)               # builds the index
        return any(index.get(base) for p_id, index in list(self._ssid_index.items()) if p_id != skip_port)

    def _station_alarm(self) -> StationAlarm:
        """ the station alarm with the current parm_* settings (reconfigured when they were changed directly) """
        cfg = self._station_alarm_cfg()
        if self.station_alarm is None:
            self.station_alarm = StationAlarm(cfg, own_bases=self._own_base_calls)
            self._station_alarm_src = cfg
        elif cfg != self._station_alarm_src:
            self._station_alarm_src = cfg
            self.station_alarm.configure(cfg)
        self.station_alarm.set_downtime(getattr(self, '_session_start', 0.0), self._downtime_sec)
        return self.station_alarm

    def _station_alarm_decide(self, call_str, source, port_id, rx_time, distance, direct, is_new, siblings,
                              unknown=False):
        """ station alarm for one MH frame (core/station_alarm.py). siblings: (last_seen, distance) of the
        station's SSIDs on this port before this frame; unknown: userdb_blank of its entry. Returns a Decision or
        None. """
        sa = self._station_alarm()
        base = base_call(call_str)
        known = bool(siblings) or self._known_anywhere(base, skip_port=port_id)     # this port: siblings
        prev_seen = max((s for s, _ in siblings if isinstance(s, datetime)), default=None)
        km = float(distance) if distance and distance > 0 else None
        try:
            ports_on = self.parm_alarm_ports
            return sa.decide(call_str, source, port_id, rx_time.timestamp(), km=km, direct=direct, known=known,
                             dist_known_before=any((d or 0) > 0 for _, d in siblings),
                             port_on=port_id in ports_on, unknown=bool(unknown),
                             last_seen=prev_seen.timestamp() if prev_seen is not None else None)
        except Exception:                           # the receive path must go on; logged with the trace
            logger.exception('MH: station alarm decision failed')
            return None

    def station_alarm_heard(self, call: str, source: str, port_id=None, ts: float = None, km=None,
                            direct: bool = True) -> bool:
        """ source free hook for receivers outside process_frame (APRS-RF, DEV-APRS): decides and raises the
        alarm. source 'aprs_is' never alarms (user decision F2). True if an alarm was raised. """
        ts = time.time() if ts is None else float(ts)
        with self._lock:
            base = base_call(call)
            dec = self._station_alarm().decide(call, source, port_id, ts, km=km, direct=direct,
                                            known=self._known_anywhere(base),
                                            unknown=userdb_blank(USER_DB.get_entry(call, add_new=False)),
                                            port_on=port_id in self.parm_alarm_ports)
        if dec is None:
            return False
        self._raise_station_alarm(dec)
        return True

    # Station alarm event (fixed interface, doc/specs/station_alarm.txt section 5): notify (DEV-Core) and
    # automation (DEV-Plan-Automation) subscribe here instead of polling the history.
    def add_station_alarm_listener(self, listener):
        """ listener(event: dict) is called for every alarm and once per flood brake summary. It runs in the
        thread that raised the alarm (tasker, MH lock may be held): keep it short, hand work to a queue. """
        listeners = list(getattr(self, '_alarm_listeners', None) or [])
        if listener not in listeners:
            listeners.append(listener)
        self._alarm_listeners = listeners          # new list: a running emit keeps its own

    def remove_station_alarm_listener(self, listener):
        self._alarm_listeners = [fn for fn in (getattr(self, '_alarm_listeners', None) or []) if fn != listener]

    def _emit_station_alarm(self, event: dict):
        for listener in list(getattr(self, '_alarm_listeners', None) or []):
            try:
                listener(dict(event))
            except Exception:                       # one bad subscriber must not stop the alarm
                logger.exception('MH: station alarm listener failed')

    def _raise_station_alarm(self, dec):
        """ alarm without an MH entry (APRS-RF): history entry and the alarm state """
        ent = SimpleNamespace(port_id=dec.port_id if dec.port_id is not None else -1, own_call=dec.call,
                              route=[], locator='', distance=float(dec.km or 0))
        self._set_dx_alarm(ent=ent, reason=REASON_STORED.get(dec.reason, dec.reason), unseen_days=dec.days,
                           force=True, pattern=dec.pattern, typ=str(dec.source).upper())

    def _set_dx_alarm(self, ent, reason='', unseen_days=0, force=False, pattern='', typ='MHEARD'):
        """ reason: 'new' | 'lastseen' | 'dist' | 'rare' | 'list' | 'unknown' (stored in the alarm history, ''
        for old callers). force: the station alarm decided already (white list hits on ports whose alarm is
        off, APRS-RF) """
        port_id = ent.port_id
        if force or port_id in self.parm_alarm_ports:
            now = time.time()
            event = station_alarm_event(
                call=ent.own_call, reason=REASON_EVENT.get(reason, reason), port=port_id,
                source='ax25' if typ == 'MHEARD' else str(typ).lower(), km=ent.distance, locator=ent.locator,
                path=list(ent.route or []), days=unseen_days, pattern=pattern, ts=now)
            if not self.parm_dx_alarm_on:
                # PRIO 170: switched off - kept in the history (the MH window lists it) and the station alarm
                # event (notify has its own categories; the DX mode asks parm_dx_alarm_on), but no trigger:
                # no symbol, GPIO, tracer, DX mode start
                self._add_dx_alarm_hist(ent=ent, reason=reason, unseen_days=unseen_days, pattern=pattern, typ=typ)
                self._emit_station_alarm(event)
                return
            was_on = bool(self.dx_alarm_trigger)
            self.dx_alarm_trigger   = True
            self.last_dx_alarm      = now
            # marked calls: no duplicates, newest last, bounded
            if ent.own_call in self._dx_alarm_hist:
                self._dx_alarm_hist.remove(ent.own_call)
            self._dx_alarm_hist.append(ent.own_call)
            del self._dx_alarm_hist[:-DX_HIST_MAX]
            self._add_dx_alarm_hist(ent=ent, reason=reason, unseen_days=unseen_days, pattern=pattern, typ=typ)
            self._emit_station_alarm(event)
            # flood brake: always when the alarm was off, else at most every DX_NOTIFY_MIN_SEC
            if not was_on or now - getattr(self, '_dx_notified', 0.0) >= DX_NOTIFY_MIN_SEC:
                self._dx_notified = now
                self._port_handler.api.set_dxAlarm()

    def _add_dx_alarm_hist(self, ent, reason='', unseen_days=0, pattern='', typ='MHEARD'):
        via = ''
        if ent.route:
            via = ent.route[-1]
        hist_struc = get_dx_tx_alarm_his_pack(
            port_id=int(ent.port_id),
            call_str=str(ent.own_call),
            via=str(via),
            path=list(ent.route),
            locator=str(ent.locator),
            distance=int(ent.distance),
            typ=str(typ),
        )
        hist_struc['reason'] = str(reason)
        hist_struc['unseen_days'] = int(unseen_days) if reason in ('lastseen', 'rare') else 0
        if pattern:
            hist_struc['pattern'] = str(pattern)
        self.dx_alarm_perma_hist[str(hist_struc['key'])] = dict(hist_struc)
        if len(self.dx_alarm_perma_hist) > DX_HIST_MAX:
            # keys start with the alarm time: the smallest are the oldest
            for old in sorted(self.dx_alarm_perma_hist)[:len(self.dx_alarm_perma_hist) - DX_HIST_MAX]:
                del self.dx_alarm_perma_hist[old]
        LOG_BOOK.info(f"DX-ALARM: {ent.own_call} - Port: {int(ent.port_id)} - LOC: {str(ent.locator)} "
                      f"- Dist:{int(round(ent.distance))}")
        if ent.route:
            LOG_BOOK.info(f"DX-ALARM: {ent.own_call} - Route: {'>'.join(ent.route)}")

    def is_dx_alarm_f_call(self, call: str):
        return bool(call in self._dx_alarm_hist)

    def reset_dx_alarm_his(self):
        self._dx_alarm_hist     = []
        self.dx_alarm_trigger   = False

    def reset_dxHistory(self):
        self.dx_alarm_trigger = False
        self._dx_alarm_hist = []  # For GUI MH
        self.dx_alarm_perma_hist = {}  # CLI DX List

    def get_dx_alarm_perma_his(self):
        return self.dx_alarm_perma_hist

    #########################
    # Frame input (core tasker thread, self._lock held by the caller)
    def process_frame(self, data, digi=''):
        org_port_id = data['port_id']
        primary_port_id = data['primary_port_id']
        port_id = primary_port_id if primary_port_id != -1 else org_port_id

        ax25_frame = data['ax_frame']
        rx_time = ax25_frame.get('rx_time') or datetime.now()
        if port_id not in self._MH_db:
            self._MH_db[int(port_id)] = {}
        ########################
        # MH Entry
        call_str = digi or ax25_frame.get('from_call_str', '')
        if not call_str:
            return
        port_db = self._MH_db[port_id]
        ent = port_db.get(call_str)
        # state of all SSIDs of this station before this frame (alarm per base call)
        ssid_calls = self._ssid_calls(port_id, base_call(call_str))
        siblings = [(getattr(port_db[c], 'last_seen', None), getattr(port_db[c], 'distance', -1))
                    for c in ssid_calls if c in port_db]
        is_new = ent is None
        if is_new:
            ent = port_db[call_str] = MyHeard()
            ent.first_seen = rx_time
            ssid_calls.add(call_str)
        ent.last_seen  = rx_time
        mark_heard_day(ent, rx_time)
        ent.own_call   = call_str
        ent.pac_n += 1
        if primary_port_id != -1:
            ent.port = f"{primary_port_id}-{org_port_id}"
        else:
            ent.port = f"{org_port_id}"
        ent.port_id = int(port_id)
        if getattr(ent, 'first_seen_port', None) is None:
            ent.first_seen_port = org_port_id
        payload_len = ax25_frame.get('payload_len', 0)
        eax_view = ax25_frame.get('eax')
        if eax_view:
            # modulo-128 frame of other stations: 2 control octets, the codec's modulo-8 reading is 1 byte off
            payload_len = eax_view.get('payload_len', payload_len)
        ent.byte_n   += payload_len
        ent.h_byte_n += len(ax25_frame.get('ax25_raw', b'')) - payload_len
        if ax25_frame.get('ctl_flag', '') == 'REJ':
            ent.rej_n += 1
        if not digi:
            # the hints belong to the SENDER of the frame, not to a digi on the way
            self._proto_hints(port_db, ent, ax25_frame, rx_time)
        # Routes
        ent.route = []  # Last Route
        last_digi = ''
        if not digi:
            for via_call, c_bit in ax25_frame.get('via_calls_str_c_bit', []):
                if not c_bit:
                    break
                ent.route.append(via_call)
                last_digi = via_call

        _, max_routes, max_to_calls = self._mh_lim
        if ent.route not in ent.all_routes:
            ent.all_routes.append(list(ent.route))
            if len(ent.all_routes) > max_routes and self._mh_backup_once():
                del ent.all_routes[:len(ent.all_routes) - max_routes]
        # TO Calls
        to_c_str = ax25_frame.get('to_call_str', '')
        route_key = ','.join(ent.route)
        count_path(ent, route_key, rx_time)
        ent.to_calls.setdefault(to_c_str, {})[route_key] = rx_time
        if len(ent.to_calls) > max_to_calls and self._mh_backup_once():
            _trim_to_calls(ent, max_to_calls)
        ent.last_dest = to_c_str
        # Update AXIP Address
        axip_add = ax25_frame.get('axip_add', ('', 0))
        if axip_add[0]:
            if not ent.axip_add[0] or check_ip_add_format(axip_add[0]):
                ent.axip_add = axip_add
        # Get Locator and Distance from User-DB
        db_ent = USER_DB.get_entry(call_str, add_new=True)
        if db_ent:
            ent.locator = str(db_ent.LOC)
            ent.distance = float(db_ent.Distance)

        # station alarm (R41 S2, one reason per frame, per base call over all ports and sources)
        direct = bool(digi) or not ent.route
        dec = self._station_alarm_decide(call_str, 'ax25', port_id, rx_time, ent.distance, direct, is_new,
                                         siblings, unknown=userdb_blank(db_ent))
        if dec is not None:
            self._set_dx_alarm(ent=ent, reason=REASON_STORED.get(dec.reason, dec.reason), unseen_days=dec.days,
                               force=dec.reason == 'list', pattern=dec.pattern)
        if ent in self._short_MH:
            self._short_MH.remove(ent)
        self._short_MH.append(ent)

        if digi:
            USER_DB.set_typ(call_str=digi, add_new=False, typ=CLI_TYP_DIGI)
        elif last_digi:
            self.process_frame(data, last_digi)

    #########################
    # Retention (ROADMAP_CLEANUP 13g)
    # PRIO 162 S2 (DEV-Direwolf skizze P162 1.3): receive quality of Dire Wolf ports per MH entry
    def put_rxq(self, port_id, call, part) -> bool:
        """ A part of RxAggregate.take_days() into the 'rxq' of the MH entry (port_id, call), merged by
            rx_quality.apply_rxq (same run replaces, a new run on the same day adds n-weighted), the last
            mh_cfg parm_rxq_days days kept. Only ports with parm_ext_instance; no entry - nothing (the quality
            invents no station, it goes along next time). At most RXQ_MAX_CALLS entries keep one. Takes the
            MH lock, never raises. True = stored """
        try:
            return self._put_rxq(port_id, call, part)
        except Exception as ex:     # noqa: BLE001 - the autosave of the receive quality never stops the MH
            logger.error(f"MH: receive quality of {str(call)[:12]!r} on port {port_id!r} not stored: {ex!r}")
            return False

    def _put_rxq(self, port_id, call, part) -> bool:
        if type(port_id) is not int or not isinstance(call, str) or not isinstance(part, dict):
            return False
        if not isinstance(part.get('sid'), str) or not part['sid'] or not isinstance(part.get('days'), list):
            return False        # no run mark: apply_rxq would take it as a new run and count the day twice
        if not str(POPT_CFG.get_port_CFG_fm_id(port_id).get('parm_ext_instance') or '').strip():
            return False
        from core.ext_process.rx_quality import apply_rxq, keep_days
        days = keep_days((POPT_CFG.get_CFG_MH() or {}).get('parm_rxq_days'))
        with self._lock:
            ent = self._MH_db.get(port_id, {}).get(call)
            if ent is None:
                return False
            old = getattr(ent, 'rxq', None)
            new = apply_rxq(old if isinstance(old, dict) else None, part, days)
            if not isinstance(new, dict):
                return False
            ent.rxq = new
            if not isinstance(old, dict):
                self._rxq_limit(keep=ent)
        return True

    def _rxq_limit(self, keep=None) -> int:
        """ At most RXQ_MAX_CALLS entries with 'rxq': the ones received longest ago lose it. The caller holds
            self._lock. -> number dropped """
        from core.ext_process.rx_quality import RXQ_MAX_CALLS
        have = [ent for port_db in self._MH_db.values() for ent in port_db.values()
                if isinstance(getattr(ent, 'rxq', None), dict)]
        over = len(have) - RXQ_MAX_CALLS
        if over <= 0:
            return 0

        def ts_of(ent):
            ts = ent.rxq.get('ts')
            return ts if isinstance(ts, (int, float)) and not isinstance(ts, bool) else 0.0
        drop = [ent for ent in sorted(have, key=ts_of) if ent is not keep][:over]
        for ent in drop:
            ent.rxq = None
        logger.info(f"MH: receive quality kept for at most {RXQ_MAX_CALLS} stations, {len(drop)} oldest dropped")
        return len(drop)

    def get_rxq(self, call: str, port_id: int):
        """ a copy of the 'rxq' of an MH entry, None without one """
        with self._lock:
            ent = self._MH_db.get(port_id, {}).get(call)
            rxq = getattr(ent, 'rxq', None) if ent is not None else None
            return copy.deepcopy(rxq) if isinstance(rxq, dict) else None

    def mh_trim_task(self):
        """
        Periodic limit check; the caller holds self._lock (mh_task after the frames).
        Changed limits in mh_cfg are taken over at once and trimmed to without waiting for the interval.
        """
        now = time.monotonic()
        limits = mh_limits(POPT_CFG.get_CFG_MH())
        if limits != self._mh_lim:
            logger.info(f"MH: limits changed to {limits[0]} entries, {limits[1]} routes, "
                        f"{limits[2]} destinations")
            self._mh_lim = limits
            self._mh_trim_next = 0.0
        if now < self._mh_trim_next:
            return 0
        self._mh_trim_next = now + MH_TRIM_EVERY_SEC
        return self.trim_mh()

    def _mh_backup_once(self) -> bool:
        """
        Before the first trim: copy of the MH file as it is on disk (CFG_mh_data_file + MH_BACKUP_SUFFIX),
        made once and never overwritten. True if trimming may go on (backup there or not needed).
        A failed copy blocks trimming and is retried after MH_BACKUP_RETRY_SEC.
        """
        due = self._mh_backup_due
        if not due:
            return True
        now = time.monotonic()
        if now < due:
            return False
        src = CFG_mh_data_file
        dst = src + MH_BACKUP_SUFFIX
        tmp = dst + '.tmp'
        try:
            if not os.path.exists(dst):
                shutil.copy2(src, tmp)
                os.replace(tmp, dst)
                logger.info(f"MH: backup of the MH list before the first trim: {dst}")
        except FileNotFoundError:
            pass                                    # no old file: nothing to keep
        except OSError as e:
            logger.error(f"MH: backup {dst} failed ({e!r}), MH is not trimmed, next try in "
                         f"{MH_BACKUP_RETRY_SEC} s")
            try:
                os.remove(tmp)
            except OSError:
                pass
            self._mh_backup_due = now + MH_BACKUP_RETRY_SEC
            return False
        self._mh_backup_due = 0.0
        return True

    def _mh_trim_protected(self):
        """
        Calls that are never trimmed: own stations (all SSIDs) and calls of the DX alarm list.
        None if the own calls are not readable (config not ready): then no entry may go.
        """
        protected = set(getattr(self, '_dx_alarm_hist', None) or [])
        own = self._own_base_calls()
        if self._own_bases_err:
            return None
        if own:
            for port_db in self._MH_db.values():
                protected.update(c for c in port_db if base_call(c) in own)
        return protected

    def trim_mh(self, max_entries: int = None) -> int:
        """
        Limits the MH to max_entries entries (call per port) over all ports, default from mh_cfg:
        the entries heard longest ago go first.
        Never removed: entries with an AXIP address (get_AXIP_fm_DB_MH reads them when the UserDB has
        none), own stations and calls of the DX alarm list - so the MH can stay above the limit.
        Also limits routes and destinations of every entry (files of older versions).
        Before the first cut the MH file is copied once (_mh_backup_once); without that copy nothing is cut.
        The caller holds self._lock. Returns the number of removed entries.
        """
        lim_entries, max_routes, max_to_calls = self._mh_lim
        if max_entries is None:
            max_entries = lim_entries
        total = 0
        long_ents = []
        for port_db in self._MH_db.values():
            total += len(port_db)
            for ent in port_db.values():
                if len(getattr(ent, 'all_routes', None) or ()) > max_routes or \
                        len(getattr(ent, 'to_calls', None) or ()) > max_to_calls:
                    long_ents.append(ent)
        over = total - max_entries
        if (over <= 0 and not long_ents) or not self._mh_backup_once():
            return 0
        for ent in long_ents:
            if len(getattr(ent, 'all_routes', None) or ()) > max_routes:
                ent.all_routes = list(ent.all_routes[-max_routes:])
            if len(getattr(ent, 'to_calls', None) or ()) > max_to_calls:
                _trim_to_calls(ent, max_to_calls)
        if long_ents:
            logger.info(f"MH: routes/destinations of {len(long_ents)} entries cut to "
                        f"{max_routes}/{max_to_calls}")
        if over <= 0:
            return 0
        protected = self._mh_trim_protected()
        if protected is None:
            logger.warning(f"MH: {total} entries over the limit {max_entries}, not trimmed: own calls unknown")
            return 0
        candidates = []
        for port_id, port_db in self._MH_db.items():
            for call, ent in port_db.items():
                axip = getattr(ent, 'axip_add', None)
                if call in protected or (axip and axip[0]):
                    continue
                candidates.append((_time_key(getattr(ent, 'last_seen', None)), port_id, call))
        candidates.sort(key=lambda c: c[0])
        removed = candidates[:over]
        for _, port_id, call in removed:
            ent = self._MH_db[port_id].pop(call)
            short_mh = getattr(self, '_short_MH', None)
            if short_mh is not None and ent in short_mh:
                short_mh.remove(ent)
        if removed:
            self._ssid_index = None
        # INFO only when something went: protected entries over the limit would log every interval
        (logger.info if removed else logger.debug)(
            f"MH: {total} entries, limit {max_entries}: {len(removed)} heard longest ago removed, "
            f"{total - len(removed)} left ({over - len(removed)} over the limit are protected)")
        return len(removed)

    @staticmethod
    def _is_dama_master(ent, now: datetime) -> bool:
        seen = getattr(ent, 'dama_master_seen', None)
        return bool(seen) and (now - seen).total_seconds() < DAMA_MASTER_KEEP_S

    def _proto_hints(self, port_db: dict, ent, ax25_frame: dict, rx_time: datetime):
        """ EAX/DAMA from the source SSID hints of the codec (conf keys 'eax'/'dama' exist only when the
        reserved bits are '01' / '10'; '00' and '11' give none). DAMA slave: a station that is not a master
        itself sends to a station known as master on this port (P-13: shown as likely from 5 frames). """
        if 'eax' in ax25_frame:
            ent.eax_seen = rx_time
        if ax25_frame.get('dama'):
            ent.dama_master_seen = rx_time
            return
        dest = port_db.get(ax25_frame.get('to_call_str', ''))
        if dest is not None and dest is not ent and self._is_dama_master(dest, rx_time):
            ent.dama_slave_n = int(getattr(ent, 'dama_slave_n', 0) or 0) + 1
            ent.dama_slave_seen = rx_time

    @staticmethod
    def proto_flags(ent, now: datetime = None) -> dict:
        """ EAX/DAMA state of one MH entry for GUI columns/CLI/situation picture:
        eax_seen, dama_master_seen, dama_slave_seen (datetime or None), dama_master (still master:
        master frame within 24 h), dama_slave_likely (>= DAMA_SLAVE_MIN_OBS frames to a master, not master) """
        now = now or datetime.now()
        master = MHList._is_dama_master(ent, now)
        slave_n = int(getattr(ent, 'dama_slave_n', 0) or 0)
        return dict(
            eax_seen=getattr(ent, 'eax_seen', None),
            dama_master_seen=getattr(ent, 'dama_master_seen', None),
            dama_slave_seen=getattr(ent, 'dama_slave_seen', None),
            dama_master=master,
            dama_slave_n=slave_n,
            dama_slave_likely=not master and slave_n >= DAMA_SLAVE_MIN_OBS,
        )

    @staticmethod
    def proto_label(ent, now: datetime = None) -> str:
        """ Short text for the MH column 'EAX/DAMA': 'EAX', 'DAMA-M', 'DAMA-S?' (likely slave), '' """
        f = MHList.proto_flags(ent, now)
        out = []
        if f['eax_seen']:
            out.append('EAX')
        if f['dama_master']:
            out.append('DAMA-M')
        elif f['dama_slave_likely']:
            out.append('DAMA-S?')
        return ' '.join(out)

    def get_proto_flags(self, call_str: str, port_id: int = -1):
        """ proto_flags() of a call (first port that has it if port_id == -1), None if not heard """
        ent = self.mh_get_data_fm_call(call_str, port_id)
        return self.proto_flags(ent) if ent else None

    def heard_calls_by_port(self, since: datetime) -> dict:
        """ {port_id: calls (with SSID) heard at or after `since`}; ports without such a call are left out.
        Same rules as heard_calls_since. Statistics table port_kinds (radio / IP ports). """
        out = {}
        for port_id, port_db in list(self._MH_db.items()):
            calls = {call for call, ent in list(port_db.items())
                     if isinstance(getattr(ent, 'last_seen', None), datetime) and ent.last_seen >= since}
            if calls:
                out[port_id] = calls
        return out

    def heard_calls_in_days(self, start: datetime, end: datetime):
        """ statistics H2: {port_id: calls (with SSID) heard on a local day start <= day < end} for whole days
        (start and end at local midnight), e.g. a past calendar month. None when the day masks cannot answer:
        range not on day borders, or starting before the first whole recorded day or more than HEARD_DAYS
        days ago. Ports without such a call are left out. Stations removed by the MH size limit are missing. """
        since = getattr(self, 'heard_days_since', None)
        if not since or start.time() != datetime.min.time() or end.time() != datetime.min.time():
            return None
        first, last = start.toordinal(), end.toordinal() - 1
        if last < first or first <= since or first <= datetime.now().toordinal() - HEARD_DAYS:
            return None
        out = {}
        for port_id, port_db in list(self._MH_db.items()):
            calls = {call for call, ent in list(port_db.items()) if heard_in_days(ent, first, last)}
            if calls:
                out[port_id] = calls
        return out

    def heard_calls_since(self, since: datetime) -> set:
        """ Calls (with SSID) heard on any port at or after `since` (last heard time). Only the last time is
        kept per station, so this answers 'heard since' - not 'heard within a past range'. Safe from any
        thread (copies). Statistics KPI stations_heard. """
        calls = set()
        for port_db in list(self._MH_db.values()):
            for call, ent in list(port_db.items()):
                seen = getattr(ent, 'last_seen', None)
                if isinstance(seen, datetime) and seen >= since:
                    calls.add(call)
        return calls

    def get_proto_stations(self, kind: str, port_id: int = -1, max_age_s: float = DAMA_MASTER_KEEP_S) -> list:
        """
        Situation picture: stations seen with EAX ('eax'), as DAMA master ('dama_master') or as likely
        DAMA slave ('dama_slave') within max_age_s (None = any age), newest first.
        Rows: dict(call, port_id, last_seen, distance, locator). Snapshot, safe from any thread.
        """
        if kind not in PROTO_KINDS:
            raise ValueError(f'kind {kind}')
        now = datetime.now()
        att = dict(eax='eax_seen', dama_master='dama_master_seen', dama_slave='dama_slave_seen')[kind]
        ports = [port_id] if port_id != -1 else list(self._MH_db.keys())
        rows = []
        for p in ports:
            for call, ent in list(self._MH_db.get(p, {}).items()):
                seen = getattr(ent, att, None)
                if not seen:
                    continue
                if max_age_s is not None and (now - seen).total_seconds() > max_age_s:
                    continue
                if kind == 'dama_slave' and not self.proto_flags(ent, now)['dama_slave_likely']:
                    continue
                rows.append(dict(call=call, port_id=p, last_seen=seen,
                                 distance=getattr(ent, 'distance', -1), locator=getattr(ent, 'locator', '')))
        rows.sort(key=lambda r: r['last_seen'], reverse=True)
        return rows

    #########################
    # Queries
    def get_dualPort_lastRX(self, call: str, port_id: int):
        if not call:
            return None
        ent = self._MH_db.get(port_id, {}).get(call, None)
        if hasattr(ent, 'port'):
            tmp_portID = str(ent.port)
            if '-' not in tmp_portID:
                return None
            try:
                return int(tmp_portID.split('-')[-1])
            except ValueError:
                return None
        return None

    def get_dualPort_firstRX(self, call: str, port_id: int):
        if not call:
            return None
        ent = self._MH_db.get(port_id, {}).get(call, None)
        return getattr(ent, 'first_seen_port', None)

    def mh_get_data_fm_call(self, call_str, port_id=-1):
        if port_id == -1:
            for port_db in list(self._MH_db.values()):
                if call_str in port_db:
                    return port_db[call_str]
            return False
        return self._MH_db.get(port_id, {}).get(call_str, False)

    def output_sort_entr(self, n: int = 0):
        """ For MH in Side Panel """
        ret = list(self._short_MH)
        ret.reverse()
        return ret[:n]

    def _iter_entries(self):
        """ Snapshot of all entries (safe while the tasker adds entries). """
        for port_db in list(self._MH_db.values()):
            yield from list(port_db.values())

    def _init_short_MH(self):
        """ the SHORT_MH_LEN entries heard last, oldest first (equal times: all of them count) """
        ents = sorted(self._iter_entries(), key=lambda e: _time_key(getattr(e, 'last_seen', None)))
        self._short_MH.extend(ents[-SHORT_MH_LEN:])

    def get_mh_db_by_port(self, port: int):
        return self._MH_db.get(port, {})

    def get_sort_mh_entry(self, flag_str: str, reverse: bool):
        """ {key: entry} ordered by flag_str; reverse False = descending (newest first for 'last').
            Numbers sort as numbers (dist, pack, rej, port, axipfail), equal values by call; every entry is kept.
            The keys are only unique labels ('<port>:<call>'). """
        key_fnc = {
            'last': lambda e: _time_key(e.last_seen),
            'first': lambda e: _time_key(e.first_seen),
            'port': lambda e: _sort_num(e.port_id),
            'call': lambda e: str(e.own_call),
            'loc': lambda e: str(e.locator),
            'dist': lambda e: _sort_num(e.distance),
            'pack': lambda e: _sort_num(e.pac_n),
            'rej': lambda e: _sort_num(e.rej_n),
            'proto': lambda e: str(self.proto_label(e)),
            'route': lambda e: str(e.route),
            'axip': lambda e: str(e.axip_add),
            'axipfail': lambda e: _sort_num(e.axip_fail),
        }[flag_str]
        rows = sorted(((key_fnc(ent), str(getattr(ent, 'own_call', ''))), n, ent)
                      for n, ent in enumerate(self._iter_entries()))
        if not reverse:
            rows.reverse()
        out = {}
        for _key, n, ent in rows:
            label = f"{getattr(ent, 'port_id', '')}:{getattr(ent, 'own_call', '')}"
            out[label if label not in out else f'{label}#{n}'] = ent
        return out

    def get_AXIP_fm_DB_MH(self, call_str: str, param_fail=0):
        if not call_str:
            return '', 0
        userdb_axip = USER_DB.get_AXIP(call_str)
        if userdb_axip and userdb_axip[0]:
            return userdb_axip
        for port_db in list(self._MH_db.values()):
            ent = port_db.get(call_str)
            if ent is not None and ent.axip_add[0]:
                return ent.axip_add
        return '', 0

    def mh_ip_failed(self, axip: str, port_id: int):
        for ent in list(self._MH_db.get(port_id, {}).values()):
            if ent.axip_add == axip:
                ent.axip_fail += 1

    def mh_out_beacon(self, max_ent=12):
        tmp = self.get_sort_mh_entry('last', False)
        ret = ''
        n = 0
        c = 0
        dbl = []
        for ent in tmp.values():
            if n == 6:
                n = 0
                ret += '\r'
            call = f"{ent.own_call.split('-')[0]} "
            if call not in dbl:
                dbl.append(call)
                ret += call
                n += 1
                c += 1
            if c >= max_ent:
                return ret
        return ret

    def reset_mainMH(self):
        with self._lock:
            self.dx_alarm_trigger = False
            self._MH_db = {}
            self._ssid_index = None
            self._short_MH.clear()
            self._dx_alarm_hist = []  # For GUI MH
            self.dx_alarm_perma_hist = {}  # CLI DX List
