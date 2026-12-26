"""
Own APRS bulletins (N128, doc/protokolle/aprs_bulletins.md): the send scheduler; the pure rules (parse_id,
addressee, check_text, sysop_limits, user_timing, normalize_line, normalize_cfg, tx_path, info_field and their
constants) live in cfg/schema/aprs_bln.py and are imported here under the same names.
Pure: no Tk, no DB, no core, no clock of its own (the caller gives `now`, epoch seconds, and `mono`,
time.monotonic()). Python >= 3.8.

    BlnScheduler                 4.2: queue per port, 30 s spacing, 30 per rolling hour, no catch-up,
                                 start hold 120 s and spreading over 600 s
"""
import copy
import random

from cfg.schema.aprs_bln import (  # noqa: F401  (N128: the pure rules live there; the names stay here)
    TEXT_MAX, GROUP_MAX, INET_PORT_IDS, BLN_INTERVAL, BLN_DURATION, ANN_INTERVAL, ANN_DURATION, USER_BLN_INTERVAL,
    USER_BLN_DURATION, USER_ANN_INTERVAL, USER_ANN_DURATION_MAX, SYSOP_ACTIVE_MAX, _ID_RE, _TEXT_FORBIDDEN, _UMLAUTS,
    CFG_DEFAULTS, BlnError, parse_id, addressee, is_announcement, check_text, sysop_limits, user_timing, _in,
    _port_list, _call_list, normalize_line, _reset, normalize_cfg, has_old_inet, tx_path, info_field)

SPACING_S = 30                  # per port, sysop and user lines together (N128)
HOUR_CAP = 30                   # bulletin frames per port and rolling hour
START_HOLD_S = 120              # no frame in the first 120 s after the start (or after switching on again)
START_SPREAD_S = 600
START_JITTER_S = 30


class BlnScheduler:
    """ 4.2. Lines are given per call of tick() as {key: {'ports': [int], 'interval_s': int, 'until': epoch}};
    the scheduler keeps only due times and the send history of each port. tick() -> [(key, port)], at most
    one per port and call. Due times are epoch (they survive a clock change); spacing and the hourly cap
    use the monotonic clock, so a clock going back never gives two frames within 30 s on a port. """

    def __init__(self, rng=None):
        self._rng = rng or random.Random()
        self._due = {}              # (key, port) -> epoch
        self._last = {}             # port -> mono of the last frame
        self._hist = {}             # port -> [mono, ...] of the rolling hour
        self._hold_until = None     # mono; None = not started yet

    def restart(self, lines: dict, now: float, mono: float):
        """ after the start of PoPT or switching on again: hold 120 s, then spread the first frames """
        self._hold_until = mono + START_HOLD_S
        self._due = {}
        self.spread(lines, now)

    def spread(self, lines: dict, now: float):
        """ these lines only (A6: user lines after the remote lock or user TX off): first frame not before
        120 s, then spread as after a start; the due times of all other lines stay """
        per_port = {}
        for key in sorted(lines, key=str):
            for port in lines[key].get('ports', []):
                per_port.setdefault(port, []).append(key)
        for port, keys in per_port.items():
            n = len(keys)
            for k, key in enumerate(keys):
                span = min(START_SPREAD_S, int(lines[key].get('interval_s', START_SPREAD_S)))
                self._due[(key, port)] = (now + START_HOLD_S + k * (span / n)
                                          + self._rng.uniform(0, START_JITTER_S))

    def due_now(self, key, now: float):
        """ a new or changed line: its next frame is due at once (still subject to spacing and cap) """
        for (k, port) in list(self._due):
            if k == key:
                self._due[(k, port)] = now

    def forget(self, key):
        for item in [item for item in self._due if item[0] == key]:
            del self._due[item]

    def due_of(self, key, port):
        return self._due.get((key, port))

    def first_at(self, now: float, mono: float) -> float:
        """ epoch from which a new or changed line may send its first frame (6.2, A10): at once, or after the start
        hold that runs or that the first tick starts; spacing and the hourly cap can add a little """
        if self._hold_until is None:
            return now + START_HOLD_S
        return now + max(0.0, self._hold_until - mono)

    def _free(self, port, mono) -> bool:
        last = self._last.get(port)
        if last is not None and not mono - last >= SPACING_S:     # also when a fake clock goes back
            return False
        hist = [t for t in self._hist.get(port, []) if mono - t < 3600]
        self._hist[port] = hist
        return len(hist) < HOUR_CAP

    def tick(self, lines: dict, now: float, mono: float) -> list:
        if self._hold_until is None:
            self.restart(lines, now, mono)
        for key, line in lines.items():
            for port in line.get('ports', []):
                self._due.setdefault((key, port), now)      # a line new since the start: due at once
        for item in [item for item in self._due if item[0] not in lines
                     or item[1] not in lines[item[0]].get('ports', [])]:
            del self._due[item]
        if mono < self._hold_until:
            return []
        out = []
        ports = sorted({port for (_key, port) in self._due}, key=str)
        for port in ports:
            ready = sorted(((due, str(key), key) for (key, p), due in self._due.items()
                            if p == port and due <= now and now < lines[key].get('until', 0)),
                           key=lambda x: (x[0], x[1]))
            if not ready or not self._free(port, mono):
                continue
            _due, _s, key = ready[0]
            out.append((key, port))
            self._last[port] = mono
            self._hist.setdefault(port, []).append(mono)
            self._due[(key, port)] = now + int(lines[key].get('interval_s', 1800))   # no catch-up
        return out


