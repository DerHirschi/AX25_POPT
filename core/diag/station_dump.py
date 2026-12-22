"""
    PoPT - station dump (PRIO 65 D1 + D2c, sketch DEV-Logs/berichte/SKIZZE_PRIO65_STATIONSDUMP.md).

    A snapshot of the running state for evaluating live tests: per port, per AX.25 connection and a few
    queues. Only numbers and states - never payload, channel text, passwords or config secrets; hosts
    never appear (port parameters are not read at all).

        snap = snapshot_all(popt_handler)          # dict, JSON-ready
        text = format_text(snap)                   # table for CLI / log
        PeriodicDump(popt_handler).tick()          # D2c: from the core tasker, writes popt_dump.jsonl

    'proc' holds RSS, peak RSS, threads and open files of the process (Linux /proc, else '?').

    Reading rules: every field is read on its own and a failing one becomes '?' (a dump never raises).
    The connection dicts of the ports are copied with list() and read without taking the connection
    manager lock. Buffer lengths take the short buffer locks, so the snapshot never runs in the Tk thread:
    PeriodicDump.tick() only checks the time and starts one helper thread ('PoPT-Dump').

    Periodic file (D2c), off by default (log_cfg 'dump_on', interval 'dump_min'): one JSON line per run in
    data/logs/popt_dump.jsonl, size capped and rotated (DUMP_MAX_MB x DUMP_FILES), mode 0600.
    Core module: no Tk, Python >= 3.8.
"""
import json
import logging
import os
import threading
import time

from cfg.constant import VER, CFG_logging_path
from cfg.log_files import PrivateRotatingFileHandler
from cfg.log_helpers import log_throttled

logger = logging.getLogger('PoPT')

DUMP_FILE = 'popt_dump.jsonl'
DUMP_MAX_MB = 5             # per file
DUMP_FILES = 3              # file + 2 rotated copies: at most 15 MB on disk
CONN_MAX = 500              # connections per snapshot (a flood of stale entries must not blow a line up)
TEXT_MAX = 40               # characters of a name/state field
UNKNOWN = '?'

# L2 state names (ax25/ax25_l3/ax25_L3_StateTab.py stat_index)
L2_STATES = {0: 'END', 1: 'FREE', 2: 'SETUP', 3: 'REDIAL', 4: 'DISC', 5: 'READY', 6: 'REJ_SENT',
             7: 'WAIT_F', 8: 'BUSY', 9: 'REMOTE_BUSY', 10: 'BOTH_BUSY', 11: 'BUSY_WAIT_F',
             12: 'REMOTE_BUSY_WAIT_F', 13: 'BOTH_BUSY_WAIT_F'}

# extra queues: name -> callable returning an int (owners register a cheap length getter)
_QUEUES = {}
_QUEUES_LOCK = threading.Lock()


def register_queue(name: str, length_fn):
    """ add a queue length to every dump (e.g. 'bbs_fwd'); length_fn() -> int, must be cheap and lock-light """
    with _QUEUES_LOCK:
        _QUEUES[str(name)[:TEXT_MAX]] = length_fn


def unregister_queue(name: str):
    with _QUEUES_LOCK:
        _QUEUES.pop(str(name)[:TEXT_MAX], None)


# ------------------------------------------------------------------ safe readers
def _read(fn, default=UNKNOWN):
    try:
        return fn()
    except Exception:       # a dump never raises: a field that fails to read becomes '?'
        return default


def _int(fn):
    def get():
        return int(fn())
    return _read(get)


def _text(fn):
    def get():
        val = fn()
        return '' if val is None else str(val)[:TEXT_MAX]
    return _read(get)


def _length(obj):
    """ len() of a list/dict/deque/bytes, .length of the PoPT buffers """
    if obj is None:
        return 0
    if hasattr(obj, 'length') and not isinstance(obj, (bytes, bytearray, list, dict)):
        return int(obj.length)
    return len(obj)


def _rest(deadline, now):
    """ timer value (epoch deadline, 0 = off) -> seconds left, rounded """
    deadline = float(deadline or 0)
    if not deadline:
        return 0
    return round(max(0.0, deadline - now), 1)


