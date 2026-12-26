"""
Own APRS bulletins (N128, doc/protokolle/aprs_bulletins.md): line check, frame data and the send scheduler.
Pure: no Tk, no DB, no core, no clock of its own (the caller gives `now`, epoch seconds, and `mono`,
time.monotonic()). Python >= 3.8, standard library only.

    parse_id(token)              'BLN3' / '3' / '2CLUB' / 'A' -> (id, group); BlnError with a reason
    addressee(bid, group)        the 9 characters of the APRS addressee ('BLN2CLUB ')
    check_text(text)             3.2: cleaned text or BlnError (never cut)
    sysop_limits(bid) / user_timing(bid, hours)     4.1
    normalize_cfg(cfg)           7.1: (clean dict of the bulletin keys, [problem keys]); bad -> factory
    tx_path(port_path, station_call)                3.3: cleaned path, user lines with '<station>*' first
    BlnScheduler                 4.2: queue per port, 30 s spacing, 30 per rolling hour, no catch-up,
                                 start hold 120 s and spreading over 600 s
"""
import random
import re

TEXT_MAX = 67
GROUP_MAX = 5
SPACING_S = 30                  # per port, sysop and user lines together (N128)
HOUR_CAP = 30                   # bulletin frames per port and rolling hour
START_HOLD_S = 120              # no frame in the first 120 s after the start (or after switching on again)
START_SPREAD_S = 600
START_JITTER_S = 30
INET_PORT_IDS = ('I-NET',)

# 4.1 (minutes): (factory, min, max)
BLN_INTERVAL = (30, 10, 240)
BLN_DURATION = (240, 60, 1440)
ANN_INTERVAL = (60, 30, 1440)
ANN_DURATION = (2880, 60, 5760)
USER_BLN_INTERVAL = 30
USER_BLN_DURATION = 240
USER_ANN_INTERVAL = 60
USER_ANN_DURATION_MAX = 1440

SYSOP_ACTIVE_MAX = 10

_ID_RE = re.compile(r'^(?:BLN)?([0-9A-Z])([A-Z0-9]{0,%d})$' % GROUP_MAX)
_TEXT_FORBIDDEN = set('|~{')
_UMLAUTS = (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('Ä', 'Ae'), ('Ö', 'Oe'), ('Ü', 'Ue'), ('ß', 'ss'))

CFG_DEFAULTS = {
    'aprs_bln_tx_active': False,
    'aprs_bln_tx': [],
    'aprs_bln_user_tx': False,
    'aprs_bln_user_ports': [],
    'aprs_bln_user_allow': [],
    'aprs_bln_user_block': [],
}


class BlnError(ValueError):
    """ a refused input; str(ex) is a short reason without the text (safe for logs and the CLI) """


def parse_id(token) -> tuple:
    """ 'BLN3', '3', 'BLN2CLUB', '2club', 'A' -> (id, group). A group only after a digit id. """
    raw = str(token or '').strip().upper()
    match = _ID_RE.match(raw)
    if not match:
        raise BlnError('invalid id')
    bid, group = match.group(1), match.group(2)
    if group and not bid.isdigit():
        raise BlnError('group only after a digit id')
    if group and not any(ch.isalpha() for ch in group):
        raise BlnError('group needs a letter')      # 'BLN10' is no group bulletin (spec B1)
    if raw.startswith('BLN') and len(raw) == 3:
        raise BlnError('invalid id')
    return bid, group


def addressee(bid: str, group: str = '') -> str:
    """ the 9 characters of the addressee; BlnError (a ValueError) for anything that is no valid id/group """
    bid, group = str(bid or ''), str(group or '')
    if len(bid) != 1 or not re.fullmatch(r'[0-9A-Za-z]', bid) or not re.fullmatch(r'[0-9A-Za-z]{0,%d}' % GROUP_MAX, group):
        raise BlnError('invalid id')
    bid, group = parse_id(bid + group)
    return ('BLN' + bid + group).ljust(9)


def is_announcement(bid: str) -> bool:
    return str(bid).isalpha()


def check_text(text) -> str:
    """ 3.2: umlauts to ASCII, line breaks and tabs to one space, ends stripped; refused (never cut) when
    longer than 67, empty or with a character outside 0x20-0x7E or one of | ~ { """
    out = str(text if text is not None else '')
    for old, new in _UMLAUTS:
        out = out.replace(old, new)
    out = re.sub(r'[\r\n\t]+', ' ', out).strip()
    if not out:
        raise BlnError('empty text')
    if any(not (0x20 <= ord(ch) <= 0x7E) or ch in _TEXT_FORBIDDEN for ch in out):
        raise BlnError('forbidden character')
    if len(out) > TEXT_MAX:
        raise BlnError(f'text longer than {TEXT_MAX}')
    return out


