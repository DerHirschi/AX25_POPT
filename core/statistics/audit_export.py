"""
    PoPT - audit export without GUI (PRIO 71 / U8): the event list of the audit area and the cleaned log ring
    as lines for a sysop CLI command (recent_lines) and as a rotating file (AuditFileExport).

    Nothing confidential in plain text: log ring texts are cleaned when they are taken (log_ring.scrub); event
    texts are cleaned the same way here. CLI lines are ASCII and at most LINE_MAX characters.

    Settings: POPT_CFG key 'stat_audit_export' (dict, all keys optional, see DEFAULTS); without the key the
    file export is off. Read at start (StatisticsHub): a change takes effect after a restart.

    Core module: no Tk, Python >= 3.8.
"""
import logging
import os
import threading
import time
import unicodedata
from datetime import datetime

from cfg.log_files import open_private
from core.statistics import audit
from core.statistics.log_ring import get_ring, scrub

LINE_MAX = 79                   # CLI output width (tests/test_cli_output_width.py)
LINES_MAX = 200                 # most lines one CLI call returns
FILE_NAME = 'audit_export.log'
LOG_AREA = 'logs'               # provider id of core/statistics/log_provider.py: area filter for the ring lines
DEFAULTS = {
    'enabled': False,           # file export on/off
    'max_kb': 1024,             # size of the file before it rotates
    'backups': 3,               # rotated files kept (.1 .. .n)
    'period_s': 60,             # write every n seconds
    'severities': ['alarm', 'warn'],    # events written ('info' only on request: many lines)
    'log': True,                # also write the log ring (WARNING and worse)
}
ROTATE_RETRY_S = 60.0           # rotation failed (Windows: file held open by an editor/scanner): append, retry then
LIMITS = {'max_kb': (16, 65536), 'backups': (1, 9), 'period_s': (10, 3600)}
SEV_CHAR = {'alarm': 'A', 'warn': 'W', 'info': 'I'}
_FOLD = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss', '–': '-', '—': '-',
         '…': '...', '→': '->', '≥': '>=', '≤': '<=', '∞': 'inf'}


def export_cfg(raw) -> dict:
    """ settings from the config value (None or a dict), unknown keys ignored, numbers clamped """
    cfg = dict(DEFAULTS)
    if isinstance(raw, dict):
        for key in DEFAULTS:
            if key in raw:
                cfg[key] = raw[key]
    for key, (low, high) in LIMITS.items():
        try:
            cfg[key] = min(high, max(low, int(cfg[key])))
        except (TypeError, ValueError):
            cfg[key] = DEFAULTS[key]
    sev = cfg['severities'] if isinstance(cfg['severities'], (list, tuple)) else DEFAULTS['severities']
    cfg['severities'] = [s for s in audit.AUDIT_SEVERITIES if s in sev] or list(DEFAULTS['severities'])
    cfg['enabled'] = bool(cfg['enabled'])
    cfg['log'] = bool(cfg['log'])
    return cfg


def ascii_text(text) -> str:
    """ 7-bit text: umlauts spelled out, other letters without accents, the rest '?' """
    out = []
    for char in str(text or ''):
        if ord(char) < 128:
            out.append(char)
        elif char in _FOLD:
            out.append(_FOLD[char])
        else:
            base = unicodedata.normalize('NFKD', char).encode('ascii', 'ignore').decode('ascii')
            out.append(base or '?')
    return ''.join(out)


def _stamp(ts) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime('%Y-%m-%d %H:%M:%S')
    except (TypeError, ValueError, OverflowError, OSError):
        return '????-??-?? ??:??:??'


def event_line(provider_id: str, ev, tr) -> str:
    """ 'time S area: text' - S = A(larm) W(arn) I(nfo); text cleaned (no hosts, secrets) """
    sev = SEV_CHAR[audit.severity(ev)]
    text = scrub(audit.event_text(ev, tr), max_len=400)
    return f'{_stamp(ev.ts)} {sev} {provider_id}: {text}'


