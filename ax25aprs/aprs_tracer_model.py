"""
APRS tracer: model of the sent beacons and their echoes (sketch DEV-APRS SKIZZE_APRS_TRACER, step T1).

A beacon run is one sent tracer beacon. Every echo of it (heard back on RF or received from APRS-IS) is a copy
with its own way: the RF digis that repeated it, and over APRS-IS the IGate (q-construct). Echoes are matched to
the run by the time stamp in the comment ('PoPT-Tracer #<loc>#<ts>#'), so echoes of older beacons still count
(before only the echo of the last beacon was taken, F1/F2).

The model only records: it never sends and never decides when to send (the beacon itself is unchanged, T5).
Stations: a lookup call -> {'pos': (lat, lon)|None, 'symbol': (table, code)} from the APRS node table; nothing
is written anywhere (F3). Digi roles (user wish 22.12.): 'digi' (repeated, wide), 'fillin' (WIDE1),
'unknown' (role not given by the path nor the station list): never guessed.

Core module: no tkinter. Thread safe (RX threads add, GUI and runtime sync read copies).
"""
import math
import re
import threading
import time
from collections import deque

from ax25aprs.aprs_constant import APRS_TRACER_COMMENT
from ax25aprs.aprs_msg_route import INET_PORT_IDS, is_alias, message_route

TRACER_RUNS_MAX = 200           # coordinator decision T2 (22.12.): 200 beacons, 30 days, 500 ways
TRACER_DAYS = 30
TRACER_WAYS_MAX = 500
RUNS_RANGE = (10, 2000)
DAYS_RANGE = (1, 365)
WAYS_RANGE = (10, 5000)
RTT_SAMPLES = 50                # per way, for the median
COPIES_MAX = 50                 # per run (a beacon heard over many digis and IGates)
ECHO_WAIT_S = 120               # a run without echo is 'pending' this long, then 'none'
STAMP_MAX_AGE_S = 86400         # an echo of a beacon we no longer know is taken if not older than this
STAMP_FUTURE_S = 60
DAY_S = 86400

_STAMP = re.compile(re.escape(APRS_TRACER_COMMENT) + r' #[^#]{0,12}#(\d{9,11}(?:\.\d{1,9})?)#')
_Q_CONSTRUCT = re.compile(r'^q[A-Z][A-Za-z]\Z')
_IGATE_Q = ('qAR', 'qAr', 'qAO', 'qAo')
_IS_MARKS = ('TCPIP', 'TCPXX')
_FILLIN = re.compile(r'^WIDE1(-\d{1,2})?\Z')
_DIGI_SYMBOL = '#'
_IGATE_SYMBOL = '&'


DIGI_ROLES = ('digi', 'fillin', 'igate', 'unknown')


def _finite(value) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError('not finite')
    return value


def _opt_finite(value):
    return None if value is None else _finite(value)


def _str_list(value) -> list:
    if not isinstance(value, (list, tuple)):
        raise TypeError('list expected')
    return [str(v) for v in value][:16]


def tracer_stamp(comment):
    """ time stamp of a tracer beacon from its comment, None if it is none """
    m = _STAMP.search(str(comment or ''))
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _stamp_key(ts) -> str:
    return f'{float(ts):.3f}'