def sysop_limits(bid: str) -> tuple:
    """ ((interval factory, min, max), (duration factory, min, max)) in minutes """
    return (ANN_INTERVAL, ANN_DURATION) if is_announcement(bid) else (BLN_INTERVAL, BLN_DURATION)


def user_timing(bid: str, hours=None) -> tuple:
    """ (interval_min, duration_min) of a user line; hours (1-24) only shortens an announcement """
    if not is_announcement(bid):
        if hours is not None:
            raise BlnError('/H only for announcements')
        return USER_BLN_INTERVAL, USER_BLN_DURATION
    if hours is None:
        return USER_ANN_INTERVAL, USER_ANN_DURATION_MAX
    if isinstance(hours, bool) or not isinstance(hours, int) or not 1 <= hours <= 24:
        raise BlnError('hours 1-24')
    return USER_ANN_INTERVAL, hours * 60


def _in(value, limits) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and limits[1] <= value <= limits[2]


def _port_list(value) -> list:
    """ RF port ids (int); None when the value is no list or holds anything else (I-NET included) """
    if not isinstance(value, (list, tuple)):
        return None
    out = []
    for port in value:
        if isinstance(port, bool) or str(port) in INET_PORT_IDS:
            return None
        try:
            port = int(port)
        except (TypeError, ValueError):
            return None
        if port < 0:
            return None
        if port not in out:
            out.append(port)
    return out


def _call_list(value) -> list:
    if not isinstance(value, (list, tuple)):
        return None
    out = []
    for call in value:
        if not isinstance(call, str) or not re.fullmatch(r'[A-Za-z0-9]{1,6}(-[0-9]{1,2})?', call.strip()):
            return None
        base = call.strip().upper().split('-')[0]
        if base not in out:
            out.append(base)
    return out


def normalize_line(line, strict: bool = False) -> dict:
    """ one sysop line of 'aprs_bln_tx' -> clean dict, or None (bad id or text). 'inet' is dropped (N128).
    Not strict (the stored config, 7.1): a bad interval or lifetime gets its factory value, I-NET and bad ports are
    left out. strict (aprs.bln_tx_set): any of them refuses the line. """
    if not isinstance(line, dict):
        return None
    try:
        bid, group = parse_id(str(line.get('id', '')) + str(line.get('group', '') or ''))
        text = check_text(line.get('text', ''))
    except BlnError:
        return None
    interval_l, duration_l = sysop_limits(bid)
    interval = line.get('interval_min', interval_l[0])
    duration = line.get('duration_min', duration_l[0])
    raw_ports = line.get('ports', [])
    if strict or not isinstance(raw_ports, (list, tuple)):
        ports = _port_list([p for p in raw_ports if str(p) not in INET_PORT_IDS]
                           if isinstance(raw_ports, (list, tuple)) else raw_ports)
    else:       # A4: a bad port drops out alone, the good ones stay
        ports = []
        for port in raw_ports:
            for good in _port_list([port]) or []:
                if good not in ports:
                    ports.append(good)
    if strict and (not _in(interval, interval_l) or not _in(duration, duration_l) or ports is None
                   or (isinstance(raw_ports, (list, tuple)) and len(ports) != len(raw_ports))):
        return None
    out = {'id': bid, 'group': group, 'text': text, 'ports': ports or [],
           'interval_min': interval if _in(interval, interval_l) else interval_l[0],     # 7.1: bad -> factory
           'duration_min': duration if _in(duration, duration_l) else duration_l[0],
           'active': line.get('active', False) is True}
    started = line.get('started')
    if isinstance(started, (int, float)) and not isinstance(started, bool):
        out['started'] = float(started)
    return out


def _reset(line: dict, clean: dict) -> bool:
    """ True if normalize_line set a value back (interval, lifetime) or left a port out; I-NET does not count """
    if any(k in line and line[k] != clean[k] for k in ('interval_min', 'duration_min')):
        return True
    raw = line.get('ports', [])
    raw = [p for p in raw if str(p) not in INET_PORT_IDS] if isinstance(raw, (list, tuple)) else raw
    return _port_list(raw) != clean['ports'] and not (raw == [] and clean['ports'] == [])