def log_line(entry) -> str:
    """ log ring entry (ts, levelno, source, text, repeat): 'time E|W source: text (xN)' """
    ts, level, source, text, repeat = entry
    lvl = 'E' if int(level) >= logging.ERROR else 'W'
    more = f' (x{int(repeat)})' if int(repeat or 1) > 1 else ''
    return f'{_stamp(ts)} {lvl} log/{source}: {text or "-"}{more}'


def _events(hub, start: float, end: float) -> list:
    try:
        return list(hub.events(start, end) or [])
    except Exception:       # a provider failing must not break the export (the hub logs throttled itself)
        return []


def collect_lines(hub, start: float, end: float, tr, severities=audit.DEFAULT_SEVERITIES, text: str = '',
                  area_ids=None, with_log: bool = True, ring=None) -> list:
    """ [(ts, line)] oldest first: events of the hub (filters as in the audit list) and log ring entries
    (WARNING = warn, ERROR and worse = alarm; area of the log provider, LOG_AREA) """
    events = audit.filter_events(_events(hub, start, end) if hub is not None else [], severities,
                                 area_ids, text, tr) if severities else []
    out = [(ev.ts, event_line(pid, ev, tr)) for pid, ev in events]
    ring = get_ring() if ring is None else ring
    if with_log and ring is not None and (not area_ids or LOG_AREA in area_ids):
        needle = str(text or '').strip().lower()
        for entry in ring.entries(start, end):
            sev = 'alarm' if int(entry[1]) >= logging.ERROR else 'warn'
            if sev not in (severities or ()):
                continue
            line = log_line(entry)
            if needle and needle not in line.lower():
                continue
            out.append((entry[0], line))
    out.sort(key=lambda item: item[0])
    return out


def recent_lines(hub, tr, n: int = 20, hours: float = 24.0, severities=audit.DEFAULT_SEVERITIES, text: str = '',
                 area_ids=None, with_log: bool = True, now: float = None, ring=None) -> list:
    """ for a sysop CLI command: the last n lines (at most LINES_MAX) of the last hours, ASCII, each at most
    LINE_MAX characters (longer ones cut with '~'), oldest first """
    now = time.time() if now is None else float(now)
    n = max(1, min(LINES_MAX, int(n or 20)))
    lines = collect_lines(hub, now - float(hours) * 3600.0, now + 1.0, tr, severities, text, area_ids, with_log,
                          ring)
    out = []
    for _ts, line in lines[-n:]:
        line = ascii_text(line)
        out.append(line if len(line) <= LINE_MAX else line[:LINE_MAX - 1] + '~')
    return out


