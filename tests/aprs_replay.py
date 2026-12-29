"""Replay of APRS traffic shapes into the APRS core (PRIO 178, R80).

A capture line (format of the anonymised replay corpus, see test_aprs_replay_r80) carries no payload, only its
shape: AX.25 addresses, path with H-bits, PID, and for APRS the type character, symbol, position and the character
classes and lengths of the text. ``info_of`` builds an information field of exactly that shape (type character and
symbol exact, position as given, text from the classes, CRs where the lines end), ``conf_of`` the frame config a
port hands to ``APRSmain.aprs_ax25frame_rx``. ``Replay`` runs a line stream through APRSmain with the test fakes:
RF frames (kiss_tcp, axudp) into the RF receive path (decoder, IGate RF->IS, digi), APRS-IS lines (size/time only)
as packets of that size into ``callback`` (IGate IS->RF, buffers). The clock of the APRS modules follows ``t`` of
the lines (fast mode) or the wall clock scaled (real time excerpt). Nothing is sent: ports and APRS-IS are fakes.
"""
import datetime as _dt
import gzip
import io
import json
import logging
import os
import sys
import time as _time
from unittest import mock

try:
    from aprs_fakes import CfgStore, FakeHandler, FakeIS, aprs_cfg_patch, ais_cfg, digi_cfg, igate_cfg
except ImportError:
    from tests.aprs_fakes import CfgStore, FakeHandler, FakeIS, aprs_cfg_patch, ais_cfg, digi_cfg, igate_cfg

PID_F0 = 240
RF_PORT = {'kiss_tcp': 0, 'axudp': 1}
OWN = 'MD9OWN'
_CLS_CHARS = (('upper', 'X'), ('lower', 'x'), ('digit', '7'), ('space', ' '), ('punct', '.'), ('other', '#'))


# ---------------------------------------------------------------- corpus lines
def open_lines(path):
    """ lines of a .jsonl or .jsonl.gz file """
    if path.endswith('.gz'):
        return io.TextIOWrapper(gzip.open(path, 'rb'), encoding='utf-8')
    return open(path, encoding='utf-8')


def read_frames(path, svc=None):
    """ the RF lines worth replaying: UI frames with PID F0 (APRS or not); cheap string test before json """
    with open_lines(path) as f:
        for line in f:
            if '"UI"' not in line or '240' not in line:
                continue
            entry = json.loads(line)
            ax = entry.get('frame', {}).get('ax25') or {}
            if ax.get('type') != 'UI' or ax.get('pid') != PID_F0:
                continue
            if svc is not None and entry.get('svc') != svc:
                continue
            yield entry


def read_is(path):
    """ APRS-IS lines: (t, dir, size) """
    with open_lines(path) as f:
        for line in f:
            entry = json.loads(line)
            size = (entry.get('frame') or {}).get('size')
            if isinstance(size, int):
                yield entry.get('t', 0.0), entry.get('dir', 'in'), size


# ---------------------------------------------------------------- shape -> frame
def call_str(addr):
    """ ["MD5AAA", 0] / ["WIDE2", 1, 0] -> 'MD5AAA' / 'WIDE2-1' """
    call, ssid = addr[0], int(addr[1]) if len(addr) > 1 else 0
    return f'{call}-{ssid}' if ssid else call


