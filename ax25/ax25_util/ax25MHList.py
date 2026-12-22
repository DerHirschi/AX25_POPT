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
import os
import pickle
import shutil
import threading
import time
from collections import deque
from datetime import datetime

from UserDB.UserDBmain import USER_DB
from cfg.cfg_fnc import cleanup_obj_dict, set_obj_att, set_obj_att_fm_dict, write_file_atomic
from cfg.constant import CFG_mh_data_file, CLI_TYP_DIGI, MAX_PORTS
from cfg.logger_config import logger, LOG_BOOK
from cfg.popt_config import POPT_CFG
from fnc.socket_fnc import check_ip_add_format
from fnc.str_fnc import conv_time_for_sorting, conv_time_for_key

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
# Defaults; the limits are set in mh_cfg (see MH_LIMITS, cfg/schema/mh.py)
MH_MAX_ENTRIES = 500            # entries (call per port) over all ports; the longest unheard go first
MH_MAX_ROUTES_PER_CALL = 20     # all_routes per entry, the oldest go first
MH_MAX_TO_CALLS_PER_CALL = 50   # to_calls per entry, the destination seen longest ago goes first
MH_PATHS_PER_CALL = 8           # path_stats per entry (route audit E1), the path heard longest ago goes first
MH_TRIM_EVERY_SEC = 600         # mh_task checks the limit at most this often (and save_mh_data always)
# mh_cfg key: (default, lowest, highest); values outside are clamped, unreadable ones give the default
MH_LIMITS = (
    ('parm_mh_max_entries',   MH_MAX_ENTRIES,           100, 100000),
    ('parm_mh_max_routes',    MH_MAX_ROUTES_PER_CALL,   5,   1000),
    ('parm_mh_max_to_calls',  MH_MAX_TO_CALLS_PER_CALL, 5,   1000),
)
# Copy of the MH file made once before the first trim (KOORDINATION>CLEANUP-16)
MH_BACKUP_SUFFIX = '.pre_retention'
MH_BACKUP_RETRY_SEC = 600       # a failed copy is retried after this time; nothing is trimmed meanwhile


def mh_limits(mh_cfg) -> tuple:
    """ (max entries, max routes per entry, max destinations per entry) from mh_cfg, within MH_LIMITS """
    ret = []
    for key, default, lowest, highest in MH_LIMITS:
        try:
            value = int((mh_cfg or {}).get(key, default))
        except (TypeError, ValueError, AttributeError):
            value = default
        ret.append(min(max(value, lowest), highest))
    return tuple(ret)


def base_call(call: str) -> str:
    """ 'MD1AAA-7' -> 'MD1AAA' """
    return str(call).split('-', 1)[0].upper()
_MUTABLE_ATTS = ('to_calls', 'route', 'all_routes', 'path_stats')