# ------------------------------------------------------------------ D1 snapshots
def snapshot_conn(conn, now: float = None) -> dict:
    """ state of one AX.25 connection: numbers and states only, never raises """
    now = time.time() if now is None else now
    state = _int(lambda: conn.l3_state_id)
    return {
        'ch': _int(lambda: conn.ch_index),
        'port': _int(lambda: conn.port_id),
        'my': _text(lambda: conn.my_call_str),
        'to': _text(lambda: conn.to_call_str),
        'digi': _text(lambda: conn.digi_call),
        'state': state,
        'state_name': L2_STATES.get(state, UNKNOWN) if isinstance(state, int) else UNKNOWN,
        'in': _read(lambda: bool(conn.is_incoming_conn)),
        'link': _read(lambda: bool(conn.is_link)),
        'is_digi': _read(lambda: bool(conn.is_digi)),
        'cli': _text(lambda: conn.cli_type),
        'vs': _int(lambda: conn.vs),
        'vr': _int(lambda: conn.vr),
        'unack': _int(lambda: _length(conn.tx_buf_unACK)),
        'maxframe': _int(lambda: conn.parm_MaxFrame),
        'tx_2send': _int(lambda: _length(conn.tx_buf_2send)),
        'tx_ctl': _int(lambda: _length(conn.tx_buf_ctl)),
        'tx_raw_bytes': _int(lambda: _length(conn.tx_buf_rawData)),
        't1_s': _read(lambda: _rest(conn.t1, now)),
        't2_s': _read(lambda: _rest(conn.t2, now)),
        't3_s': _read(lambda: _rest(conn.t3, now)),
        'n2': _int(lambda: conn.n2),
        'n2_max': _int(lambda: conn.parm_N2),
        'irtt': _read(lambda: round(float(conn.IRTT), 1)),
        'tx_bytes': _int(lambda: conn.tx_byte_count),
        'rx_bytes': _int(lambda: conn.rx_byte_count),
        'tx_pack': _int(lambda: conn.tx_pack_count),
        'rx_pack': _int(lambda: conn.rx_pack_count),
        'up_s': _read(lambda: int(now - conn.time_start.timestamp())),
        'end_reason': _text(lambda: conn.l2_end_reason),
    }


def snapshot_port(port) -> dict:
    """ state of one port; the port parameters (host, device path) are never read """
    return {
        'port': _int(lambda: port.port_id),
        'name': _text(lambda: port.portname),
        'typ': _text(lambda: port.port_typ),
        'running': _read(lambda: bool(port.device_is_running)),
        'state': _text(lambda: port.device_state),
        'retries': _int(lambda: port.device_retries),
        'conns': _int(lambda: len(port.connections)),
        'unproto_q': _int(lambda: _length(port._unProto_buf)),
        'digi_q': _int(lambda: _length(port._digi_buf)),
        'group_hold': _int(lambda: len(port._group_hold)),
        'conn_tasks': _int(lambda: len(port._conn_tasks)),
        'buffers': _buffer_stats(port),
    }


def _buffer_stats(port) -> dict:
    """ port.buffer_stats() of DEV-AX25 (buffer lengths per port), if the port has it: {name: int}.
    Only numbers are taken, at most 30 entries; a missing or failing function gives {} """
    fn = getattr(port, 'buffer_stats', None)
    if not callable(fn):
        return {}
    stats = _read(fn, {})
    if not isinstance(stats, dict):
        return {}
    out = {}
    for key, val in list(stats.items())[:30]:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            continue
        out[str(key)[:TEXT_MAX]] = val
    return out


