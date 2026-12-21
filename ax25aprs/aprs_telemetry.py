"""
APRS telemetry, receive only (PRIO 37 T1, SKIZZE_APRS_TELEMETRIE §3.1). Core, no tkinter.

- report 'T#sss,a1,a2,a3,a4,a5,bbbbbbbb[comment]' (APRS 1.0.1 ch. 13): sequence = 3 characters or 'MIC'
  (comma after MIC optional), five analog values (spec: 000-255; values with a decimal point are taken as
  they are), eight bits; short lists are accepted, missing values are None
- definitions PARM/UNIT/EQNS/BITS are messages addressed to the telemetry station (aprslib gives
  tPARM, tUNIT, tEQNS, tBITS + title); a list may stop at any field
- value = a*v^2 + b*v + c (without EQNS: the raw value); a bit is 'active' when it equals its bit sense
- store: in memory only (user decision Q1), per station the newest reports, limits from aprs_ais
  (Q2: 'aprs_telem_max_reports' 500, 'aprs_telem_max_stations' 300); the small definitions are kept in
  the APRS runtime store so they survive a restart (stations send them only every few hours)
"""
import math
import re
import threading
import time
from collections import OrderedDict, deque

ANALOG_N = 5
BITS_N = 8
MAX_REPORTS_DEFAULT = 500
MAX_STATIONS_DEFAULT = 300
# T4: ranges offered in the APRS settings (memory: reports x stations x ~200 bytes at most ~40 MB)
REPORTS_RANGE = (10, 5000)
STATIONS_RANGE = (10, 2000)


def telem_limits(aprs_cfg=None):
    """ (reports per station, stations); at least 1 each """
    if aprs_cfg is None:
        from cfg.popt_config import POPT_CFG
        aprs_cfg = POPT_CFG.get_CFG_aprs_ais()
    out = []
    for key, default in (('aprs_telem_max_reports', MAX_REPORTS_DEFAULT),
                         ('aprs_telem_max_stations', MAX_STATIONS_DEFAULT)):
        try:
            out.append(max(1, int(aprs_cfg.get(key, default))))
        except (AttributeError, TypeError, ValueError):
            out.append(default)
    return tuple(out)


def limits_from_text(reports, stations):
    """ T4 (settings window): typed values -> ({'aprs_telem_max_reports': n, 'aprs_telem_max_stations': n},
    [keys out of range or not a number]); values outside the range are clamped, not refused """
    out, bad = {}, []
    for key, text, (lo, hi), default in (('aprs_telem_max_reports', reports, REPORTS_RANGE, MAX_REPORTS_DEFAULT),
                                         ('aprs_telem_max_stations', stations, STATIONS_RANGE,
                                          MAX_STATIONS_DEFAULT)):
        try:
            value = int(str(text).strip())
        except (TypeError, ValueError):
            out[key] = default
            bad.append(key)
            continue
        if not lo <= value <= hi:
            bad.append(key)
        out[key] = min(hi, max(lo, value))
    return out, bad


def _number(text):
    try:
        value = float(str(text).strip())
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def parse_report(body):
    """ 'T#005,199,000,255,073,123,01101001' -> {'seq', 'analog' [5], 'bits' '', 'comment'}; None: no report """
    body = str(body or '')
    if not body.startswith('T#'):
        return None
    rest = body[2:]
    if rest[:3].upper() == 'MIC':
        seq, rest = 'MIC', rest[3:]
        if rest.startswith(','):
            rest = rest[1:]
    else:
        seq, sep, rest = rest.partition(',')
        seq = seq.strip()
        if not sep or not seq or len(seq) > 5:
            return None
    fields = rest.split(',')
    analog = [_number(f) for f in fields[:ANALOG_N]]
    analog += [None] * (ANALOG_N - len(analog))
    bits, comment = '', ''
    if len(fields) > ANALOG_N:
        tail = ','.join(fields[ANALOG_N:]).strip()
        digits = len(tail) - len(tail.lstrip('01'))
        bits = tail[:min(digits, BITS_N)]
        comment = tail[len(bits):].strip()
    if all(v is None for v in analog) and not bits:
        return None
    return {'seq': seq, 'analog': analog, 'bits': bits, 'comment': comment}