class AuditFileExport:
    """ writes new events and log ring entries every period_s to data/logs/audit_export.log, rotated at
    max_kb (backups kept). Events of a running hour (providers counting per hour, ts on the full hour) are
    written once the hour is over, so their count is final; every line once. """
    KEEP_S = 3 * 3600.0         # written lines remembered this long (events may come late)

    def __init__(self, hub, cfg: dict, path: str, tr=lambda key: key, clock=time.time, ring=None):
        self.hub = hub
        self.cfg = export_cfg(cfg)
        self.path = path
        self._tr = tr
        self._clock = clock
        self._ring = ring
        self._written = {}          # line key -> ts
        self._log_after = clock()   # log ring entries newer than this
        self._since = clock()       # events from start on (no backlog of older hours)
        self._stop = threading.Event()
        self._thread = None
        self.errors = 0
        self._rotate_retry_at = 0.0     # monotonic time before which no new rotation is tried (LOGS>STATISTIK-6)

    # ---------------------------------------------------------------- one round
    def tick(self) -> int:
        """ write what is new; returns the number of lines written """
        now = self._clock()
        start = max(self._since, now - self.KEEP_S)
        lines = []
        hour = now - now % 3600.0
        for pid, ev in audit.filter_events(_events(self.hub, start, now + 1.0), self.cfg['severities']):
            if ev.ts % 3600.0 == 0 and ev.ts >= hour:
                continue                    # hourly count still running
            key = (pid, ev.kind, ev.ts, ev.entity_id, ev.title_key, repr(sorted((ev.args or {}).items())))
            if key in self._written:
                continue                    # checked before formatting: scrub() only for new lines
            self._written[key] = ev.ts
            lines.append((ev.ts, event_line(pid, ev, self._tr)))
        ring = get_ring() if self._ring is None else self._ring
        if self.cfg['log'] and ring is not None:
            for entry in ring.entries(self._log_after, now + 1.0):
                if entry[0] > self._log_after:
                    lines.append((entry[0], log_line(entry)))
            self._log_after = max([self._log_after] + [e[0] for e in ring.entries(self._log_after, now + 1.0)])
        for key in [k for k, ts in self._written.items() if ts < now - self.KEEP_S]:
            del self._written[key]
        if not lines:
            return 0
        lines.sort(key=lambda item: item[0])
        self._write([line for _ts, line in lines])
        return len(lines)

    def _write(self, lines):
        data = ''.join(line.replace('\n', ' ').replace('\r', ' ') + '\n' for line in lines).encode('utf-8')
        try:
            folder = os.path.dirname(self.path)
            if folder:
                os.makedirs(folder, exist_ok=True)
            if (os.path.exists(self.path) and os.path.getsize(self.path) + len(data) > self.cfg['max_kb'] * 1024
                    and time.monotonic() >= self._rotate_retry_at):
                try:
                    self._rotate()
                except OSError:
                    # a locked file (Windows: PermissionError) must not cost the block: append to the big file,
                    # try the rotation again in ROTATE_RETRY_S (like cfg/log_files.PrivateRotatingFileHandler)
                    self.errors += 1
                    self._rotate_retry_at = time.monotonic() + ROTATE_RETRY_S
            with open_private(self.path, 'ab') as out:     # owner-only (B-0481)
                out.write(data)
        except OSError:
            self.errors += 1        # disk full / no rights: never raise in the export thread, never log (ring)

    def _rotate(self):
        backups = self.cfg['backups']
        oldest = f'{self.path}.{backups}'
        if os.path.exists(oldest):
            os.remove(oldest)
        for idx in range(backups - 1, 0, -1):
            src = f'{self.path}.{idx}'
            if os.path.exists(src):
                os.replace(src, f'{self.path}.{idx + 1}')
        os.replace(self.path, f'{self.path}.1')

    # ---------------------------------------------------------------- thread
    def start(self, thread_manager=None):
        self._thread = threading.Thread(target=self._run, name='AuditExport', daemon=True)
        registered = False
        if thread_manager is not None and hasattr(thread_manager, 'add_thread'):
            registered = thread_manager.add_thread(self._thread) is True          # starts the thread
        if not registered and not self._thread.is_alive():
            self._thread.start()

    def stop(self, timeout: float = 2.0):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def _run(self):
        while not self._stop.wait(self.cfg['period_s']):
            try:
                self.tick()
            except Exception:       # never end the thread; never log here (the log would come back as entry)
                self.errors += 1
        try:
            self.tick()             # what came in since the last round
        except Exception:           # at stop: never raise, never log (the log would come back as entry)
            self.errors += 1


def maybe_start(hub, popt_core=None):
    """ StatisticsHub: start the file export if the config switches it on; returns it or None """
    try:
        from cfg.constant import CFG_logging_path
        from cfg.popt_config import POPT_CFG
        cfg = export_cfg(POPT_CFG.get_CFG_by_key('stat_audit_export'))
    except Exception:       # tests / tools without the PoPT config: no export
        return None
    if not cfg['enabled']:
        return None
    try:
        from fnc.str_fnc import get_strTab
        tr = get_strTab                 # English (lang_index 1): the file is read on the node, any language
    except ImportError:             # tools without the string tables: the keys stay
        tr = str
    export = AuditFileExport(hub, cfg, os.path.join(CFG_logging_path, FILE_NAME), tr=tr)
    export.start(getattr(popt_core, 'thread_manager', None))
    return export