# ================================================================ the names of the spec tests (DEV-Testwache)
# tests/test_proto_aprs_bulletins.py uses these through its adapter. They are thin: the rules live above and in
# aprs_bln_users; the running station uses ax25aprs/aprs_bln_core.BlnService, which calls the same rules.
import logging as _logging

_log = _logging.getLogger('PoPT')
APRS_SW_ID = 'APZPOP'


def normalize(cfg) -> dict:
    """ 7.1: a copy of cfg with the bulletin keys checked; bad values get their factory value, one warning line that
    names the keys, never a text """
    clean, bad = normalize_cfg(cfg)
    if bad:
        _log.warning(f"APRS-BLN: bad bulletin settings {sorted(set(bad))}, factory values used")
    if has_old_inet(cfg):
        _log.info("APRS-BLN: 'inet' of old bulletin lines dropped, bulletins never go over APRS-IS (N128)")
    out = dict(cfg) if isinstance(cfg, dict) else {}
    out.update(clean)
    return out


def build_frame(line: dict, port_id, station_call: str = '', aprs_cfg=None) -> dict:
    """ 3.3 -> {'src', 'dest', 'path', 'info'}. A line with 'call' is a user line: source = its base call (never a
    source given in the line), path = '<station>*' + the cleaned path. aprs_cfg: {'msg_default_path': [..]} or
    None (the port's message path from the config) """
    bid, group = parse_id(str(line.get('id', '')) + str(line.get('group', '') or ''))
    text = check_text(line.get('text', ''))
    if isinstance(aprs_cfg, dict) and 'msg_default_path' in aprs_cfg:
        port_path = list(aprs_cfg.get('msg_default_path') or [])
    else:
        from ax25aprs.aprs_msg_store import msg_default_path      # late: config access only when sending
        port_path = msg_default_path(port_id, aprs_cfg)
    user_call = str(line.get('call', '') or '').strip().upper().split('-')[0]
    if user_call:
        return {'src': user_call, 'dest': APRS_SW_ID, 'path': tx_path(port_path, station_call),
                'info': info_field(bid, group, text)}
    return {'src': str(station_call or '').upper(), 'dest': APRS_SW_ID, 'path': tx_path(port_path),
            'info': info_field(bid, group, text)}


