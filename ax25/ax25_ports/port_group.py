"""
Port group (before: Dual-Port): several radio ports on ONE channel, used as one port.

Tk-free model, no device and no thread of its own (DEV-AX25/berichte/ANALYSE_DUALPORT.md §2,
user decision N35). The port threads call it; all state is under one lock.

- Copy filter: the same frame from another member within dedup_ms is one frame (§2.4).
- Echo filter: own TX heard back on any member within echo_ms is dropped (§2.4).
- TX lock (N35 F9, fixed, cannot be switched off): at any time only ONE member transmits.
  A member claims the channel for the estimated airtime of its frame; another member may only
  transmit after that time plus a guard. The same member may go on (KISS burst, MaxFrame), but
  not while another member waits: a refused member gets the channel next (nobody is locked out).
  Limit: a TNC with its own CSMA may key later than estimated; RX on any member also sets the
  group's TXD (D0-3), and the guard covers the usual delay. Software cannot see the PTT.
- TX choice (§2.5, D2): station_tx[call] > TX port held per station while the link is busy or
  was active within hold_idle_s > tx_mode ('primary', 'fixed', 'first_rx', 'last_rx' with
  hysteresis, 'best' = member with most first copies in best_window_min, 'distance' = member whose
  distance band dist_km holds the station, else distance_fallback). rx_only never sends.
- Station table: who is heard on which member (first copies, copies, only here), 24 h.
- Timing/health (PLAN_PROTOKOLL P8, remote KISS-TCP TNCs over WLAN): delay of copies and own echoes per
  member, copies/echoes that came AFTER the window (late: they were taken as new frames), a SUGGESTION
  for dedup_ms/echo_ms (never applied by itself), warnings in snapshot()['warn']: member down/silent,
  late copies/echoes. Measuring only: what the filters do does not change. L2 repetitions (T1) are no
  late copies: same bytes again on a member that had them (review R19e P-S1), or later than LATE_MAX_S.
- Config: portgroup_cfg_from_dualport() takes over the old dualPort_cfg; validate_groups()
  checks the rules in the core (only radio ports, one group per port, >= 2 members).
"""
import logging
import threading
import time
from collections import OrderedDict, deque

logger = logging.getLogger(__name__)