def normalize_cfg(cfg) -> tuple:
    """ 7.1 -> (clean dict of the six keys, [keys that were bad and got their factory value]).
    Sysop lines: a bad line is dropped (key 'aprs_bln_tx' named once); 'inet' of an old line is dropped
    without counting as bad (11.1, the caller logs it once). Duplicate ids: the first one stays. """
    cfg = cfg if isinstance(cfg, dict) else {}
    out, bad = {}, []
    for key in ('aprs_bln_tx_active', 'aprs_bln_user_tx'):
        value = cfg.get(key, CFG_DEFAULTS[key])
        out[key] = value if isinstance(value, bool) else CFG_DEFAULTS[key]
        if not isinstance(value, bool):
            bad.append(key)
    ports = _port_list(cfg.get('aprs_bln_user_ports', []))
    out['aprs_bln_user_ports'] = ports if ports is not None else []
    if ports is None:
        bad.append('aprs_bln_user_ports')
    for key in ('aprs_bln_user_allow', 'aprs_bln_user_block'):
        calls = _call_list(cfg.get(key, []))
        out[key] = calls if calls is not None else []
        if calls is None:
            bad.append(key)
    lines, seen, broken = [], set(), False
    raw = cfg.get('aprs_bln_tx', [])
    for line in raw if isinstance(raw, (list, tuple)) else []:
        clean = normalize_line(line)
        if clean is None or (clean['id'], clean['group']) in seen:
            broken = True
            continue
        seen.add((clean['id'], clean['group']))
        lines.append(clean)
        if _reset(line, clean):
            broken = True               # A5: a value of the line got its factory value or a port fell out
    if not isinstance(raw, (list, tuple)) or broken:
        bad.append('aprs_bln_tx')
    active = [ln for ln in lines if ln['active']]
    for line in active[SYSOP_ACTIVE_MAX:]:
        line['active'] = False
    if len(active) > SYSOP_ACTIVE_MAX:
        bad.append('aprs_bln_tx')
    out['aprs_bln_tx'] = lines
    return out, bad


def has_old_inet(cfg) -> bool:
    raw = cfg.get('aprs_bln_tx', []) if isinstance(cfg, dict) else []
    return any(isinstance(ln, dict) and 'inet' in ln for ln in (raw if isinstance(raw, (list, tuple)) else []))


def tx_path(port_path, station_call: str = '') -> list:
    """ 3.3: the port's message path without '*', TCPIP/TCPXX and q-constructs; a user line gets the marked
    station call first (added after the cleaning, which would remove the '*') """
    out = []
    skip = False
    for elm in port_path or []:
        call = str(elm or '').strip().replace('*', '')
        if not call:
            continue
        if skip:
            skip = False
            continue
        if len(call) == 3 and call.startswith('qA'):
            skip = True
            continue
        if call.upper() in ('TCPIP', 'TCPXX'):
            continue
        out.append(call)
    if station_call:
        out = [str(station_call).upper().replace('*', '') + '*'] + out
    return out


def info_field(bid: str, group: str, text: str) -> str:
    """ the APRS info field ':BLN3     :text' (no message number) """
    return f":{addressee(bid, group)}:{text}"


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


def _valid_source(call: str) -> bool:
    base = str(call or '').upper().split('-')[0]
    return bool(re.fullmatch(r'[A-Z0-9]{1,6}', base)) and base != 'NOCALL' and any(c.isdigit() for c in base) \
        and any(c.isalpha() for c in base)


class BulletinScheduler:
    """ the sysop lines of a config on a clock: BulletinScheduler(cfg, send, clock); send(port_id, frame) -> bool.
    cfg keys besides 7.1: ais_call (source), gui_cfg_beacon (off: nothing), remote_lock (stops user lines, Q1).
    .cfg is the live dict (a change counts at the next tick). """

    def __init__(self, cfg, send, clock):
        self.cfg = cfg
        self._send, self._clock = send, clock
        self._sched = BlnScheduler()
        self._lines = {}            # key -> line dict (id, group, text, ports, interval_min, duration_min, started, active)
        self._running = False
        self._mono0 = None
        for line in normalize_cfg(cfg)[0]['aprs_bln_tx']:
            self.add(line, started=line.get('started'), active=line['active'])

    def add(self, line: dict, started=None, active=True):
        item = normalize_line(dict(line, active=active))
        if item is None:
            raise BlnError('invalid line')
        key = ('S', item['id'], item['group'])
        item['started'] = float(started) if started is not None else self._clock()
        self._lines[key] = item
        return key

    def change(self, key, text):
        line = self._lines[key]
        line['text'] = check_text(text)
        self._sched.due_now(key, self._clock())

    def stop(self, key):
        self._lines[key]['active'] = False
        self._sched.forget(key)

    def delete(self, key) -> bool:
        line = self._lines.get(key)
        if line is None or line['active']:
            return False
        del self._lines[key]
        return True

    def lines(self) -> list:
        return [dict(line) for line in self._lines.values()]

    def tick(self):
        now = self._clock()
        mono = now                  # the fake clock of the tests is both; BlnService uses time.monotonic
        cfg = normalize_cfg(self.cfg)[0]
        on = cfg['aprs_bln_tx_active'] and self.cfg.get('gui_cfg_beacon', True) is True
        source = str(self.cfg.get('ais_call', '') or '')
        active = {key: {'ports': [p for p in ln['ports'] if str(p) not in INET_PORT_IDS],
                        'interval_s': ln['interval_min'] * 60, 'until': ln['started'] + ln['duration_min'] * 60}
                  for key, ln in self._lines.items() if ln['active']}
        if not on:
            self._running = False
            return []
        if not self._running:
            self._sched.restart(active, now, mono)
            self._running = True
        sent = []
        for key, port in self._sched.tick(active, now, mono):
            if not _valid_source(source):
                continue
            frame = build_frame(self._lines[key], port, station_call=source,
                                aprs_cfg={'msg_default_path': self.cfg.get('msg_default_path', ['WIDE1-1'])})
            if self._send(port, frame):
                sent.append((key, port))
        return sent


