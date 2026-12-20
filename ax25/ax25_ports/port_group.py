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
- Config: portgroup_cfg_from_dualport() takes over the old dualPort_cfg; validate_groups()
  checks the rules in the core (only radio ports, one group per port, >= 2 members).
"""
import logging
import threading
import time
from collections import OrderedDict

logger = logging.getLogger(__name__)

PORTGROUP_RADIO_TYPES = ('KISSSER', 'KISSTCP', 'AX25KERNEL', 'AGWPE-TCP', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL')
PORTGROUP_TX_MODES = ('primary', 'fixed', 'first_rx', 'last_rx', 'best')

DEDUP_MS_DEFAULT = 1500
DEDUP_MS_MIN = 200
DEDUP_MS_MAX = 5000
ECHO_MS_DEFAULT = 4000
SEEN_MAX = 4096
ECHO_MAX = 1024
TX_GUARD_S = 0.15       # after the estimated end of a TX before another member may key
TX_WAIT_KEEP_S = 2.0    # a refused member keeps its turn this long (it asks again every TX round)

RX_NEW = 'new'
RX_COPY = 'copy'
RX_ECHO = 'echo'
RX_FOREIGN = 'foreign'     # from a port that is not a member: dropped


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
        dedup_ms=DEDUP_MS_DEFAULT,
        echo_ms=ECHO_MS_DEFAULT,
        best_window_min=15,
    )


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
    new['dedup_ms'] = min(max(_int(new['dedup_ms'], DEDUP_MS_DEFAULT), DEDUP_MS_MIN), DEDUP_MS_MAX)
    new['echo_ms'] = max(_int(new['echo_ms'], ECHO_MS_DEFAULT), new['dedup_ms'])
    new['hold_idle_s'] = max(_int(new['hold_idle_s'], 10), 0)
    new['best_window_min'] = max(_int(new['best_window_min'], 15), 1)
    return new


def portgroup_cfg_from_dualport(dual_cfg: dict) -> dict:
    """
    Old dualPort_cfg {prim: {primary_port_id, secondary_port_id, tx_primary, auto_tx, auto_tx_mode}}
    -> portGroup_cfg {prim: group cfg} (§2.2). The old key stays in the config file unchanged.
    """
    groups = {}
    for key, old in dict(dual_cfg or {}).items():
        old = dict(old or {})
        prim = _int(old.get('primary_port_id', key), -1)
        sec = _int(old.get('secondary_port_id', -1), -1)
        if prim < 0 or sec < 0 or prim == sec:
            continue
        if old.get('auto_tx', False):
            tx_mode = 'last_rx' if _int(old.get('auto_tx_mode', 0), 0) == 1 else 'first_rx'
        elif old.get('tx_primary', True):
            tx_mode = 'primary'
        else:
            tx_mode = 'fixed'
        cfg = default_group_cfg()
        cfg.update(primary=prim, members=[prim, sec], tx_mode=tx_mode, tx_fixed=sec if tx_mode == 'fixed' else -1)
        groups[prim] = normalize_group_cfg(cfg)
    return groups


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
            auto_tx=mode in ('first_rx', 'last_rx', 'best'),
            auto_tx_mode=0 if mode == 'first_rx' else 1 if mode in ('last_rx', 'best') else 0,
        )
    return old


def validate_groups(groups: dict, port_types: dict):
    """
    Core check (§2.2). groups: {prim: cfg}; port_types: {port_id: 'KISSTCP', ...} of the configured ports.
    Returns ({prim: normalized cfg} of the valid groups, [error texts]). Invalid groups are left out:
    their ports work alone. Order of groups decides when a port is in two of them.
    """
    valid, errors, used = {}, [], set()
    for key in sorted(dict(groups or {}), key=lambda k: _int(k, -1)):
        cfg = normalize_group_cfg(groups[key])
        prim, members = cfg['primary'], cfg['members']
        tag = f"Portgruppe {prim}"
        if len(members) < 2:
            errors.append(f"{tag}: weniger als 2 Ports")
            continue
        if prim in cfg['rx_only']:
            errors.append(f"{tag}: Primärport darf nicht nur empfangen")
            continue
        bad = [p for p in members if str(port_types.get(p, '')).upper() not in PORTGROUP_RADIO_TYPES]
        if bad:
            errors.append(f"{tag}: kein Funkport: {', '.join(str(p) for p in bad)}")
            continue
        twice = [p for p in members if p in used]
        if twice:
            errors.append(f"{tag}: Port schon in einer anderen Gruppe: {', '.join(str(p) for p in twice)}")
            continue
        if cfg['tx_mode'] == 'fixed' and (cfg['tx_fixed'] not in members or cfg['tx_fixed'] in cfg['rx_only']):
            cfg['tx_mode'] = 'primary'
        used.update(members)
        valid[prim] = cfg
    return valid, errors


def estimate_airtime(nbytes: int, baud: int, txd_ms: float = 0.0, tail_ms: float = 0.0) -> float:
    """ Seconds on air for one KISS frame: TXD + bytes (+ ~flags/stuffing 10 %) + tail """
    baud = max(_int(baud, 1200), 1)
    return (float(txd_ms) + float(tail_ms)) / 1000 + (max(int(nbytes), 0) + 4) * 8 * 1.1 / baud


class PortGroup:
    def __init__(self, cfg: dict, clock=time.monotonic):
        # monotonic: a wall clock step back (NTP) would push _air_until far into the future
        # and lock the whole group (review AX25-18)
        self.cfg = normalize_group_cfg(cfg)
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
        self.counters = {p: dict(rx=0, first=0, dup=0, echo=0, tx=0, tx_wait=0) for p in self.members}

    # ---------------------------------------------------------------- RX
    def _prune(self, now: float):
        dedup = self.cfg['dedup_ms'] / 1000
        while self._seen and now - next(iter(self._seen.values()))[0] > dedup:
            self._seen.popitem(last=False)
        echo = self.cfg['echo_ms'] / 1000
        while self._echo and now - next(iter(self._echo.values())) > echo:
            self._echo.popitem(last=False)

    def rx_in(self, raw: bytes, port_id: int) -> str:
        """ Member port_id received raw: RX_NEW (process it once), RX_COPY, RX_ECHO or RX_FOREIGN (drop) """
        raw = bytes(raw)
        if port_id not in self.members:
            logger.warning(f"Portgruppe {self.primary}: Frame von Port {port_id}, der kein Mitglied ist - verworfen")
            return RX_FOREIGN
        with self._lock:
            now = self._clock()
            self._prune(now)
            cnt = self.counters[port_id]
            cnt['rx'] += 1
            if raw in self._echo:
                cnt['echo'] += 1
                return RX_ECHO
            ent = self._seen.get(raw)
            if ent is not None and port_id not in ent[1]:
                ent[1].add(port_id)
                cnt['dup'] += 1
                return RX_COPY
            # new frame, or a real repeat of the peer on a member that already had it
            self._seen.pop(raw, None)
            self._seen[raw] = [now, {port_id}]
            while len(self._seen) > SEEN_MAX:
                self._seen.popitem(last=False)
            cnt['first'] += 1
            return RX_NEW

    # ---------------------------------------------------------------- TX lock (F9, fixed)
    def can_tx(self, port_id: int) -> bool:
        return port_id in self.members and port_id not in self.rx_only

    def tx_claim(self, port_id: int, raw: bytes, airtime_s: float) -> bool:
        """
        Ask for the channel before a member sends raw. True: send now, the channel is held for
        airtime_s. False: another member is (estimated) on air, or port_id must not send; the
        caller keeps the frame and asks again later. Never two members on air at the same time.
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
            busy = now < self._air_until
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
            if busy:
                # same member goes on: queued behind its own frames, no second TXD
                self._air_until += airtime_s
            else:
                self._air_until = now + airtime_s + TX_GUARD_S
                self._air_port = port_id
            self._waiting.pop(port_id, None)
            self.counters[port_id]['tx'] += 1
            # the echo can come until echo_ms after the estimated END of this TX (TNC buffer)
            self._echo.pop(raw, None)
            self._echo[raw] = self._air_until
            while len(self._echo) > ECHO_MAX:
                self._echo.popitem(last=False)
            return True

    def air_state(self):
        """ (member on air or None, seconds left) """
        with self._lock:
            now = self._clock()
            if now < self._air_until:
                return self._air_port, self._air_until - now
            return None, 0.0

    # ---------------------------------------------------------------- read
    def snapshot(self) -> dict:
        with self._lock:
            return dict(
                primary=self.primary,
                name=self.cfg['name'],
                tx_mode=self.cfg['tx_mode'],
                members=[dict(port=p, rx_only=p in self.rx_only, **dict(self.counters.get(p, {})))
                         for p in self.members],
            )