PORTGROUP_RADIO_TYPES = ('KISSSER', 'KISSTCP', 'AX25KERNEL', 'AGWPE-TCP', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL')
# not '6PACK' yet (DEV-AX25, B-0218): its frames wait in the driver for the channel access (DCD), the TX lock
# of the group is held from the hand-over for the estimated time only; first the lock until on_tx_done
PORTGROUP_TX_MODES = ('primary', 'fixed', 'first_rx', 'last_rx', 'best', 'distance')
DISTANCE_FALLBACK_MODES = ('last_rx', 'first_rx', 'best', 'primary')
DIST_CACHE_S = 600            # distance per station: locators change seldom, no DB access per frame
DIST_CACHE_MAX = 512

DEDUP_MS_DEFAULT = 1500
DEDUP_MS_MIN = 200
DEDUP_MS_MAX = 5000
ECHO_MS_DEFAULT = 4000
SEEN_MAX = 4096
ECHO_MAX = 1024
TX_GUARD_S = 0.15       # after the estimated end of a TX before another member may key (default)
TX_GUARD_MS_MAX = 2000  # cfg 'tx_guard_ms': the airtime is an estimate (TNC TXD/tail, no persistence/slottime)
# number settings of a group (min, max): normalize_group_cfg and the config schema (cfg/schema/ax25.py)
GROUP_LIMITS = dict(
    dedup_ms=(DEDUP_MS_MIN, DEDUP_MS_MAX),
    echo_ms=(DEDUP_MS_MIN, 60000),         # never below dedup_ms (normalize_group_cfg)
    hold_idle_s=(0, 3600),
    tx_guard_ms=(0, TX_GUARD_MS_MAX),
    best_window_min=(1, 1440),
)
HELD_KEEP_S = 600       # choose_tx entries of stations without TX are dropped after this
HISTORY_H = 48          # hours of member counters kept for the statistics window (D3 'when')
HISTORY_KEYS = ('rx', 'first', 'dup', 'only_here')
HELD_DEAF_S = 30.0      # a link stays on its member while busy - unless that member has not heard the station
#                         this long and another member able to send has (TNC died silently, simulation S5)
HAND_BACK_CHECK_S = 5.0 # stand-in primary: how often it checks whether it can hand back (no links left)

# One group change at a time (port manager, closing ports, hand back). Never taken while holding a
# member's TX lock waits for another member's TX lock: members do not take each other's locks (R17 S-A)
GROUP_CHANGE_LOCK = threading.RLock()
TX_WAIT_KEEP_S = 2.0    # a refused member keeps its turn this long (it asks again every TX round)
# TX lock and the TNC buffer PoPT does not see (level 2 simulation, tests/portgroup_sim.py): a KISS TNC waits
# while it hears a carrier (DCD), so a claimed frame can go on air much later than estimated.
CARRIER_SHIFT_MAX_S = 30.0  # a foreign frame heard during our TX window pushes it back, at most this much
ECHO_KNOWN_S = 600.0        # echoes of a member's TX heard within this time: its frames are expected back
ECHO_WAIT_MAX_S = 8.0       # ... and the lock waits for them at most this long after the estimated end
AIRTIME_MIN_PART = 0.8      # a frame is on air at least this part of its estimate (estimate: +10 %, tail)

STATION_KEEP_S = 24 * 3600    # station table entry without RX expires (B11)
STATION_PRUNE_S = 60
LAST_RX_SWITCH = 2            # last_rx: a member must be first this often in a row to take over
BEST_MIN_FRAMES = 3           # best: fewer first copies in the window -> primary

# P8 timing/health
TIMING_SAMPLES = 200          # delays kept per member (copies, echoes)
TIMING_MIN_SAMPLES = 20       # fewer samples -> no suggestion
LATE_KEEP_S = 15.0            # frames that left a window are remembered this long to spot late copies/echoes
LATE_MAX = 1024
SILENT_S = 900                # member heard nothing this long ...
SILENT_MIN_FRAMES = 20        # ... while the group got this many new frames -> 'silent' (antenna/WLAN dead?)
DEDUP_MARGIN_MS = 200
ECHO_MARGIN_MS = 500
# review R19e P-S1: a member that heard only the T1 repetition of a frame is no late copy
LATE_MAX_S = DEDUP_MS_MAX / 1000      # later than this: a repetition (L2 T1), never a late copy/echo
SUGGEST_DEDUP_MAX_MS = 3000           # suggestion capped (above it: capped=True, look at the link)
SUGGEST_ECHO_MAX_MS = 8000

WARN_DOWN = 'down'            # port reports its TNC link down (set_member_up)
WARN_SILENT = 'silent'
WARN_LATE_COPY = 'late_copy'  # copies after dedup_ms: processed twice
WARN_LATE_ECHO = 'late_echo'  # own frames heard back after echo_ms: processed as received

RX_NEW = 'new'
RX_COPY = 'copy'
RX_ECHO = 'echo'
RX_FOREIGN = 'foreign'     # from a port that is not a member: dropped


def _pct(values, q: float):
    """ q-quantile (0..1) of values, nearest rank; None if empty """
    vals = sorted(values)
    if not vals:
        return None
    return vals[min(int(q * len(vals)), len(vals) - 1)]


def _ceil100(ms: float) -> int:
    return int(-(-float(ms) // 100) * 100)


def _new_timing():
    return dict(copy=deque(maxlen=TIMING_SAMPLES), echo=deque(maxlen=TIMING_SAMPLES), late_copy=0, late_echo=0,
                late_copy_max=0.0, late_echo_max=0.0, repeat=0, last_rx=None, new_at_last_rx=0, up=None,
                down_n=0)


def default_group_cfg() -> dict:
    return dict(
        name='',
        primary=-1,
        members=[],
        rx_only=[],
        tx_mode='primary',
        tx_fixed=-1,
        station_tx={},
        hold_idle_s=10,
        tx_guard_ms=int(TX_GUARD_S * 1000),
        dedup_ms=DEDUP_MS_DEFAULT,
        echo_ms=ECHO_MS_DEFAULT,
        best_window_min=15,
        # tx_mode 'distance' (PLAN_PROTOKOLL P5): {port_id: [min_km, max_km]}, max_km <= 0 = no limit.
        # A station min_km <= d < max_km away goes to that member (first in member order).
        dist_km={},
        distance_fallback='last_rx',    # unknown locator / no band fits (user decision P-10)
    )


def _dist_bands(val) -> dict:
    """ {port_id: (min_km, max_km)} from the config; max_km <= 0 or None = no upper limit """
    out = {}
    for port_id, band in dict(val or {}).items():
        port_id = _int(port_id, -1)
        try:
            lo, hi = band
            lo = max(float(lo or 0), 0.0)
            hi = float(hi) if hi not in (None, '') else 0.0
        except (TypeError, ValueError):
            continue
        if port_id >= 0:
            out[port_id] = (lo, hi if hi > 0 else 0.0)
    return out


def station_distance_km(call: str):
    """
    Distance own locator -> station locator (user DB) in km, None if one of them is unknown or invalid.
    Default resolver of PortGroup for tx_mode 'distance'; PortGroup caches it per station. The
    locators are self-reported, a 4-character locator is +-50 km.
    """
    try:
        from cfg.popt_config import POPT_CFG
        from UserDB.UserDBmain import USER_DB
        from fnc.loc_fnc import locator_distance, locator_to_coordinates, clean_locator
        own = clean_locator(POPT_CFG.get_guiCFG_locator() or '')
        loc = clean_locator(USER_DB.get_locator(call) or '')
        if not own or not loc:
            return None
        # center of a cell is never exactly 0/0: (0, 0) means invalid
        if locator_to_coordinates(own) == (0, 0) or locator_to_coordinates(loc) == (0, 0):
            return None
        return float(locator_distance(own, loc))
    except Exception as ex:     # noqa: the TX choice must never fail on a DB/locator problem
        logger.debug(f"Port group: distance of {call}: {ex}")
    return None


def _int(val, default):
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def normalize_group_cfg(cfg: dict) -> dict:
    """ Defaults for missing keys, types fixed, dedup_ms clamped to 0.2-5 s (N35 F3) """
    new = default_group_cfg()
    new.update(dict(cfg or {}))
    new['primary'] = _int(new['primary'], -1)
    members = []
    for port_id in [new['primary']] + list(new.get('members') or []):
        port_id = _int(port_id, -1)
        if port_id >= 0 and port_id not in members:
            members.append(port_id)
    new['members'] = members
    new['rx_only'] = [p for p in (_int(p, -1) for p in (new.get('rx_only') or [])) if p in members]
    if new['tx_mode'] not in PORTGROUP_TX_MODES:
        new['tx_mode'] = 'primary'
    new['tx_fixed'] = _int(new['tx_fixed'], -1)
    new['station_tx'] = {str(k): _int(v, -1) for k, v in dict(new.get('station_tx') or {}).items()}
    dflt = default_group_cfg()
    for key, (low, high) in GROUP_LIMITS.items():
        new[key] = min(max(_int(new[key], dflt[key]), low), high)
    new['echo_ms'] = max(new['echo_ms'], new['dedup_ms'])
    new['dist_km'] = {p: [lo, hi] for p, (lo, hi) in _dist_bands(new.get('dist_km')).items() if p in members}
    if new['distance_fallback'] not in DISTANCE_FALLBACK_MODES:
        new['distance_fallback'] = 'last_rx'
    return new


def portgroup_cfg_from_dualport(dual_cfg: dict) -> dict:
    """
    Old dualPort_cfg {prim: {primary_port_id, secondary_port_id, tx_primary, auto_tx, auto_tx_mode}}
    -> portGroup_cfg {prim: group cfg} (§2.2). The old key stays in the config file unchanged.
    """
    groups = {}
    for key, old in dict(dual_cfg or {}).items():
        try:
            group = _group_from_dualport(key, old)
        except Exception as ex:
            # a broken old entry: left out, its ports work alone (review R16 S5)
            logger.warning(f"Dual-Port {key!r}: not taken over as port group: {ex!r}")
            continue
        if group:
            groups[group['primary']] = group
    return groups


def _group_from_dualport(key, old: dict):
    old = dict(old or {})
    prim = _int(old.get('primary_port_id', key), -1)
    sec = _int(old.get('secondary_port_id', -1), -1)
    if prim < 0 or sec < 0 or prim == sec:
        return None
    if old.get('auto_tx', False):
        tx_mode = 'last_rx' if _int(old.get('auto_tx_mode', 0), 0) == 1 else 'first_rx'
    elif old.get('tx_primary', True):
        tx_mode = 'primary'
    else:
        tx_mode = 'fixed'
    cfg = default_group_cfg()
    cfg.update(primary=prim, members=[prim, sec], tx_mode=tx_mode, tx_fixed=sec if tx_mode == 'fixed' else -1)
    return normalize_group_cfg(cfg)


def dualport_cfg_from_portgroup(groups: dict) -> dict:
    """
    portGroup_cfg -> the old dualPort_cfg, as far as it can say it (primary + one secondary).
    Written along with portGroup_cfg, so an older PoPT version runs the same groups (downgrade)
    and a group deleted here does not come back from the old key after a downgrade + upgrade.
    """
    old = {}
    for key, cfg in dict(groups or {}).items():
        cfg = normalize_group_cfg(cfg)
        prim = cfg['primary']
        others = [p for p in cfg['members'] if p != prim]
        if prim < 0 or not others:
            continue
        senders = [p for p in others if p not in cfg['rx_only']]
        sec = senders[0] if senders else others[0]
        mode = cfg['tx_mode']
        if mode == 'fixed' and cfg['tx_fixed'] in others:
            sec = cfg['tx_fixed']
        old[prim] = dict(
            primary_port_id=prim,
            secondary_port_id=sec,
            tx_primary=not (mode == 'fixed' and cfg['tx_fixed'] == sec),
            auto_tx=mode in ('first_rx', 'last_rx', 'best', 'distance'),
            auto_tx_mode=0 if mode == 'first_rx' else 1 if mode in ('last_rx', 'best', 'distance') else 0,
        )
    return old


def validate_groups(groups: dict, port_types: dict, warnings: list = None):
    """
    Core check (§2.2). groups: {prim: cfg}; port_types: {port_id: 'KISSTCP', ...} of the ports there
    are (the core: the RUNNING ports). Returns ({configured primary: normalized cfg} of the valid
    groups, [error texts]). Invalid groups are left out: their ports work alone. Order of groups
    decides when a port is in two of them.
    A member that is not there is left out (warning) and the others stay one group with the TX lock
    (review R16 M2); if that is the primary, the first remaining member able to send stands in for it
    (cfg['primary'], cfg['cfg_primary'] keeps the configured one). warnings: list for those texts.
    """
    valid, errors, used = {}, [], set()
    warnings = [] if warnings is None else warnings
    for key in sorted(dict(groups or {}), key=lambda k: _int(k, -1)):
        cfg = normalize_group_cfg(groups[key])
        prim, members = cfg['primary'], cfg['members']
        tag = f"Port group {prim}"
        if prim < 0:
            errors.append(f"Port group {key}: no primary port")
            continue
        if prim in cfg['rx_only']:
            errors.append(f"{tag}: primary port must not be rx only")
            continue
        bad = [p for p in members
               if p in port_types and str(port_types.get(p, '')).upper() not in PORTGROUP_RADIO_TYPES]
        if bad:
            errors.append(f"{tag}: no radio port: {', '.join(str(p) for p in bad)}")
            continue
        missing = [p for p in members if p not in port_types]
        if missing:
            warnings.append(f"{tag}: port {', '.join(str(p) for p in missing)} not running, left out")
            members = [p for p in members if p not in missing]
        senders = [p for p in members if p not in cfg['rx_only']]
        if len(members) < 2 or not senders:
            errors.append(f"{tag}: less than 2 ports")
            continue
        cfg['cfg_primary'] = prim
        if prim not in members:
            warnings.append(f"{tag}: primary port not running, port {senders[0]} stands in")
            prim = senders[0]
        cfg['primary'], cfg['members'] = prim, [prim] + [p for p in members if p != prim]
        cfg['rx_only'] = [p for p in cfg['rx_only'] if p in members]
        twice = [p for p in members if p in used]
        if twice:
            errors.append(f"{tag}: port already in another group: {', '.join(str(p) for p in twice)}")
            continue
        if cfg['tx_mode'] == 'fixed' and (cfg['tx_fixed'] not in members or cfg['tx_fixed'] in cfg['rx_only']):
            cfg['tx_mode'] = 'primary'
        used.update(members)
        valid[cfg['cfg_primary']] = cfg
    return valid, errors


def merge_dualport_edit(groups: dict, dual_cfg: dict) -> dict:
    """ The old Dual-Port window saved dual_cfg (2 ports each): portGroup_cfg from it WITHOUT losing what
    that window can not show (review R16 S6). An entry it shows unchanged keeps its group as it is
    (3+ members, rx_only, station_tx, name, 'best'/'distance', times); a changed one keeps those extras and takes
    the new secondary/TX mode; an entry no longer there is deleted. """
    keys = ('primary_port_id', 'secondary_port_id', 'tx_primary', 'auto_tx', 'auto_tx_mode')
    old_groups = {normalize_group_cfg(c)['primary']: normalize_group_cfg(c) for c in dict(groups or {}).values()}
    shown = dualport_cfg_from_portgroup(old_groups)
    new_groups = portgroup_cfg_from_dualport(dual_cfg)
    result = {}
    for prim, new in new_groups.items():
        old = old_groups.get(prim)
        edit = dict(dual_cfg.get(prim) or next((c for c in dual_cfg.values()
                                                if _int(dict(c or {}).get('primary_port_id'), -1) == prim), {}))
        if old is None:
            result[prim] = new
            continue
        before = shown.get(prim, {})
        if all(before.get(k) == edit.get(k) for k in keys):
            result[prim] = old                          # not touched in the old window
            continue
        merged = dict(old)
        sec_old, sec_new = before.get('secondary_port_id'), new['members'][1]
        members = [p for p in old['members'] if p != sec_old or sec_old == sec_new]
        if sec_new not in members:
            members.append(sec_new)
        if sec_old != sec_new and sec_old in old['members']:
            logger.info(f"Port group {prim}: Dual-Port window replaced port {sec_old} by port {sec_new}")
        mode_shown = new['tx_mode'] == 'last_rx' and old['tx_mode'] in ('best', 'distance')
        merged.update(members=members,
                      tx_mode=old['tx_mode'] if mode_shown else new['tx_mode'],
                      tx_fixed=new['tx_fixed'] if new['tx_mode'] == 'fixed' else old['tx_fixed'])
        result[prim] = normalize_group_cfg(merged)
    return result


def remove_port_from_groups(groups: dict, port_id: int) -> dict:
    """ Port port_id deleted from the config: out of every group; a group with < 2 ports left goes,
    a group that loses its primary gets the next member able to send as primary (review R16 M2). """
    new = {}
    for key, cfg in dict(groups or {}).items():
        cfg = normalize_group_cfg(cfg)
        members = [p for p in cfg['members'] if p != port_id]
        senders = [p for p in members if p not in cfg['rx_only']]
        if len(members) < 2 or not senders:
            continue
        prim = cfg['primary'] if cfg['primary'] in members else senders[0]
        cfg.update(primary=prim, members=[prim] + [p for p in members if p != prim],
                   rx_only=[p for p in cfg['rx_only'] if p in members],
                   station_tx={c: p for c, p in cfg['station_tx'].items() if p != port_id})
        if cfg['tx_fixed'] == port_id:
            cfg['tx_fixed'], cfg['tx_mode'] = -1, 'primary' if cfg['tx_mode'] == 'fixed' else cfg['tx_mode']
        new[prim] = normalize_group_cfg(cfg)
    return new


def estimate_airtime(nbytes: int, baud: int, txd_ms: float = 0.0, tail_ms: float = 0.0) -> float:
    """ Seconds on air for one KISS frame: TXD + bytes (+ ~flags/stuffing 10 %) + tail """
    baud = max(_int(baud, 1200), 1)
    return (float(txd_ms) + float(tail_ms)) / 1000 + (max(int(nbytes), 0) + 4) * 8 * 1.1 / baud


class PortGroup:
    def __init__(self, cfg: dict, clock=time.monotonic, distance_fn=None, wall_clock=time.time):
        # monotonic: a wall clock step back (NTP) would push _air_until far into the future
        # and lock the whole group (review AX25-18). The wall clock only names the history hours.
        self.cfg = normalize_group_cfg(cfg)
        self._wall = wall_clock
        self._history = deque(maxlen=HISTORY_H)     # [hour (epoch // 3600), {port: {rx, first, dup, only_here}}]
        self.primary = self.cfg['primary']
        self.members = list(self.cfg['members'])
        self.rx_only = set(self.cfg['rx_only'])
        self._clock = clock
        self._lock = threading.Lock()
        self._seen = OrderedDict()      # raw -> [t_first, {port_id}]
        self._echo = OrderedDict()      # raw -> estimated end of its TX
        self._waiting = {}              # port_id -> time of its last refused claim
        self._air_port = None           # member that holds the channel
        self._air_until = 0.0
        self._air_start = 0.0           # start of the holder's current TX window
        self._air_shift = 0.0           # how far foreign carriers pushed that window back
        self._tx_raw = OrderedDict()    # raw -> [port_id, wait for its echo until (0.0 = no wait)]
        self._air_win = {}              # holder's current window: raw -> earliest possible end of its TX
        self._echo_heard_t = {}         # port_id -> last time an echo of its TX was heard
        self.counters = {p: dict(rx=0, first=0, dup=0, echo=0, tx=0, tx_wait=0, only_here=0)
                         for p in self.members}
        self._seen_call = {}            # raw -> heard station of a frame in _seen (only_here per station)
        self._stations = {}             # call -> station entry (_new_station)
        self._held = {}                 # call -> [port_id, t_last_tx, reason]
        self._station_prune_t = 0.0
        self.cfg_primary = self.cfg.get('cfg_primary', self.primary)   # key in portGroup_cfg
        # tx_mode 'distance': call -> km or None; called OUTSIDE the lock, cached DIST_CACHE_S
        self._distance_fn = distance_fn if distance_fn is not None else station_distance_km
        self._dist_cache = OrderedDict()    # call -> (km or None, time)
        # P8 timing/health (measuring only)
        self._timing = {p: _new_timing() for p in self.members}
        self._late_seen = OrderedDict()     # raw -> (t_first, {ports}) of frames that left the copy window
        self._late_echo = OrderedDict()     # raw -> estimated end of TX, after the echo window
        # late copy candidates: raw -> (port, delay, ports that had it). Counted when the frame leaves the
        # copy window; a member of those ports hearing the same bytes again meanwhile = a repetition (P-S1)
        self._late_cand = OrderedDict()
        self._new_total = 0                 # new frames of the group (silence check)

    def update_cfg(self, cfg: dict):
        """ New config / other running members for this SAME group object: the TX lock state (who is
        on air until when, who waits), filters and station table stay (review R16 S1: saving the
        settings during a TX must not let another member key at once). """
        cfg = normalize_group_cfg(cfg)
        with self._lock:
            self.cfg = cfg
            self.primary = cfg['primary']
            self.members = list(cfg['members'])
            self.rx_only = set(cfg['rx_only'])
            for p in self.members:
                self.counters.setdefault(p, dict(rx=0, first=0, dup=0, echo=0, tx=0, tx_wait=0, only_here=0))
                self._timing.setdefault(p, _new_timing())
            for p in [p for p in self._waiting if p not in self.members]:
                del self._waiting[p]
            self._held = {c: h for c, h in self._held.items() if h[0] in self.members}
            self.cfg_primary = cfg.get('cfg_primary', self.primary)

    # ---------------------------------------------------------------- RX
    def _prune(self, now: float):
        dedup = self.cfg['dedup_ms'] / 1000
        while self._seen and now - next(iter(self._seen.values()))[0] > dedup:
            raw, (t_first, ports, _c) = self._seen.popitem(last=False)
            self._seen_done(raw, ports)
            self._late_cand_done(raw)
            self._late_seen.pop(raw, None)
            self._late_seen[raw] = (t_first, set(ports))
        echo = self.cfg['echo_ms'] / 1000
        while self._echo and now - next(iter(self._echo.values())) > echo:
            raw, end = self._echo.popitem(last=False)
            self._late_echo.pop(raw, None)
            self._late_echo[raw] = end
        for late in (self._late_seen, self._late_echo):
            while late and (len(late) > LATE_MAX or now - self._late_t(late) > LATE_KEEP_S):
                late.popitem(last=False)

    def _late_cand_done(self, raw: bytes):
        cand = self._late_cand.pop(raw, None)
        if cand is None:
            return
        tm = self._timing.get(cand[0])
        if tm is not None:
            tm['late_copy'] += 1
            tm['late_copy_max'] = max(tm['late_copy_max'], cand[1])

    @staticmethod
    def _late_t(late: OrderedDict) -> float:
        val = next(iter(late.values()))
        return val[0] if isinstance(val, tuple) else val

    def _timing_rx(self, port_id: int, now: float, raw: bytes, result: str, ref: float = None):
        """ P8: delays per member; never changes the result of rx_in() """
        tm = self._timing.get(port_id)
        if tm is None:
            return
        tm['last_rx'] = now
        if result == RX_COPY and ref is not None:
            tm['copy'].append(max(now - ref, 0.0))
            cand = self._late_cand.get(raw)
            if cand is not None and port_id in cand[2]:
                # a member that had the frame hears it again: the sender repeated it (T1), no late copy
                del self._late_cand[raw]
                rep_tm = self._timing.get(cand[0])
                if rep_tm is not None:
                    rep_tm['repeat'] += 1
        elif result == RX_ECHO and ref is not None:
            tm['echo'].append(max(now - ref, 0.0))
        elif result == RX_NEW:
            self._new_total += 1
            echo_end = self._late_echo.pop(raw, None)
            if echo_end is not None:
                if now - echo_end > LATE_MAX_S:
                    tm['repeat'] += 1                   # our own repetition heard back, no late echo
                else:
                    # own frame heard back after echo_ms: it went in as a received frame
                    tm['late_echo'] += 1
                    tm['late_echo_max'] = max(tm['late_echo_max'], now - echo_end)
            else:
                old = self._late_seen.get(raw)
                if old is not None and port_id not in old[1]:
                    # same bytes on ANOTHER member after the copy window: a late copy (processed twice) or
                    # the repetition of the sender heard only here; decided when it leaves the window
                    delay = now - old[0]
                    if delay > LATE_MAX_S:
                        tm['repeat'] += 1
                    else:
                        self._late_cand.pop(raw, None)
                        self._late_cand[raw] = (port_id, delay, frozenset(old[1]))
                        while len(self._late_cand) > LATE_MAX:
                            self._late_cand.popitem(last=False)
                    old[1].add(port_id)
        tm['new_at_last_rx'] = self._new_total

    def _seen_done(self, raw, ports):
        """ a frame left the copy window: was it heard by one member only? """
        call = self._seen_call.pop(raw, '')
        if len(ports) != 1:
            return
        port_id = next(iter(ports))
        cnt = self.counters.get(port_id)
        if cnt is None:
            # member left the group (or counters reset) while the frame was in the window (R17 nit)
            return
        cnt['only_here'] += 1
        self._hist(port_id, 'only_here')
        st = self._stations.get(call)
        if st is not None:
            st['only_here'][port_id] = st['only_here'].get(port_id, 0) + 1

    def _hist(self, port_id: int, key: str):
        """ count key for port_id in the current wall clock hour (lock held) """
        hour = int(self._wall() // 3600)
        if not self._history or self._history[-1][0] != hour:
            self._history.append([hour, {}])
        ports = self._history[-1][1]
        cnt = ports.get(port_id)
        if cnt is None:
            cnt = ports[port_id] = dict.fromkeys(HISTORY_KEYS, 0)
        cnt[key] += 1

    def history(self) -> list:
        """ Member counters per hour, oldest first, at most HISTORY_H hours (hours without frames are
        missing): [dict(hour_ts=start of the hour as epoch seconds, ports={port: {rx, first, dup, only_here}})].
        Kept over reset_counters, gone with a restart or a new group (§2.6, D3 statistics window). """
        with self._lock:
            return [dict(hour_ts=hour * 3600, ports={p: dict(c) for p, c in ports.items()})
                    for hour, ports in self._history]

    @staticmethod
    def _new_station(now):
        return dict(ports={}, first={}, only_here={}, first_port=None, last_port=None, cand=None, cand_n=0,
                    recent=deque(), last_rx=now, heard_t={})

    def _station_rx(self, call: str, port_id: int, now: float, first: bool):
        if not call:
            return
        st = self._stations.get(call)
        if st is None:
            st = self._stations[call] = self._new_station(now)
        st['last_rx'] = now
        st.setdefault('heard_t', {})[port_id] = now
        st['ports'][port_id] = st['ports'].get(port_id, 0) + 1
        if first:
            st['first'][port_id] = st['first'].get(port_id, 0) + 1

    def _station_tx_credit(self, call: str, port_id: int, now: float):
        """ The first member able to SEND that heard a frame of call: base of first_rx/last_rx/best.
        An rx_only member (SDR) that is faster does not take the credit, it can not answer. """
        st = self._stations.get(call)
        if st is None:
            return
        if st['first_port'] is None:
            st['first_port'] = st['last_port'] = port_id
        elif port_id == st['last_port']:
            st['cand'], st['cand_n'] = None, 0
        elif port_id == st['cand']:
            st['cand_n'] += 1
            if st['cand_n'] >= LAST_RX_SWITCH:
                st['last_port'], st['cand'], st['cand_n'] = port_id, None, 0
        else:
            st['cand'], st['cand_n'] = port_id, 1
            if LAST_RX_SWITCH <= 1:
                st['last_port'], st['cand'], st['cand_n'] = port_id, None, 0
        recent = st['recent']
        recent.append((now, port_id))
        window = self.cfg['best_window_min'] * 60
        while recent and now - recent[0][0] > window:
            recent.popleft()

    def _prune_stations(self, now: float):
        if now - self._station_prune_t < STATION_PRUNE_S:
            return
        self._station_prune_t = now
        for call in [c for c, st in self._stations.items() if now - st['last_rx'] > STATION_KEEP_S]:
            del self._stations[call]
            self._held.pop(call, None)

    def rx_in(self, raw: bytes, port_id: int, call: str = '', airtime_s: float = None) -> str:
        """ Member port_id received raw: RX_NEW (process it once), RX_COPY, RX_ECHO or RX_FOREIGN (drop).
        call: the station heard on air (last digi that repeated it, else the sender), for the table.
        airtime_s: estimated air time of raw; a foreign frame then pushes our TX window back (TNC DCD). """
        raw = bytes(raw)
        if port_id not in self.members:
            logger.warning(f"Port group {self.primary}: frame from port {port_id}, not a member - dropped")
            return RX_FOREIGN
        with self._lock:
            now = self._clock()
            self._prune(now)
            self._prune_stations(now)
            cnt = self.counters[port_id]
            cnt['rx'] += 1
            self._hist(port_id, 'rx')
            if raw in self._echo:
                cnt['echo'] += 1
                self._timing_rx(port_id, now, raw, RX_ECHO, self._echo[raw])
                self._echo_heard(raw, now)
                return RX_ECHO
            ent = self._seen.get(raw)
            if ent is not None and port_id not in ent[1]:
                ent[1].add(port_id)
                cnt['dup'] += 1
                self._hist(port_id, 'dup')
                self._timing_rx(port_id, now, raw, RX_COPY, ent[0])
                self._station_rx(call, port_id, now, first=False)
                if not ent[2] and self.can_tx(port_id):
                    ent[2] = True
                    self._station_tx_credit(call, port_id, now)
                    self._carrier_shift(now, airtime_s)     # first member with a TNC that heard it
                return RX_COPY
            # new frame, or a real repeat of the peer on a member that already had it
            old = self._seen.pop(raw, None)
            if old is not None:
                self._seen_done(raw, old[1])
            self._seen[raw] = [now, {port_id}, self.can_tx(port_id)]   # [t_first, ports, TX member credited]
            self._seen_call[raw] = call
            while len(self._seen) > SEEN_MAX:
                old_raw, (_t, ports, _c) = self._seen.popitem(last=False)
                self._seen_done(old_raw, ports)
            cnt['first'] += 1
            self._hist(port_id, 'first')
            self._timing_rx(port_id, now, raw, RX_NEW)
            self._station_rx(call, port_id, now, first=True)
            if self.can_tx(port_id):
                self._station_tx_credit(call, port_id, now)
                self._carrier_shift(now, airtime_s)
            return RX_NEW

    def _carrier_shift(self, now: float, airtime_s):
        """ A foreign frame was on air [now - airtime_s, now]. The TNC of the member holding the channel did
        not send meanwhile (DCD): its TX window and the echo times of its frames move back by the overlap.
        Without this, the lock ended while the frames still sat in the TNC, another member keyed and both
        went on air together after the carrier (simulation S8), and late echoes passed as new frames. """
        if airtime_s is None:
            return
        start = now - max(float(airtime_s), 0.0)
        if self._air_until <= start:
            return
        overlap = min(self._air_until, now) - max(start, self._air_start)
        shift = min(overlap, CARRIER_SHIFT_MAX_S - self._air_shift)
        if shift <= 0:
            return
        self._air_until += shift
        self._air_shift += shift
        for raw, end in self._echo.items():
            if end > start:
                self._echo[raw] = end + shift

    def _echo_heard(self, raw: bytes, now: float):
        """ Our frame raw came back on another member: it is on air now, the members hear each other """
        ent = self._tx_raw.get(raw)
        if ent is None:
            return
        port_id, ent[1] = ent[0], 0.0
        self._echo_heard_t[port_id] = now
        if port_id != self._air_port:
            return
        guard = self.cfg['tx_guard_ms'] / 1000
        earliest = self._air_win.get(raw)
        if earliest is None or now < earliest:
            # the same bytes went out before (L2 repeats RR/I frames byte for byte): this is the echo of
            # the older transmission, the one of this window can not be done yet
            return
        del self._air_win[raw]
        if self._air_win:
            # on air right now, later than estimated (TNC buffer): the rest follows
            self._air_until = max(self._air_until, now + guard)
            return
        # every frame of the window was heard back: the TX is really over (the estimate counts a TXD per
        # frame and may be long); a carrier after this is no reason to move the window
        self._air_until = now + guard
        self._air_start = now
        self._air_shift = 0.0       # a new window, a new budget (before: kept, a long link used it up, R41)

    def _echo_wait(self, now: float) -> bool:
        """ The holder sent frames whose echo is expected and not heard yet (bounded by ECHO_WAIT_MAX_S) """
        waiting = False
        for ent in self._tx_raw.values():
            if ent[1] and ent[0] == self._air_port:
                if now < ent[1]:
                    waiting = True
                else:
                    ent[1] = 0.0
        return waiting

    # ---------------------------------------------------------------- TX lock (F9, fixed)
    def can_tx(self, port_id: int) -> bool:
        return port_id in self.members and port_id not in self.rx_only

    def tx_claim(self, port_id: int, raw: bytes, airtime_s: float) -> bool:
        """
        Ask for the channel before a member sends raw. True: send now, the channel is held for
        airtime_s. False: another member is (estimated) on air, or port_id must not send; the
        caller keeps the frame and asks again later. Never two members on air at the same time.
        A frame behind the holder's own running TX is counted with its full airtime (TXD included): the
        TNC may have keyed down already, and too short an estimate lets another member key.
        """
        raw = bytes(raw)
        with self._lock:
            now = self._clock()         # read under the lock: claims are ordered in time
            if not self.can_tx(port_id):
                return False
            for waiter, since in list(self._waiting.items()):
                if now - since > TX_WAIT_KEEP_S:
                    del self._waiting[waiter]
            others_wait = any(p != port_id for p in self._waiting)
            busy = now < self._air_until or self._echo_wait(now)
            if busy and self._air_port != port_id:
                self._waiting[port_id] = now
                self.counters[port_id]['tx_wait'] += 1
                return False
            if busy and others_wait:
                # the holder must not extend its turn while another member waits
                return False
            if not busy and others_wait and port_id not in self._waiting:
                self._waiting[port_id] = now
                self.counters[port_id]['tx_wait'] += 1
                return False
            airtime_s = max(float(airtime_s), 0.0)
            if busy and now < self._air_until:
                # same member goes on: queued behind its own frames. The carrier shift budget counts from the
                # newest frame in the TNC (before: from the start of the window; a member that kept the channel
                # for minutes used it up and later echoes passed as new frames, R41 simulation S4)
                self._air_until += airtime_s
                self._air_shift = 0.0
            elif busy:
                # same member, its estimate ran out but an echo is still awaited: new key-up, a new window
                # with its own carrier shift budget (before: the budget of the first window went on; on a
                # long busy link it was used up and later echoes passed as new frames, R41 simulation S4)
                self._air_until = now + airtime_s
                self._air_start = now
                self._air_shift = 0.0
            else:
                self._air_until = now + airtime_s + self.cfg['tx_guard_ms'] / 1000
                self._air_port = port_id
                self._air_start = now
                self._air_shift = 0.0
                self._air_win = {}
            self._air_win[raw] = now + airtime_s * AIRTIME_MIN_PART
            self._waiting.pop(port_id, None)
            self.counters[port_id]['tx'] += 1
            # the echo can come until echo_ms after the estimated END of this TX (TNC buffer)
            self._echo.pop(raw, None)
            self._echo[raw] = self._air_until
            while len(self._echo) > ECHO_MAX:
                self._echo.popitem(last=False)
            heard = self._echo_heard_t.get(port_id)
            expect = heard is not None and now - heard < ECHO_KNOWN_S
            self._tx_raw.pop(raw, None)
            self._tx_raw[raw] = [port_id, self._air_until + ECHO_WAIT_MAX_S if expect else 0.0]
            while len(self._tx_raw) > ECHO_MAX:
                self._tx_raw.popitem(last=False)
            return True

    # ---------------------------------------------------------------- TX choice
    def _refresh_distance(self, call: str):
        """ tx_mode 'distance': distance of call into the cache if missing or older than DIST_CACHE_S.
        The resolver (user DB, config) runs OUTSIDE the group lock: other members' RX/TX do not wait. """
        ent = self._dist_cache.get(call)
        if ent is not None and self._clock() - ent[1] < DIST_CACHE_S:
            return
        try:
            km = self._distance_fn(call)
            km = None if km is None else max(float(km), 0.0)
        except Exception as ex:     # noqa: a bad resolver must not stop TX, fallback mode takes over
            logger.debug(f"Port group {self.primary}: distance of {call}: {ex}")
            km = None
        with self._lock:
            self._dist_cache.pop(call, None)
            self._dist_cache[call] = (km, self._clock())
            while len(self._dist_cache) > DIST_CACHE_MAX:
                self._dist_cache.popitem(last=False)

    def _distance_port(self, call: str):
        """ member whose band holds the cached distance of call, or None """
        ent = self._dist_cache.get(call)
        km = ent[0] if ent is not None else None
        if km is None:
            return None
        bands = _dist_bands(self.cfg['dist_km'])
        for port_id in self.members:
            band = bands.get(port_id)
            if band is None or not self.can_tx(port_id):
                continue
            lo, hi = band
            if lo <= km and (not hi or km < hi):
                return port_id
        return None

    def _mode_port(self, call: str):
        cfg, st = self.cfg, self._stations.get(call)
        mode = cfg['tx_mode']
        if mode == 'distance':
            port_id = self._distance_port(call)
            if port_id is not None:
                return port_id, 'distance'
            mode = cfg['distance_fallback']
        if mode == 'fixed':
            return cfg['tx_fixed'], 'fixed'
        if mode in ('first_rx', 'last_rx', 'best') and st is not None:
            if mode == 'first_rx':
                return st['first_port'], 'first_rx'
            if mode == 'last_rx':
                return st['last_port'], 'last_rx'
            counts = {}
            for _t, p in st['recent']:
                if self.can_tx(p):
                    counts[p] = counts.get(p, 0) + 1
            if sum(counts.values()) >= BEST_MIN_FRAMES:
                # most first copies; on a tie the primary, then the lower port id
                best = max(sorted(counts), key=lambda p: (counts[p], p == self.primary))
                return best, 'best'
        return self.primary, 'primary'

    def choose_tx(self, call: str, busy: bool = False):
        """
        (port_id, reason) of the member that sends to call (§2.5). The choice is held per station
        while busy (the link has unacked or queued frames) or until hold_idle_s after its last TX:
        one link never jumps between members in the middle of a transfer (B6).
        reason: 'station' | 'held' | 'fixed' | 'first_rx' | 'last_rx' | 'best' | 'distance' | 'primary'
        tx_mode 'distance': band of the station's distance (cached, resolver outside the lock); unknown
        locator or no band -> distance_fallback. call is the next hop (first digi not yet repeated, else
        the destination, ax25Port), so with digis the distance to the DIGI counts.
        """
        call = str(call or '')
        if call and self.cfg['tx_mode'] == 'distance':
            self._refresh_distance(call)
        with self._lock:
            now = self._clock()
            fixed = self.cfg['station_tx'].get(call)
            if fixed is not None and self.can_tx(fixed):
                self._held[call] = [fixed, now, 'station']
                return fixed, 'station'
            held = self._held.get(call)
            if held is not None and self.can_tx(held[0]) and (busy or now - held[1] < self.cfg['hold_idle_s']) \
                    and not self._held_deaf(call, held[0], now):
                held[1] = now
                return held[0], 'held'
            port_id, reason = self._mode_port(call)
            if not self.can_tx(port_id):
                port_id, reason = self.primary, 'primary'
            if call:
                self._held[call] = [port_id, now, reason]
                if len(self._held) > 64:
                    keep = max(self.cfg['hold_idle_s'], HELD_KEEP_S)
                    self._held = {c: h for c, h in self._held.items() if now - h[1] < keep}
            return port_id, reason

    def _held_deaf(self, call: str, port_id: int, now: float) -> bool:
        """ The held member has not heard call for HELD_DEAF_S, another member able to send has since """
        heard = (self._stations.get(call) or {}).get('heard_t') or {}
        mine = heard.get(port_id)
        if mine is not None and now - mine < HELD_DEAF_S:
            return False
        return any(p != port_id and self.can_tx(p) and t > (mine or 0.0) and now - t < HELD_DEAF_S
                   for p, t in heard.items())

    def air_state(self):
        """ (member on air or None, seconds left) """
        with self._lock:
            now = self._clock()
            if now < self._air_until or self._echo_wait(now):
                return self._air_port, max(self._air_until - now, 0.0)
            return None, 0.0

    # ---------------------------------------------------------------- P8 timing/health
    def set_member_up(self, port_id: int, up: bool):
        """ Hook for the port: its TNC link (KISS-TCP socket, serial device) is up/down. Only shown
        (snapshot warn 'down'); the TX choice already skips ports that do not run. """
        with self._lock:
            tm = self._timing.get(port_id)
            if tm is None:
                return
            if tm['up'] and not up:
                tm['down_n'] += 1
            tm['up'] = bool(up)

    def _member_timing(self, port_id: int, now: float) -> dict:
        tm = self._timing.get(port_id) or _new_timing()
        copy_ms = [d * 1000 for d in tm['copy']]
        med, p95, p5 = _pct(copy_ms, 0.5), _pct(copy_ms, 0.95), _pct(copy_ms, 0.05)
        return dict(
            copy_n=len(copy_ms),
            copy_ms=None if med is None else round(med),
            copy_p95_ms=None if p95 is None else round(p95),
            jitter_ms=None if p95 is None else round(p95 - p5),
            echo_p95_ms=None if not tm['echo'] else round(_pct([d * 1000 for d in tm['echo']], 0.95)),
            late_copy=tm['late_copy'], late_echo=tm['late_echo'], repeat=tm['repeat'],
            last_rx_s=None if tm['last_rx'] is None else max(now - tm['last_rx'], 0.0),
            up=tm['up'], down_n=tm['down_n'],
        )

    def _warnings(self, now: float) -> list:
        out = []
        for p in self.members:
            tm = self._timing.get(p) or _new_timing()
            if tm['up'] is False:
                out.append(dict(port=p, code=WARN_DOWN, value=tm['down_n']))
                continue
            since = self._new_total - tm['new_at_last_rx']
            quiet = now - tm['last_rx'] if tm['last_rx'] is not None else None
            if since >= SILENT_MIN_FRAMES and (quiet is None or quiet >= SILENT_S):
                out.append(dict(port=p, code=WARN_SILENT, value=None if quiet is None else round(quiet)))
            if tm['late_copy']:
                out.append(dict(port=p, code=WARN_LATE_COPY, value=tm['late_copy']))
            if tm['late_echo']:
                out.append(dict(port=p, code=WARN_LATE_ECHO, value=tm['late_echo']))
        return out

    def _suggest(self) -> dict:
        """ dedup_ms/echo_ms from the measured delays: p95 x 1.5 + margin, at least the latest late copy/
        echo + 20 %, in 100 ms steps, dedup within DEDUP_MS_MIN..SUGGEST_DEDUP_MAX_MS, echo >= dedup and
        <= SUGGEST_ECHO_MAX_MS (capped=True: more was needed, a slow link or repetitions). A suggestion only. """
        copies = [d for tm in self._timing.values() for d in tm['copy']]
        echoes = [d for tm in self._timing.values() for d in tm['echo']]
        late_copy = max([tm['late_copy_max'] for tm in self._timing.values()] + [0.0])
        late_echo = max([tm['late_echo_max'] for tm in self._timing.values()] + [0.0])
        cur_dedup, cur_echo = self.cfg['dedup_ms'], self.cfg['echo_ms']
        dedup, capped = None, False
        if len(copies) >= TIMING_MIN_SAMPLES or late_copy:
            need = DEDUP_MS_MIN
            if copies:
                need = max(need, _pct(copies, 0.95) * 1000 * 1.5 + DEDUP_MARGIN_MS)
            if late_copy:
                need = max(need, late_copy * 1000 * 1.2 + DEDUP_MARGIN_MS)
            capped = need > SUGGEST_DEDUP_MAX_MS
            dedup = min(max(_ceil100(need), DEDUP_MS_MIN), SUGGEST_DEDUP_MAX_MS)
        echo = None
        if len(echoes) >= TIMING_MIN_SAMPLES or late_echo:
            need = 0.0
            if echoes:
                need = _pct(echoes, 0.95) * 1000 * 1.5 + ECHO_MARGIN_MS
            if late_echo:
                need = max(need, late_echo * 1000 * 1.2 + ECHO_MARGIN_MS)    # measured from the end of TX too
            capped = capped or need > SUGGEST_ECHO_MAX_MS
            echo = min(_ceil100(need), SUGGEST_ECHO_MAX_MS)
        if echo is not None or dedup is not None:
            echo = max(echo if echo is not None else cur_echo, dedup if dedup is not None else cur_dedup)
        return dict(dedup_ms=dedup, echo_ms=echo, copies=len(copies), echoes=len(echoes), capped=capped,
                    differs=(dedup is not None and dedup != cur_dedup) or (echo is not None and echo != cur_echo))

    def timing(self) -> dict:
        """ P8: per member timing, warnings and the dedup/echo suggestion (GUI status window, CLI) """
        with self._lock:
            now = self._clock()
            self._prune(now)        # candidates of frames whose copy window ended meanwhile
            return dict(members={p: self._member_timing(p, now) for p in self.members},
                        warn=self._warnings(now), suggest=self._suggest())

    # ---------------------------------------------------------------- read
    def snapshot(self) -> dict:
        """ Group state for GUI/CLI/system schema (§2.6), Tk-free and cheap """
        with self._lock:
            now = self._clock()
            air = self._air_port if now < self._air_until else None
            self._prune(now)
            return dict(
                primary=self.primary,
                cfg_primary=self.cfg_primary,     # != primary: a member stands in for a primary not running
                name=self.cfg['name'],
                tx_mode=self.cfg['tx_mode'],
                on_air=air,
                stations=len(self._stations),
                members=[dict(port=p, rx_only=p in self.rx_only, **dict(self.counters.get(p, {})))
                         for p in self.members],
                warn=self._warnings(now),           # P8: [{port, code, value}], codes WARN_*
            )

    def reset_counters(self):
        """ Status window: member counters and station table from zero; TX lock and filters stay """
        with self._lock:
            self.counters = {p: dict(rx=0, first=0, dup=0, echo=0, tx=0, tx_wait=0, only_here=0)
                             for p in self.members}
            self._stations = {}
            self._seen_call = {}
            ups = {p: tm['up'] for p, tm in self._timing.items()}
            self._timing = {p: _new_timing() for p in self.members}
            for p in self.members:
                self._timing[p]['up'] = ups.get(p)
            self._new_total = 0
            self._late_cand.clear()

    def station_rows(self) -> list:
        """ One row per station heard by the group, newest first (§2.6): where it is heard, which
        member sends to it and why """
        with self._lock:
            rows = []
            for call, st in self._stations.items():
                held = self._held.get(call)
                tx_port, reason = (held[0], held[2]) if held else self._mode_port(call)
                if not self.can_tx(tx_port):
                    tx_port, reason = self.primary, 'primary'
                dist = self._dist_cache.get(call)
                now = self._clock()
                rows.append(dict(call=call, ports=dict(st['ports']), first=dict(st['first']),
                                 last_s={p: max(now - t, 0.0) for p, t in st.get('heard_t', {}).items()},
                                 only_here=dict(st['only_here']), first_port=st['first_port'],
                                 last_port=st['last_port'], tx_port=tx_port, tx_reason=reason,
                                 dist_km=dist[0] if dist is not None else None,
                                 age_s=max(self._clock() - st['last_rx'], 0.0)))
            rows.sort(key=lambda r: r['age_s'])
            return rows