# Base91 telemetry in the comment of a position (APRS 1.1): |ss11223344556677| - 2 characters per value,
# sequence first, then 1..5 analog values (0..8280), optionally an 8-bit field as 7th pair
_BASE91_TELEM = re.compile(r'\|((?:[!-{]{2}){2,7})\|')


def _base91(pair: str) -> int:
    return (ord(pair[0]) - 33) * 91 + (ord(pair[1]) - 33)


def parse_base91(info):
    """ info field (or comment) with '|ss1122…|' -> report like parse_report; None: none in it.
    Only the values that were sent: aprslib fills missing ones with 0 and always gives 8 bits. """
    match = _BASE91_TELEM.search(str(info or ''))
    if not match:
        return None
    text = match.group(1)
    pairs = [_base91(text[i:i + 2]) for i in range(0, len(text), 2)]
    analog = [float(v) for v in pairs[1:1 + ANALOG_N]]
    analog += [None] * (ANALOG_N - len(analog))
    bits = ''
    if len(pairs) == 2 + ANALOG_N:
        bits = format(pairs[-1] & 0xFF, '08b')[::-1]         # bit 1 = least significant (as aprslib)
    return {'seq': str(pairs[0]), 'analog': analog, 'bits': bits, 'comment': '', 'base91': True}


def new_definition():
    return {'names': [''] * (ANALOG_N + BITS_N), 'units': [''] * (ANALOG_N + BITS_N),
            'eqns': [[0.0, 1.0, 0.0] for _ in range(ANALOG_N)], 'bit_sense': '1' * BITS_N, 'title': '',
            'time': 0.0}


def _fill(target: list, values):
    for idx, value in enumerate(list(values or [])[:len(target)]):
        target[idx] = str(value or '').strip()


def update_definition(defn: dict, pack: dict, now: float = None) -> dict:
    """ New definition dict from defn + one PARM/UNIT/EQNS/BITS message (aprslib keys); defn is not changed """
    out = {key: (list(val) if isinstance(val, list) else val) for key, val in (defn or new_definition()).items()}
    out['eqns'] = [list(eq) for eq in out['eqns']]
    if 'tPARM' in pack:
        _fill(out['names'], pack['tPARM'])
    if 'tUNIT' in pack:
        _fill(out['units'], pack['tUNIT'])
    if 'tEQNS' in pack:
        for idx, coeffs in enumerate(list(pack['tEQNS'] or [])[:ANALOG_N]):
            nums = [_number(c) for c in list(coeffs or [])[:3]]
            if len(nums) == 3 and None not in nums:
                out['eqns'][idx] = nums
    if 'tBITS' in pack:
        sense = ''.join(c for c in str(pack['tBITS'] or '') if c in '01')[:BITS_N]
        out['bit_sense'] = sense + '1' * (BITS_N - len(sense))
        out['title'] = str(pack.get('title', '') or '').strip()
    out['time'] = time.time() if now is None else now
    return out


def apply_definition(defn: dict, report: dict) -> dict:
    """ -> {'analog': [(name, value, unit, raw)] x5, 'bits': [(name, bit '0'/'1'/'', active, label)] x8} """
    defn = defn or new_definition()
    analog = []
    for idx in range(ANALOG_N):
        raw = report['analog'][idx] if idx < len(report.get('analog', [])) else None
        a, b, c = defn['eqns'][idx]
        value = None if raw is None else round(a * raw * raw + b * raw + c, 6)
        analog.append((defn['names'][idx] or f'A{idx + 1}', value, defn['units'][idx], raw))
    bits = []
    for idx in range(BITS_N):
        bit = report.get('bits', '')[idx:idx + 1]
        name = defn['names'][ANALOG_N + idx] or f'B{idx + 1}'
        active = bool(bit) and bit == defn['bit_sense'][idx]
        bits.append((name, bit, active, defn['units'][ANALOG_N + idx]))
    return {'analog': analog, 'bits': bits}