# ---------------------------------------------------------------- spec-test shims (A7)
# ONLY for tests/test_proto_aprs_bulletins.py (DEV-Testwache): the program never calls BulletinScheduler, set_cfg
# or bln_user_*; tests/test_aprs_bln_tx.TestShimsNotUsedA7 guards that. They are thin hulls around
# aprs_bln_core.BlnService with the config as a plain dict, so the spec tests run the rules of the station.
# After the RC they move to tests/ (Ideenliste).

class _DictCfg:
    """ the config object BlnService reads, over a live dict (the 7.1 keys, ais_call, gui_cfg_beacon) """
    def __init__(self, data):
        self.data = data

    def get_CFG_aprs_ais(self):
        return self.data

    def set_CFG_aprs_ais(self, data):
        if data is not self.data:
            self.data.clear()
            self.data.update(data)

    def get_stat_CFG_keys(self):
        return []

    def get_guiPARM_main_param_by_key(self, key):
        return self.data.get(key, True) is True if key == 'gui_cfg_beacon' else None


class _ShimStation:
    """ the station of BlnService: RF ports = the ports named in the config; a frame goes to send(port, frame) """
    def __init__(self, cfg, send):
        self._cfg, self._send = cfg, send
        self.sent = []
        self._port_handler = self

    def get_all_ports(self):
        ports = set(p for p in self._cfg.get('aprs_bln_user_ports', []) or [] if isinstance(p, int))
        for line in self._cfg.get('aprs_bln_tx', []) or []:
            if isinstance(line, dict) and isinstance(line.get('ports'), (list, tuple)):
                ports |= {p for p in line['ports'] if isinstance(p, int) and not isinstance(p, bool)}
        return ports

    def send_APRS_as_UI(self, pack):
        frame = {'src': pack['from'], 'dest': pack['to'], 'path': list(pack['path']),
                 'info': pack['raw_message_text']}
        ok = bool(self._send(pack['tx_port'], frame)) if self._send else True
        if ok:
            self.sent.append((pack, frame))
        return ok


def _shim_service(cfg: dict, send, clock):
    from ax25aprs.aprs_bln_core import BlnService, STATE_KEY
    store = {}
    station = _ShimStation(cfg, send)
    svc = BlnService(station, clock=clock, mono=clock, cfg_obj=_DictCfg(cfg),
                     locked=lambda: cfg.get('remote_lock') is True,
                     runtime=(lambda key, default=None: copy.deepcopy(store.get(key, default)),
                              lambda **kv: store.update(copy.deepcopy(kv)) or True),
                     path_of=lambda port, aprs_cfg=None: list(cfg.get('msg_default_path', ['WIDE1-1'])))
    return svc, station, store, STATE_KEY


class BulletinScheduler:
    """ spec-test shim (see above): BulletinScheduler(cfg, send, clock); send(port_id, frame) -> bool.
    cfg keys besides 7.1: ais_call (source), gui_cfg_beacon (off: nothing), remote_lock (stops user lines, Q1).
    .cfg is the live dict (a change counts at the next tick). """

    def __init__(self, cfg, send, clock):
        self.cfg = cfg
        self._clock = clock
        self._svc, self._station, store, key = _shim_service(cfg, send, clock)
        sysop = {}
        for line in normalize_cfg(cfg)[0]['aprs_bln_tx']:
            if line['active'] and 'started' in line:
                sysop[f"{line['id']}|{line['group']}"] = {'started': line['started'], 'text': line['text']}
        store[key] = {'lines': [], 'counters': {}, 'sysop': sysop}

    def _state(self):
        self._svc._load()
        return self._svc._state.setdefault('sysop', {})

    def add(self, line: dict, started=None, active=True):
        item = normalize_line(dict(line, active=active))
        if item is None:
            raise BlnError('invalid line')
        item.pop('started', None)

        def change(lines):
            return [ln for ln in lines if (ln['id'], ln['group']) != (item['id'], item['group'])] + [item]
        self._svc._write_sysop(change)
        if active:
            self._state()[f"{item['id']}|{item['group']}"] = {
                'started': float(started) if started is not None else self._clock(), 'text': item['text']}
        return 'S', item['id'], item['group']

    def change(self, key, text):
        text = check_text(text)

        def change(lines):
            for ln in lines:
                if (ln['id'], ln['group']) == key[1:]:
                    ln['text'] = text
            return lines
        self._svc._write_sysop(change)

    def stop(self, key):
        self._svc.sysop_line_active(key[1] + key[2], False)

    def delete(self, key) -> bool:
        try:
            self._svc.sysop_line_delete(key[1] + key[2])
        except BlnError:
            return False
        return True

    def lines(self) -> list:
        sysop = self._state()
        out = []
        for line in normalize_cfg(self.cfg)[0]['aprs_bln_tx']:
            entry = sysop.get(f"{line['id']}|{line['group']}")
            if entry is not None:
                line['started'] = entry['started']
            out.append(line)
        return out

    def tick(self):
        """ -> [(key, port)] sent in this tick """
        start = len(self._station.sent)
        self._svc.task()
        out = []
        for pack, _frame in self._station.sent[start:]:
            bid, group = pack['raw_message_text'][4], pack['raw_message_text'][5:10].strip()
            key = ('U', pack['from'], bid, group) if pack['digi'] else ('S', bid, group)
            out.append((key, pack['tx_port']))
        return out