def snapshot_proc(status_path: str = '/proc/self/status', fd_path: str = '/proc/self/fd') -> dict:
    """ memory and threads of the PoPT process (U3 live run: RSS/thread trend in the periodic dump).
    Linux /proc only; elsewhere the fields are '?'. Reads two small files, no lock """
    out = {'rss_kb': UNKNOWN, 'hwm_kb': UNKNOWN, 'threads': UNKNOWN, 'py_threads': UNKNOWN, 'fds': UNKNOWN}
    try:
        with open(status_path, 'r', encoding='ascii', errors='replace') as f:
            for line in f:
                key, _, rest = line.partition(':')
                field = {'VmRSS': 'rss_kb', 'VmHWM': 'hwm_kb', 'Threads': 'threads'}.get(key)
                if field:
                    out[field] = int(rest.split()[0])
    except (OSError, ValueError, IndexError):   # no /proc (Windows, macOS): the fields stay '?'
        pass
    out['py_threads'] = _int(threading.active_count)
    out['fds'] = _int(lambda: len(os.listdir(fd_path)))
    return out


def _matches(conn, call: str) -> bool:
    call = call.upper()
    for attr in ('to_call_str', 'my_call_str'):
        val = str(getattr(conn, attr, '') or '').upper()
        if val == call or val.split('-', 1)[0] == call:
            return True
    return False


def snapshot_all(popt_handler, call: str = '', now: float = None) -> dict:
    """ dump of all ports and connections (or the connections of one call, with or without SSID) """
    now = time.time() if now is None else now
    snap = {'ts': round(now, 1), 'ver': VER, 'ports': [], 'conns': [], 'queues': {}}
    ports = _read(lambda: list(popt_handler.port_manager.ax25_ports.items()), [])
    n_conns = 0
    for _port_id, port in ports:
        if not port:
            continue
        snap['ports'].append(snapshot_port(port))
        for conn in _read(lambda: list(port.connections.values()), []):
            if conn is None or (call and not _matches(conn, call)):
                continue
            n_conns += 1
            if len(snap['conns']) < CONN_MAX:
                snap['conns'].append(snapshot_conn(conn, now))
    snap['conns_total'] = n_conns
    snap['l4_sessions'] = _int(lambda: len(popt_handler.connection_manager.l4_sessions))
    snap['queues']['core_tasker'] = _int(lambda: popt_handler._core_tasker._tasker_q.length)
    snap['proc'] = _read(snapshot_proc, {})
    with _QUEUES_LOCK:
        extra = list(_QUEUES.items())
    for name, fn in extra:
        snap['queues'][name] = _int(fn)
    if call:
        snap['call'] = str(call)[:TEXT_MAX]
    return snap


def format_text(snap: dict) -> str:
    """ readable table of a snapshot (CLI, log) """
    lines = [f"PoPT {snap.get('ver', '')} dump {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(snap.get('ts', 0)))}"]
    lines.append('Port Name         Typ        Run State        Retr Conn UnProto Digi')
    for p in snap.get('ports', []):
        lines.append(f"{p['port']!s:>4} {p['name']!s:<12.12} {p['typ']!s:<10.10} {('yes' if p['running'] is True else 'no'):<3} "
                     f"{p['state']!s:<12.12} {p['retries']!s:>4} {p['conns']!s:>4} {p['unproto_q']!s:>7} {p['digi_q']!s:>4}")
    lines.append(f"Connections: {snap.get('conns_total', 0)}  L4: {snap.get('l4_sessions', 0)}")
    lines.append('  Ch Port My        To        State        VS VR UnAck/K 2Send TxRaw  T1    N2     IRTT')
    for c in snap.get('conns', []):
        lines.append(f"{c['ch']!s:>4} {c['port']!s:>4} {c['my']!s:<9.9} {c['to']!s:<9.9} {c['state_name']!s:<12.12} "
                     f"{c['vs']!s:>2} {c['vr']!s:>2} {c['unack']!s:>3}/{c['maxframe']!s:<3} {c['tx_2send']!s:>5} "
                     f"{c['tx_raw_bytes']!s:>5} {c['t1_s']!s:>5} {c['n2']!s:>2}/{c['n2_max']!s:<3} {c['irtt']!s:>6}")
    proc = snap.get('proc') or {}
    if proc:
        lines.append('Process: ' + ', '.join(f'{k}={proc.get(k, UNKNOWN)}' for k in ('rss_kb', 'hwm_kb', 'threads',
                                                                                    'py_threads', 'fds')))
    queues = snap.get('queues', {})
    if queues:
        lines.append('Queues: ' + ', '.join(f'{k}={v}' for k, v in sorted(queues.items())))
    return '\n'.join(lines)