def distance_km(pos_a, pos_b):
    """ great circle distance (km), None without both positions """
    if not pos_a or not pos_b:
        return None
    lat1, lon1, lat2, lon2 = (math.radians(float(v)) for v in (pos_a[0], pos_a[1], pos_b[0], pos_b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return round(2 * 6371.0 * math.asin(min(1.0, math.sqrt(h))), 1)


def _path_list(path) -> list:
    if isinstance(path, str):
        path = path.split(',')
    return [str(p).strip() for p in (path or []) if str(p).strip()][:16]


def path_digis(path, station=None) -> list:
    """ RF digis that repeated the packet, in order: [{'call', 'role'}]

    role: 'fillin' if its trace mark is WIDE1 (or WIDE1 was used up without trace by the first digi),
    'digi' if its mark is WIDE2.. or the station list gives the digi symbol, 'igate' if only the IGate symbol
    is known, else 'unknown'. The part after a q-construct (APRS-IS) is not RF and not looked at.
    """
    station = station or (lambda _call: None)
    path = _path_list(path)
    q_idx = next((i for i, p in enumerate(path) if _Q_CONSTRUCT.match(p)), None)
    rf = path if q_idx is None else path[:q_idx]
    used_upto = max((i for i, p in enumerate(rf) if p.endswith('*')), default=-1)
    digis = []
    for i, elm in enumerate(rf[:used_upto + 1]):
        call = elm.rstrip('*')
        if call in _IS_MARKS:
            continue
        if is_alias(call):
            if digis and digis[-1]['mark'] is None:
                digis[-1]['mark'] = call
            continue
        digis.append({'call': call, 'mark': None})
    for digi in digis:
        mark = digi.pop('mark')
        info = station(digi['call']) or {}
        symbol = tuple(info.get('symbol') or ('', ''))
        sym_code = symbol[1] if len(symbol) > 1 else ''
        if mark and _FILLIN.match(mark):
            digi['role'] = 'fillin'
        elif mark or sym_code == _DIGI_SYMBOL:
            digi['role'] = 'digi'
        elif sym_code == _IGATE_SYMBOL:
            digi['role'] = 'igate'
        else:
            digi['role'] = 'unknown'
    return digis


def igate_fm_path(path, via=''):
    """ (q-construct, IGate call) of an APRS-IS packet, ('', '') if none """
    path = _path_list(path)
    q_idx = next((i for i, p in enumerate(path) if _Q_CONSTRUCT.match(p)), None)
    if q_idx is None:
        return '', ''
    q = path[q_idx]
    if q not in _IGATE_Q:
        return q, ''
    igate = via or (path[q_idx + 1] if q_idx + 1 < len(path) else '')
    return q, str(igate).rstrip('*')


def _copy_out(copy) -> dict:
    """ copy of an echo for readers (its lists are not shared with the model) """
    return dict(copy, path=list(copy.get('path', [])), digis=[dict(d) for d in copy.get('digis', [])],
                route=[dict(h) for h in copy.get('route', [])])


def way_key(digis, igate) -> str:
    return ' > '.join(d['call'] for d in digis) + ' | ' + (igate or 'RF')


def _median(values):
    values = sorted(values)
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def _clamp(value, rng, default):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(value, rng[0]), rng[1])


def tracer_limits(cfg) -> tuple:
    """ (runs, days, ways) from the APRS config (keys be_tracer_runs_max, be_tracer_keep_days, be_tracer_ways_max) """
    cfg = cfg or {}
    return (_clamp(cfg.get('be_tracer_runs_max', TRACER_RUNS_MAX), RUNS_RANGE, TRACER_RUNS_MAX),
            _clamp(cfg.get('be_tracer_keep_days', TRACER_DAYS), DAYS_RANGE, TRACER_DAYS),
            _clamp(cfg.get('be_tracer_ways_max', TRACER_WAYS_MAX), WAYS_RANGE, TRACER_WAYS_MAX))


class TracerModel:
    def __init__(self, limits=(TRACER_RUNS_MAX, TRACER_DAYS, TRACER_WAYS_MAX), clock=time.time,
                 station=None, home=None):
        """ station: call -> {'pos', 'symbol'} or None; home: () -> (lat, lon) of our station or None """
        self._lock = threading.RLock()
        self._clock = clock
        self._station = station or (lambda _call: None)
        self._home = home or (lambda: None)
        self._runs = deque()            # oldest first
        self._by_stamp = {}
        self._ways = {}                 # way_key -> stat (insertion order = least recently seen first)
        self._next_id = 1
        self._runs_max, self._days, self._ways_max = TRACER_RUNS_MAX, TRACER_DAYS, TRACER_WAYS_MAX
        self.set_limits(*limits)

    # ---------- limits
    def set_limits(self, runs=TRACER_RUNS_MAX, days=TRACER_DAYS, ways=TRACER_WAYS_MAX):
        with self._lock:
            self._runs_max = _clamp(runs, RUNS_RANGE, TRACER_RUNS_MAX)
            self._days = _clamp(days, DAYS_RANGE, TRACER_DAYS)
            self._ways_max = _clamp(ways, WAYS_RANGE, TRACER_WAYS_MAX)
            self.purge()

    def limits(self) -> tuple:
        return self._runs_max, self._days, self._ways_max

    def purge(self, now=None):
        """ drops runs beyond the limits, day counters and ways older than the kept days """
        now = self._clock() if now is None else now
        oldest = now - self._days * DAY_S
        with self._lock:
            while self._runs and (len(self._runs) > self._runs_max or self._runs[0]['ts'] < oldest):
                run = self._runs.popleft()
                self._by_stamp.pop(_stamp_key(run['ts']), None)
            first_day = int(oldest // DAY_S)
            for key in list(self._ways):
                stat = self._ways[key]
                stat['days'] = {d: c for d, c in stat['days'].items() if d >= first_day}
                if not stat['days'] or stat['last_ts'] < oldest:
                    del self._ways[key]
            while len(self._ways) > self._ways_max:
                self._ways.pop(next(iter(self._ways)))

    # ---------- input
    def sent(self, ts, port=None, path=()) -> int:
        """ a tracer beacon went out (called after sending; changes nothing about sending) """
        with self._lock:
            run = self._new_run(float(ts), port, _path_list(path))
            self.purge()
            return run['id']

    def _new_run(self, ts, port, path, sent=True):
        run = {'id': self._next_id, 'ts': ts, 'port': port, 'path': path, 'sent': sent, 'rf': [], 'is': []}
        self._next_id += 1
        self._runs.append(run)
        self._by_stamp[_stamp_key(ts)] = run
        return run

    def echo(self, pack, channel=None, rx_ts=None):
        """ an echo of one of our tracer beacons: aprslib dict (from, path, via, comment, port_id).
        channel 'rf' / 'is' (default from port_id). Returns the run id, None if it is no echo of ours. """
        return self.add_echo(pack, channel, rx_ts)[0]

    def add_echo(self, pack, channel=None, rx_ts=None) -> tuple:
        """ like echo(): (run id, copy) - copy None if this way of the run was already there """
        pack = pack if isinstance(pack, dict) else {}
        stamp = tracer_stamp(pack.get('comment', ''))
        if stamp is None:
            return None, None
        try:
            now = _finite(self._clock() if rx_ts is None else rx_ts)
            stamp = _finite(stamp)
        except (TypeError, ValueError, OverflowError):
            return None, None
        if stamp > now + STAMP_FUTURE_S or stamp < now - STAMP_MAX_AGE_S:
            return None, None
        path = _path_list(pack.get('path'))
        port_id = str(pack.get('port_id', '') or '')
        if channel not in ('rf', 'is'):
            via_is = port_id in INET_PORT_IDS or any(_Q_CONSTRUCT.match(p) for p in path) or \
                any(p.rstrip('*') in _IS_MARKS for p in path)
            channel = 'is' if via_is else 'rf'
        if channel == 'rf' and not any(p.endswith('*') for p in path):
            return None, None               # not repeated: our own beacon, no echo
        with self._lock:
            run = self._by_stamp.get(_stamp_key(stamp))
            if run is None:
                if self._runs and stamp < self._runs[0]['ts'] and len(self._runs) >= self._runs_max:
                    return None, None       # older than everything we keep
                run = self._insert_run(stamp)
                if run is None:
                    return None, None
            copies = run[channel]
            if any(c['path'] == path for c in copies) or len(copies) >= COPIES_MAX:
                return run['id'], None      # same way twice (two ports, APRS-IS resend): counted once
            copy = self._copy(pack, path, channel, now - run['ts'], now)
            copies.append(copy)
            self._count_way(copy, now)
            return run['id'], _copy_out(copy)

    def clear(self):
        with self._lock:
            self._runs.clear()
            self._by_stamp.clear()
            self._ways.clear()

    def _insert_run(self, stamp):
        """ run of a beacon we did not see going out (sent before a restart): kept in time order """
        run = self._new_run(stamp, None, [], sent=False)
        self._runs.pop()
        idx = next((i for i, r in enumerate(self._runs) if r['ts'] > stamp), len(self._runs))
        self._runs.insert(idx, run)
        self.purge()
        return run if self._by_stamp.get(_stamp_key(stamp)) is run else None     # None: beyond the kept days

    def _copy(self, pack, path, channel, rtt, rx_ts):
        digis = path_digis(path, self._station)
        q, igate = igate_fm_path(path, pack.get('via', '')) if channel == 'is' else ('', '')
        home = self._home()
        for digi in digis:
            info = self._station(digi['call']) or {}
            digi['dist_km'] = distance_km(home, info.get('pos'))
        last = digis[-1] if digis else None
        return {
            'channel': channel, 'rx_ts': rx_ts, 'rtt': round(max(rtt, 0.0), 2), 'path': path,
            'port_id': str(pack.get('port_id', '') or ''), 'digis': digis,
            'last_digi': last['call'] if last else '', 'igate': igate, 'q': q,
            'dist_km': last['dist_km'] if last else None,
            'way': way_key(digis, igate),
            'route': message_route(dict(pack, path=path), own_call=str(pack.get('from', ''))),
        }

    def _count_way(self, copy, now):
        key = copy['way']
        stat = self._ways.pop(key, None) or {
            'key': key, 'digis': [d['call'] for d in copy['digis']], 'igate': copy['igate'],
            'channel': copy['channel'], 'days': {}, 'rtt': deque(maxlen=RTT_SAMPLES), 'first_ts': now,
            'last_ts': now, 'dist_km': copy['dist_km']}
        day = int(now // DAY_S)
        stat['days'][day] = stat['days'].get(day, 0) + 1
        stat['rtt'].append(copy['rtt'])
        stat['last_ts'] = max(stat['last_ts'], now)
        if copy['dist_km'] is not None:
            stat['dist_km'] = copy['dist_km']
        self._ways[key] = stat              # most recently seen last
        while len(self._ways) > self._ways_max:
            self._ways.pop(next(iter(self._ways)))

    # ---------- output (copies)
    @staticmethod
    def _result(run, now):
        rf, is_ = bool(run['rf']), bool(run['is'])
        if rf and is_:
            return 'rf+is'
        if rf:
            return 'rf'
        if is_:
            return 'is'
        return 'pending' if now - run['ts'] < ECHO_WAIT_S else 'none'

    def runs(self, n=None) -> list:
        """ newest first: {id, ts, port, path, sent, rf, is, result, way, changed} """
        now = self._clock()
        with self._lock:
            runs = list(self._runs)
            out, prev_way = [], None
            for run in runs:
                copies = run['rf'] + run['is']
                main = min(copies, key=lambda c: c['rx_ts'])['way'] if copies else None
                ent = dict(run)
                ent['path'] = list(run['path'])
                ent['rf'] = [_copy_out(c) for c in run['rf']]
                ent['is'] = [_copy_out(c) for c in run['is']]
                ent['result'] = self._result(run, now)
                ent['way'] = main
                ent['changed'] = bool(main and prev_way and main != prev_way)
                if main:
                    prev_way = main
                out.append(ent)
        out.reverse()
        return out[:n] if n else out

    def timeline(self, n=50) -> list:
        """ oldest first: [(run_id, way of the first echo or None)] for the way change bar """
        return [(r['id'], r['way']) for r in reversed(self.runs(n))]

    def ways(self, days=None, by='way') -> list:
        """ way statistics of the last days (default all kept), by 'way' or by 'igate'; most used first """
        now = self._clock()
        days = self._days if days is None else max(1, int(days))
        first_day = int((now - days * DAY_S) // DAY_S)
        groups = {}
        with self._lock:
            for stat in self._ways.values():
                count = sum(c for d, c in stat['days'].items() if d >= first_day)
                if not count:
                    continue
                key = stat['key'] if by == 'way' else (stat['igate'] or 'RF')
                grp = groups.setdefault(key, {'key': key, 'digis': list(stat['digis']) if by == 'way' else [],
                                              'igate': stat['igate'] if by == 'way' else key,
                                              'count': 0, 'rtt': [], 'dist_km': None,
                                              'first_ts': stat['first_ts'], 'last_ts': stat['last_ts']})
                grp['count'] += count
                grp['rtt'].extend(stat['rtt'])
                grp['first_ts'] = min(grp['first_ts'], stat['first_ts'])
                grp['last_ts'] = max(grp['last_ts'], stat['last_ts'])
                if stat['dist_km'] is not None:
                    grp['dist_km'] = max(grp['dist_km'] or 0.0, stat['dist_km'])
        total = sum(g['count'] for g in groups.values()) or 1
        out = []
        for grp in groups.values():
            rtt = grp.pop('rtt')
            grp['rtt_median'] = _median(rtt)
            grp['share'] = round(grp['count'] / total, 3)
            out.append(grp)
        out.sort(key=lambda g: (-g['count'], g['key']))
        return out

    @staticmethod
    def alarm_check(copy, range_km) -> bool:
        """ DX alarm: an RF digi of this copy is at least range_km away (the IGate is info only, decision T6) """
        try:
            range_km = float(range_km)
        except (TypeError, ValueError):
            return False
        return any(d.get('dist_km') is not None and d['dist_km'] >= range_km
                   for d in (copy or {}).get('digis', ()))

    # ---------- persistence
    def snapshot(self) -> dict:
        """ plain data for data/aprs_runtime.popt (routes are rebuilt, not stored); {} while nothing happened,
        so an unused tracer does not mark the runtime file changed """
        with self._lock:
            if not self._runs and not self._ways and self._next_id == 1:
                return {}
            runs = [dict(r, rf=[self._plain_copy(c) for c in r['rf']], **{'is': [self._plain_copy(c) for c in r['is']]})
                    for r in self._runs]
            ways = {k: dict(s, rtt=list(s['rtt']), days=dict(s['days'])) for k, s in self._ways.items()}
            return {'version': 1, 'next_id': self._next_id, 'runs': runs, 'ways': ways}

    @staticmethod
    def _plain_copy(copy):
        return {k: v for k, v in copy.items() if k != 'route'}

    def restore(self, data) -> bool:
        """ back from snapshot(); anything unreadable (types, non-finite numbers) -> False, nothing taken
        (TESTWACHE>APRS-2 TR-2: a damaged runtime file must not break the readers later) """
        if not isinstance(data, dict) or data.get('version') != 1:
            return False
        try:
            raw_runs = data.get('runs', [])
            raw_ways = data.get('ways', {})
            if not isinstance(raw_runs, list) or not isinstance(raw_ways, dict):
                return False
            runs = deque()
            for r in raw_runs[-RUNS_RANGE[1]:]:
                port = r.get('port')
                run = {'id': int(r['id']), 'ts': _finite(r['ts']),
                       'port': port if isinstance(port, (str, int)) and not isinstance(port, bool) else None,
                       'path': _str_list(r.get('path', [])), 'sent': bool(r.get('sent', True)), 'rf': [], 'is': []}
                for ch in ('rf', 'is'):
                    copies = r.get(ch, [])
                    if not isinstance(copies, list):
                        return False
                    run[ch] = [self._restore_copy(c, ch) for c in copies[:COPIES_MAX]]
                runs.append(run)
            ways = {}
            for key, stat in list(raw_ways.items())[-WAYS_RANGE[1]:]:
                days = {int(d): int(c) for d, c in dict(stat.get('days', {})).items()}
                if any(c < 0 for c in days.values()):
                    return False
                ways[str(key)] = {
                    'key': str(key), 'digis': _str_list(stat.get('digis', [])),
                    'igate': str(stat.get('igate', '') or ''), 'channel': str(stat.get('channel', 'rf') or 'rf'),
                    'days': days, 'rtt': deque((_finite(v) for v in list(stat.get('rtt', []))[-RTT_SAMPLES:]),
                                               maxlen=RTT_SAMPLES),
                    'first_ts': _finite(stat['first_ts']), 'last_ts': _finite(stat['last_ts']),
                    'dist_km': _opt_finite(stat.get('dist_km'))}
            next_id = int(data.get('next_id', 1))
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            return False
        with self._lock:
            self._runs = deque(sorted(runs, key=lambda r: r['ts']))
            self._by_stamp = {_stamp_key(r['ts']): r for r in self._runs}
            self._ways = ways
            self._next_id = max([next_id] + [r['id'] + 1 for r in self._runs])
            self.purge()
        return True

    @staticmethod
    def _restore_copy(c, channel) -> dict:
        if not isinstance(c, dict):
            raise TypeError('copy')
        digis = []
        for d in c.get('digis', []):
            role = str(d.get('role', 'unknown'))
            digis.append({'call': str(d['call']), 'role': role if role in DIGI_ROLES else 'unknown',
                          'dist_km': _opt_finite(d.get('dist_km'))})
        igate = str(c.get('igate', '') or '')
        path = _str_list(c.get('path', []))
        port_id = str(c.get('port_id', '') or '')
        return {
            'channel': channel, 'rx_ts': _finite(c['rx_ts']), 'rtt': _finite(c.get('rtt', 0.0)), 'path': path,
            'port_id': port_id, 'digis': digis, 'last_digi': digis[-1]['call'] if digis else '', 'igate': igate,
            'q': str(c.get('q', '') or ''), 'dist_km': digis[-1]['dist_km'] if digis else None,
            'way': way_key(digis, igate),
            'route': message_route({'from': '', 'path': path, 'port_id': port_id}),
        }

    def import_legacy(self, traced_packets) -> int:
        """ old runtime data be_tracer_traced_packets {str(path): [pack]} -> runs (decision T4: where readable).
        Each old pack has the beacon stamp in 'comment' and 'rtt' = seconds after it was heard. """
        packs = []
        for packs_of_way in dict(traced_packets or {}).values():
            for pack in list(packs_of_way or []):
                if not isinstance(pack, dict):
                    continue
                stamp = tracer_stamp(pack.get('comment', ''))
                try:
                    rtt = _finite(pack.get('rtt', 0) or 0)      # TR-1: 'nan' in old data
                except (TypeError, ValueError, OverflowError):
                    continue
                if stamp is None:
                    continue
                packs.append((stamp + max(rtt, 0.0), pack))
        packs.sort(key=lambda p: p[0])
        taken = 0
        for rx_ts, pack in packs:
            if self._echo_at(pack, rx_ts) is not None:
                taken += 1
        return taken

    def _echo_at(self, pack, rx_ts):
        """ echo with its own receive time (old data): the age check is against that time """
        return self.echo(pack, rx_ts=rx_ts)


__all__ = ['TracerModel', 'tracer_stamp', 'tracer_limits', 'path_digis', 'igate_fm_path', 'way_key',
           'distance_km']