class TelemetryStore:
    """ Thread safe (RX threads of ports and APRS-IS, GUI reads copies) """

    def __init__(self, limits=None, clock=time.time):
        self._lock = threading.Lock()
        self._clock = clock
        self._max_reports, self._max_stations = limits or telem_limits()
        self._stations = OrderedDict()         # call -> {'reports': deque, 'port_id', 'source'}; oldest first
        self._defs = OrderedDict()             # call -> definition dict

    def set_limits(self, limits=None):
        max_reports, max_stations = limits or telem_limits()
        with self._lock:
            self._max_reports, self._max_stations = max_reports, max_stations
            for entry in self._stations.values():
                entry['reports'] = deque(entry['reports'], maxlen=max_reports)
            self._trim()

    def _trim(self):
        while len(self._stations) > self._max_stations:
            self._stations.popitem(last=False)
        while len(self._defs) > 2 * self._max_stations:
            self._defs.popitem(last=False)

    def add_report(self, call: str, report: dict, port_id='', source='RF', rx_time: float = None):
        call = str(call or '').strip().upper()
        if not call or not report:
            return
        entry_report = dict(report, time=self._clock() if rx_time is None else rx_time)
        with self._lock:
            entry = self._stations.pop(call, None) or {'reports': deque(maxlen=self._max_reports)}
            entry['reports'].append(entry_report)
            entry['port_id'], entry['source'] = str(port_id), source
            self._stations[call] = entry
            self._trim()

    def add_definition(self, call: str, pack: dict) -> bool:
        """ -> True if something changed """
        call = str(call or '').strip().upper()
        if not call:
            return False
        with self._lock:
            old = self._defs.get(call)
            new = update_definition(old, pack, now=self._clock())
            if old is not None and {k: v for k, v in old.items() if k != 'time'} == \
                    {k: v for k, v in new.items() if k != 'time'}:
                old['time'] = new['time']
                return False
            self._defs.pop(call, None)
            self._defs[call] = new
            self._trim()
        return True

    def definition(self, call: str) -> dict:
        with self._lock:
            defn = self._defs.get(str(call or '').strip().upper())
            return update_definition(defn, {}, now=defn['time']) if defn else new_definition()

    def stations(self) -> list:
        """ newest first: {'call', 'title', 'seq', 'time', 'count', 'port_id', 'source', 'defined'} """
        out = []
        with self._lock:
            for call, entry in self._stations.items():
                last = entry['reports'][-1]
                defn = self._defs.get(call)
                out.append({'call': call, 'title': defn['title'] if defn else '', 'seq': last['seq'],
                            'time': last['time'], 'count': len(entry['reports']),
                            'port_id': entry['port_id'], 'source': entry['source'], 'defined': defn is not None})
        out.reverse()
        return out

    def reports(self, call: str, since: float = None) -> list:
        with self._lock:
            entry = self._stations.get(str(call or '').strip().upper())
            if not entry:
                return []
            return [dict(r, analog=list(r['analog'])) for r in entry['reports']
                    if since is None or r['time'] >= since]

    # runtime store (definitions only)
    def defs_snapshot(self) -> dict:
        with self._lock:
            return {call: update_definition(defn, {}, now=defn['time']) for call, defn in self._defs.items()}

    def load_defs(self, data):
        if not isinstance(data, dict):
            return
        with self._lock:
            for call, defn in data.items():
                if not isinstance(defn, dict):
                    continue
                clean = new_definition()
                try:
                    _fill(clean['names'], defn.get('names'))
                    _fill(clean['units'], defn.get('units'))
                    for idx, eq in enumerate(list(defn.get('eqns') or [])[:ANALOG_N]):
                        nums = [_number(c) for c in list(eq)[:3]]
                        if len(nums) == 3 and None not in nums:
                            clean['eqns'][idx] = nums
                    sense = ''.join(c for c in str(defn.get('bit_sense', '')) if c in '01')[:BITS_N]
                    clean['bit_sense'] = sense + '1' * (BITS_N - len(sense))
                    clean['title'] = str(defn.get('title', '') or '')
                    clean['time'] = float(defn.get('time', 0.0) or 0.0)
                except (TypeError, ValueError):
                    continue
                self._defs[str(call).strip().upper()] = clean
            self._trim()