# upper limits of the whole-number alarm settings (same as cfg/schema/mh.py)
ALARM_INT_MAX = {'parm_distance_alarm': 20000, 'parm_lastseen_alarm': 3650, 'parm_alarm_auto_reset_min': 1440}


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
    _session_start = 0.0
    _downtime_sec = 0.0
    _ssid_index = None
    _own_bases = (0.0, frozenset())
    _own_bases_err = False
    _mh_trim_next = 0.0
    _mh_lim = (MH_MAX_ENTRIES, MH_MAX_ROUTES_PER_CALL, MH_MAX_TO_CALLS_PER_CALL)
    _mh_backup_due = 0.0        # 0.0: no backup needed (made, or no old file), else monotonic() of the next try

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
        except (FileNotFoundError, EOFError):
            logger.warning(f"MH: {CFG_mh_data_file} not found. Creating new MH !")
        except (pickle.UnpicklingError, AttributeError, ImportError) as e:
            logger.error(f"MH: {CFG_mh_data_file} unreadable ({e!r}). Creating new MH !")
            mh_load = {}

        if mh_load:
            if type(list(mh_load.keys())[0]) is int:    # New (each Port own MH)
                logger.info("MH: loading new MH")
                self._load_MH_new(mh_load)
            else:
                # Load old MH List Format VER < '2.101.4'
                logger.info("MH: loading old MH")
                self._load_MH_old(mh_load)
        self._load_MH_update_ent()
        repaired = _repair_shared_containers(self._MH_db)
        if repaired:
            logger.warning(f"MH: {repaired} entries had shared route/destination data (old bug), rebuilt")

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
        # atomic: a failing dump no longer truncates the MH file
        write_file_atomic(CFG_mh_data_file, lambda outp: pickle.dump(tmp_mh, outp, pickle.HIGHEST_PROTOCOL))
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
        # time PoPT was off before this start (last save of the previous run -> start of this one)
        last_alive = mh_cfg.get('last_alive') or 0
        start = getattr(self, '_session_start', time.time())
        self._downtime_sec = max(0.0, start - float(last_alive)) if last_alive else 0.0
        self._dx_notified = 0.0

    # Alarm settings for GUI/CLI (checked, effective at once, saved at once)
    def get_alarm_cfg(self) -> dict:
        return {
            'parm_new_call_alarm': bool(self.parm_new_call_alarm),
            'parm_distance_alarm': int(self.parm_distance_alarm),
            'parm_lastseen_alarm': int(self.parm_lastseen_alarm),
            'parm_alarm_ports': sorted(int(p) for p in self.parm_alarm_ports),
            'parm_alarm_auto_reset_min': int(self.parm_alarm_auto_reset_min),
            'parm_distance_direct_only': bool(self.parm_distance_direct_only),
        }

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
            for key in ('parm_new_call_alarm', 'parm_distance_direct_only'):
                if key in cfg:
                    new[key] = bool(cfg[key])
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
        mh_cfg = POPT_CFG.get_CFG_MH()
        mh_cfg.update(new)
        POPT_CFG.set_CFG_MH(mh_cfg)
        return True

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
        """ Tasker: auto reset n minutes after the last alarm (0 = until reset). """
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

    def _alarm_gap_days(self, rx_time: datetime, prev_seen) -> int:
        """ Days since prev_seen; the time PoPT was off before this start does not count. """
        if not isinstance(prev_seen, datetime):
            return 0
        gap = (rx_time - prev_seen).total_seconds()
        if self._downtime_sec and prev_seen.timestamp() < self._session_start:
            gap -= self._downtime_sec
        return max(0, int(gap // 86400))

    def _dx_alarm_reason(self, port_id, call_str, ent, is_new, siblings, rx_time, direct):
        """ Alarm reason for this frame: 'new' | 'lastseen' | 'dist' | ''.
        Counted per base call (all SSIDs one station); own stations never alarm.
        siblings: (last_seen, distance) of the station's SSIDs before this frame (incl. its own entry). """
        if base_call(call_str) in self._own_base_calls():
            return '', 0
        if is_new and not siblings and self.parm_new_call_alarm:
            return 'new', 0
        prev_seen = max((s for s, _ in siblings if isinstance(s, datetime)), default=None)
        unseen_days = self._alarm_gap_days(rx_time, prev_seen)
        if self.parm_lastseen_alarm and prev_seen is not None and unseen_days >= self.parm_lastseen_alarm:
            return 'lastseen', unseen_days
        # distance <= 0 means unknown: the UserDB creates entries with 0, -1 = no locator
        dist_known_before = any((d or 0) > 0 for _, d in siblings)
        if (self.parm_distance_alarm and not dist_known_before and ent.distance > 0
                and ent.distance >= self.parm_distance_alarm
                and (direct or not self.parm_distance_direct_only)):
            return 'dist', 0
        return '', 0

    def _set_dx_alarm(self, ent, reason='', unseen_days=0):
        """ reason: 'new' | 'lastseen' | 'dist' (stored in the DX history, '' for old callers) """
        port_id = ent.port_id
        if port_id in self.parm_alarm_ports:
            was_on = bool(self.dx_alarm_trigger)
            now = time.time()
            self.dx_alarm_trigger   = True
            self.last_dx_alarm      = now
            # marked calls: no duplicates, newest last, bounded
            if ent.own_call in self._dx_alarm_hist:
                self._dx_alarm_hist.remove(ent.own_call)
            self._dx_alarm_hist.append(ent.own_call)
            del self._dx_alarm_hist[:-DX_HIST_MAX]
            self._add_dx_alarm_hist(ent=ent, reason=reason, unseen_days=unseen_days)
            # flood brake: always when the alarm was off, else at most every DX_NOTIFY_MIN_SEC
            if not was_on or now - getattr(self, '_dx_notified', 0.0) >= DX_NOTIFY_MIN_SEC:
                self._dx_notified = now
                self._port_handler.api.set_dxAlarm()

    def _add_dx_alarm_hist(self, ent, reason='', unseen_days=0):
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
            typ='MHEARD',
        )
        hist_struc['reason'] = str(reason)
        hist_struc['unseen_days'] = int(unseen_days) if reason == 'lastseen' else 0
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

        # DX alarm (one reason per frame): new station | not heard for n days | distant station once
        direct = bool(digi) or not ent.route
        dx_alarm, unseen_days = self._dx_alarm_reason(port_id, call_str, ent, is_new, siblings, rx_time, direct)
        if dx_alarm:
            self._set_dx_alarm(ent=ent, reason=dx_alarm, unseen_days=unseen_days)
        if ent in self._short_MH:
            self._short_MH.remove(ent)
        self._short_MH.append(ent)

        if digi:
            USER_DB.set_typ(call_str=digi, add_new=False, typ=CLI_TYP_DIGI)
        elif last_digi:
            self.process_frame(data, last_digi)

    #########################
    # Retention (ROADMAP_CLEANUP 13g)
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
        temp = {}
        for ent in self._iter_entries():
            time_str = conv_time_for_sorting(ent.last_seen)
            if time_str in temp:
                time_str += '-1'
            temp[time_str] = ent
        for k in sorted(temp.keys(), reverse=True):
            self._short_MH.appendleft(temp[k])
            if len(self._short_MH) == SHORT_MH_LEN:
                break

    def get_mh_db_by_port(self, port: int):
        return self._MH_db.get(port, {})

    def get_sort_mh_entry(self, flag_str: str, reverse: bool):
        key_fnc = {
            'last': lambda e: conv_time_for_sorting(e.last_seen),
            'first': lambda e: conv_time_for_sorting(e.first_seen),
            'port': lambda e: str(e.port_id),
            'call': lambda e: e.own_call,
            'loc': lambda e: e.locator,
            'dist': lambda e: str(e.distance),
            'pack': lambda e: str(e.pac_n),
            'rej': lambda e: str(e.rej_n),
            'proto': lambda e: self.proto_label(e),
            'route': lambda e: str(e.route),
            'axip': lambda e: str(e.axip_add),
            'axipfail': lambda e: str(e.axip_fail),
        }[flag_str]
        temp = {}
        for ent in self._iter_entries():
            key = key_fnc(ent)
            while key in temp:
                key += '1'
            temp[key] = ent
        return {k: temp[k] for k in sorted(temp.keys(), reverse=not reverse)}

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