def text_of(shape, length=None):
    """ text of the given character classes; CRs at the line ends of ``lines`` (last line empty: ends with CR) """
    shape = shape or {}
    cls = dict(shape.get('cls') or {})
    n_cr = cls.pop('cr', 0)
    chars = ''.join(ch * int(cls.get(name, 0)) for name, ch in _CLS_CHARS)
    total = length if length is not None else int(shape.get('len', len(chars) + n_cr))
    chars = (chars + 'x' * total)[:max(0, total - n_cr)]
    lines = shape.get('lines')
    if not n_cr:
        return chars
    if not lines or len(lines) != n_cr + 1:
        lines = [len(chars) // n_cr] * n_cr + [0]
    out, at = [], 0
    for i, ln in enumerate(lines):
        if i == len(lines) - 1:
            out.append(chars[at:at + ln] if ln else chars[at:])
            break
        out.append(chars[at:at + ln])
        at += ln
    return '\r'.join(out)


def lat_str(lat):
    hemi = 'N' if lat >= 0 else 'S'
    lat = min(abs(lat), 89.99)
    deg = int(lat)
    return f'{deg:02d}{(lat - deg) * 60:05.2f}{hemi}'


def lon_str(lon):
    hemi = 'E' if lon >= 0 else 'W'
    lon = min(abs(lon), 179.99)
    deg = int(lon)
    return f'{deg:03d}{(lon - deg) * 60:05.2f}{hemi}'


def info_of(ax, addressee='MD9XXX'):
    """ information field of the frame's shape """
    aprs = ax.get('aprs')
    if aprs is None:
        return text_of((ax.get('info') or {}))
    typ = aprs.get('type', '!')
    text = aprs.get('text') or {}
    if typ in '!=/@' and aprs.get('pos'):
        lat, lon = aprs['pos'][0], aprs['pos'][1]
        tab, code = (list(aprs.get('sym') or ['/', '/']) + ['/', '/'])[:2]
        stamp = '011200z' if typ in '/@' else ''
        return f'{typ}{stamp}{lat_str(lat)}{tab}{lon_str(lon)}{code}{text_of(text)}'
    if typ == ':':
        n = int(text.get('len', 20))
        body = text_of(text, max(1, n - 10))
        return f':{addressee:<9}:{body}'
    return typ + text_of(text)


def conf_of(entry, addressee='MD9XXX'):
    """ frame config as Port._rx_UI_handler passes it (see aprs_fakes.ax25_conf) """
    ax = entry['frame']['ax25']
    return dict(
        from_call_str=call_str(ax['src']),
        to_call_str=call_str(ax['dst']),
        via_calls_str_c_bit=[(call_str(d), bool(d[2]) if len(d) > 2 else False) for d in ax.get('digi') or []],
        payload=info_of(ax, addressee).encode(),
        ctl_flag='UI',
        pid_hex='F0',
    )


def is_line(size, n):
    """ an APRS-IS position line of about ``size`` bytes from one of a pool of stations """
    head = f'MD8{_suffix(n % 400)}>APZ000,TCPIP*,qAC,T2MD8:'
    pos = f'!{lat_str(10.0 + (n % 97) / 100)}/{lon_str(20.0 + (n % 89) / 100)}-'
    pad = max(0, size - len(head) - len(pos) - 2)
    return head + pos + ('x' * pad)


def _suffix(n):
    letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    return letters[(n // 676) % 26] + letters[(n // 26) % 26] + letters[n % 26]


# ---------------------------------------------------------------- clock
class Clock:
    """ test time of the APRS modules: base + t of the replayed line """
    BASE = 1_800_000_000.0

    def __init__(self):
        self.now = self.BASE

    def __call__(self):
        return self.now

    def set_t(self, t):
        self.now = max(self.now, self.BASE + float(t))


class _TimeProxy:
    def __init__(self, clock):
        self._clock = clock

    def time(self):
        return self._clock()

    def monotonic(self):
        return self._clock()

    def __getattr__(self, name):
        return getattr(_time, name)


def _datetime_class(clock):
    class _Datetime(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return _dt.datetime.fromtimestamp(clock(), tz)
    return _Datetime


def clock_patches(clock):
    """ patches for every loaded ax25aprs module that holds the time module or the datetime class """
    proxy, dt_cls = _TimeProxy(clock), _datetime_class(clock)
    patches = []
    for name, mod in list(sys.modules.items()):
        if mod is None or not name.startswith('ax25aprs.'):
            continue
        if getattr(mod, 'time', None) is _time:
            patches.append(mock.patch.object(mod, 'time', proxy))
        if getattr(mod, 'datetime', None) is _dt.datetime:
            patches.append(mock.patch.object(mod, 'datetime', dt_cls))
    return patches


# ---------------------------------------------------------------- log collector
class ErrorLog(logging.Handler):
    """ collects records of WARNING and up of every logger (the replay must log no ERROR) """

    def __init__(self):
        super().__init__(logging.WARNING)
        self.records = []

    def emit(self, record):
        self.records.append(record)

    def errors(self):
        return [r for r in self.records if r.levelno >= logging.ERROR]


# ---------------------------------------------------------------- replay
class Replay:
    """ APRSmain with fakes: own station OWN, digi + IGate on the radio port (0), AXUDP is port 1 """

    def __init__(self, digi_ports=(0,), igate_ports=(0,)):
        self.store = CfgStore(ais=ais_cfg(ais_call=OWN), digi=digi_cfg(digi_ports=list(digi_ports)),
                              igate=igate_cfg(igate_ports=list(igate_ports)), stations=[OWN])
        self.hop_limit = int(self.store.digi.get('digi_max_hops', 2))
        self.clock = Clock()
        self.log = ErrorLog()
        self.counts = dict(rf=0, rf_aprs=0, is_in=0, is_out=0)
        self.max_t = 0.0
        self._stack = []

    def __enter__(self):
        from ax25aprs.aprs_mon_stats import APRSmonStats
        from ax25aprs.aprs_station import APRSmain
        p = aprs_cfg_patch(self.store)
        p.__enter__()
        self._stack.append(p)
        for cp in clock_patches(self.clock):
            cp.start()
            self._stack.append(cp)
        logging.getLogger().addHandler(self.log)
        self.handler = FakeHandler(ports=(0, 1), stat_calls={0: [OWN], 1: [OWN]})
        for port in self.handler.ports.values():
            port.times = []
            port.send_UI_frame = self._timed(port)
        self.main = APRSmain(self.handler)
        self.main.mon_stats = APRSmonStats(clock=self.clock)
        self.ais = FakeIS()
        self.ais_times = []
        sendall = self.ais.sendall
        self.ais.sendall = lambda line: (self.ais_times.append(self.clock()), sendall(line))[-1]
        self.main._ais = self.ais
        return self

    def __exit__(self, *exc):
        logging.getLogger().removeHandler(self.log)
        while self._stack:
            p = self._stack.pop()
            if hasattr(p, 'stop'):
                p.stop()
            else:
                p.__exit__(None, None, None)
        return False

    def _timed(self, port):
        send = port.send_UI_frame

        def timed(*a, **kw):
            ok = send(*a, **kw)
            if ok:
                port.times.append(self.clock())
            return ok
        return timed

    def rf(self, entry):
        """ one RF line; frames we sent ourselves (dir out) are not received again """
        self.clock.set_t(entry.get('t', 0.0))
        self.max_t = max(self.max_t, float(entry.get('t', 0.0)))
        if entry.get('dir') == 'out':
            return
        self.counts['rf'] += 1
        if entry['frame']['ax25'].get('aprs') is not None:
            self.counts['rf_aprs'] += 1
        port = RF_PORT.get(entry.get('svc'), 1)
        self.main.aprs_ax25frame_rx(port, conf_of(entry))

    def is_rx(self, t, direction, size, n):
        """ one APRS-IS line: in = a packet from the server of that size; out = a line we sent (counted only) """
        self.clock.set_t(t)
        self.max_t = max(self.max_t, float(t))
        if direction != 'in':
            self.counts['is_out'] += 1
            return
        from ax25aprs.aprs_dec import parse_aprs_with_fallback
        self.counts['is_in'] += 1
        try:
            pack = parse_aprs_with_fallback(is_line(size, n))
        except Exception:       # noqa: BLE001 - a line aprslib refuses is not an APRS-IS packet the core gets
            return
        self.main.callback(pack)

    # ---------------------------------------------------------------- state after the replay
    def port_frames(self):
        """ {port: [(clock, entry of FakePort.sent)]} """
        return {p: list(zip(port.times, port.sent)) for p, port in self.handler.ports.items()}

    def tables(self) -> dict:
        main = self.main
        return dict(
            rx_buff=len(main.ais_rx_buff),
            digi_dupes=len(main._digi._dupe_cache),
            igate_dupes=len(main._i_gate._dupe_cache),
            igate_mon=len(main._i_gate._monitor_buffer),
            mon_minutes=len(main.mon_stats._minutes),
            mon_dupes=len(main.mon_stats._dupe_seen),
            parse_errors=len(main.mon_stats._parse_errors),
            igate_tx_window=len(main._i_gate._tx_counter),
        )


LOCAL_CORPUS = '/home/masto/PoPT-DEV/DEV-Koordination/integration/testdaten/replay'


def corpus_dir():
    """ the full anonymised corpus (never in the repository; the repository holds only the synthetic excerpt
    tests/data/aprs_replay_r80_excerpt.jsonl.gz, see test_aprs_replay_r80) - KOORDINATION>APRS-76: POPT_FUNK_REPLAY_CI=1 ->
    ~/popt-ci/replay (ws/ws2); without it the coordination's folder if it exists (local), else _replay_corpus in
    the test copy (absent: the corpus tests skip, the synthetic excerpt runs) """
    if os.environ.get('POPT_FUNK_REPLAY_CI', '') == '1':
        return os.path.expanduser('~/popt-ci/replay')
    if os.path.isdir(LOCAL_CORPUS):
        return LOCAL_CORPUS
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '_replay_corpus')