# ------------------------------------------------------------------ D2c periodic file
def dump_cfg() -> tuple:
    """ (on, interval minutes) from log_cfg; off on any error """
    try:
        from cfg.popt_config import POPT_CFG
        from cfg.logger_config import normalize_logging_cfg
        cfg = normalize_logging_cfg(POPT_CFG.get_logging_cfg())
        return bool(cfg.get('dump_on', False)), int(cfg.get('dump_min', 60))
    except Exception:       # no config yet (early start, tests): the dump stays off
        return False, 60


def _private(path: str):
    try:
        os.chmod(path, 0o600)
    except OSError:         # e.g. a file system without modes (FAT): the dump holds no secrets anyway
        pass


class DumpFile:
    """ popt_dump.jsonl: one JSON line per dump, size capped and rotated, 0600 """
    def __init__(self, path: str = '', max_bytes: int = DUMP_MAX_MB * 1024 * 1024, files: int = DUMP_FILES):
        self.path = path or os.path.join(CFG_logging_path, DUMP_FILE)
        self._max_bytes = int(max_bytes)
        self._files = max(1, int(files))
        self._handler = None
        self._lock = threading.Lock()

    def _open(self):
        if self._handler is None:
            self._handler = PrivateRotatingFileHandler(
                self.path, mode='a', maxBytes=self._max_bytes, backupCount=self._files - 1,
                encoding='utf-8', delay=False)
            self._handler.setFormatter(logging.Formatter('%(message)s'))
            _private(self.path)
        return self._handler

    def write(self, snap: dict):
        line = json.dumps(snap, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
        with self._lock:
            handler = self._open()
            record = logging.makeLogRecord({'msg': line, 'levelno': logging.INFO, 'levelname': 'INFO'})
            if handler.shouldRollover(record):
                handler.doRollover()
                _private(self.path)
            handler.stream.write(line + '\n')
            handler.flush()

    def close(self):
        with self._lock:
            if self._handler is not None:
                self._handler.close()
                self._handler = None


class PeriodicDump:
    """ D2c: tick() from the core tasker (may be the Tk thread): checks the time only and starts one helper
    thread that takes the snapshot and writes the line. A run still going: nothing new is started. """
    def __init__(self, popt_handler, clock=time.monotonic, cfg_fn=None, dump_file: DumpFile = None):
        self._popt_handler = popt_handler
        self._clock = clock
        self._cfg_fn = cfg_fn
        self._file = dump_file
        self._next = 0.0                # monotonic time of the next run, 0 = at the next tick
        self._thread = None
        self.runs = 0

    def tick(self) -> bool:
        """ True if a run was started """
        try:
            on, minutes = (self._cfg_fn or dump_cfg)()
            if not on:
                self._next = 0.0        # switched on later: first dump right away
                return False
            now = self._clock()
            interval = max(1, int(minutes)) * 60
            # a shorter interval set in the settings counts from now, not after the old one (audit R42 B10)
            self._next = min(self._next, now + interval)
            if now < self._next or (self._thread is not None and self._thread.is_alive()):
                return False
            self._next = now + interval
            self._thread = threading.Thread(target=self.run_once, name='PoPT-Dump', daemon=True)
            self._thread.start()
            return True
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'station_dump_tick', f'Dump: not started: {ex!r}')
            return False

    def run_once(self):
        try:
            if self._file is None:
                self._file = DumpFile()
            self._file.write(snapshot_all(self._popt_handler))
            self.runs += 1
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'station_dump_write', f'Dump: {DUMP_FILE} not written: {ex!r}')

    def join(self, timeout: float = 5.0):
        th = self._thread
        if th is not None:
            th.join(timeout)

    def close(self):
        self.join()
        if self._file is not None:
            self._file.close()