# ---------------------------------------------------------------- core functions of 7.3 (spec-test shims)
_core = {'cfg': None, 'svc': None, 'now': None}


def set_cfg(cfg):
    """ the config these functions check against (a live dict); the user state starts empty """
    import time as _time
    _core['cfg'] = cfg
    _core['svc'] = _shim_service(cfg, None, lambda: _core['now'] if _core['now'] is not None else _time.time())[0]


def log_bln_user(why: str, call: str, bid: str, group: str, **info):
    """ 8: the bulletin log (start/change/stop/delete, and a refusal without the text) """
    _logging.getLogger('APRSBulletins').info(
        f"user {why} · {str(call)[:12]} · BLN{str(bid)[:1]}{str(group)[:5]} · " +
        ' · '.join(f"{k} {str(v)[:67]}" for k, v in sorted(info.items())))


def _svc():
    if _core['svc'] is None:
        set_cfg({})
    return _core['svc']


def _conn_proven(conn) -> bool:
    try:
        return conn.call_unproven() is False
    except Exception:       # noqa: BLE001 - unknown: not proven (fail closed)
        return False


def _with_now(now, fn, action, call, bid, group) -> str:
    """ run fn at 'now'; '' or the reason; the log hook of the spec tests (B19) gets each action, never a text """
    from ax25aprs.aprs_bln_users import base_call
    _core['now'] = now
    try:
        fn()
        log_bln_user(action, base_call(call), bid, group)
        return ''
    except BlnError as ex:
        log_bln_user('refused', base_call(call), bid, group, reason=str(ex))
        return str(ex)
    finally:
        _core['now'] = None


def bln_user_start(call, bid, group, text, ports, hours, conn, now=None) -> str:
    """ '' or a reason key (aprs_bln_users.R_*); every check of 6.3 / 6.4, in BlnService """
    svc = _svc()

    def ports_ok(port):
        return (ports is None or port in ports) and conn.user_may_send(port) is True
    via = str(_core['cfg'].get('ais_call', '') or '')
    return _with_now(now, lambda: svc.user_start(call, bid, group, text, _conn_proven(conn), ports_ok, via, hours),
                     'start', call, bid, group)


def bln_user_stop(call, bid, group, conn, now=None) -> str:
    svc = _svc()
    return _with_now(now, lambda: svc.user_stop(call, bid, group, _conn_proven(conn)), 'stop', call, bid, group)


def bln_user_delete(call, bid, group, conn) -> str:
    svc = _svc()
    return _with_now(None, lambda: svc.user_delete(call, bid, group, _conn_proven(conn)), 'delete', call, bid,
                     group)


def bln_user_list(call) -> list:
    return _svc().user_list(call)