# ---------------------------------------------------------------- core functions of 7.3 (module state, tests)
_core = {'cfg': None, 'state': None}


def set_cfg(cfg):
    """ the config these functions check against (a live dict); the user state starts empty """
    from ax25aprs import aprs_bln_users as users
    _core['cfg'], _core['state'] = cfg, users.new_state()


def log_bln_user(why: str, call: str, bid: str, group: str, **info):
    """ 8: the bulletin log (start/change/stop/delete, and a refusal without the text) """
    _logging.getLogger('APRSBulletins').info(
        f"user {why} · {str(call)[:12]} · BLN{str(bid)[:1]}{str(group)[:5]} · " +
        ' · '.join(f"{k} {str(v)[:67]}" for k, v in sorted(info.items())))


def _core_state():
    from ax25aprs import aprs_bln_users as users
    if _core['state'] is None:
        _core['state'] = users.new_state()
    cfg = _core['cfg'] if isinstance(_core['cfg'], dict) else {}
    return users, cfg, normalize_cfg(cfg)[0], _core['state']


def _conn_proven(conn) -> bool:
    try:
        return conn.call_unproven() is False
    except Exception:       # noqa: BLE001 - unknown: not proven (fail closed)
        return False


def bln_user_start(call, bid, group, text, ports, hours, conn, now=None) -> str:
    """ '' or a reason key (aprs_bln_users.R_*); every check of 6.3 / 6.4 """
    import time as _time
    users, raw, cfg, state = _core_state()
    own = [str(raw.get('ais_call', '') or '')]
    why = users.sender_refusal(call, _conn_proven(conn), cfg, own,
                               locked=raw.get('gui_cfg_beacon', True) is not True or raw.get('remote_lock') is True)
    if not why:
        wanted = cfg['aprs_bln_user_ports'] if ports is None else [p for p in ports if p in cfg['aprs_bln_user_ports']]
        ok_ports = []
        for port in wanted:
            try:
                if conn.user_may_send(port):
                    ok_ports.append(port)
            except Exception:       # noqa: BLE001 - a failing check leaves the port out
                continue
        try:
            status, _line = users.start(state, call, bid, group, text, ok_ports,
                                        str(raw.get('ais_call', '') or ''), _time.time() if now is None else now, hours)
            log_bln_user(status, users.base_call(call), bid, group, text=text)
            return ''
        except BlnError as ex:
            why = str(ex)
    log_bln_user('refused', users.base_call(call), bid, group, reason=why)
    return why


def bln_user_stop(call, bid, group, conn, now=None) -> str:
    import time as _time
    users, _raw, _cfg, state = _core_state()
    if not _conn_proven(conn):
        why = users.R_UNPROVEN
    else:
        try:
            users.stop(state, call, bid, group, _time.time() if now is None else now)
            log_bln_user('stop', users.base_call(call), bid, group)
            return ''
        except BlnError as ex:
            why = str(ex)
    log_bln_user('refused', users.base_call(call), bid, group, reason=why)
    return why


def bln_user_delete(call, bid, group, conn) -> str:
    users, _raw, _cfg, state = _core_state()
    if not _conn_proven(conn):
        why = users.R_UNPROVEN
    else:
        try:
            users.delete(state, call, bid, group)
            log_bln_user('delete', users.base_call(call), bid, group)
            return ''
        except BlnError as ex:
            why = str(ex)
    log_bln_user('refused', users.base_call(call), bid, group, reason=why)
    return why


def bln_user_list(call) -> list:
    users, _raw, _cfg, state = _core_state()
    base = users.base_call(call)
    return [dict(line) for line in state['lines'] if line['call'] == base]
