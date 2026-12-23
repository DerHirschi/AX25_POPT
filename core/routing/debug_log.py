"""
Routing debug log (data/logs/routing.log): lets a sysop send what happened on a foreign
host, see also core/routing/debug_bundle.py.

Loggers:
    Routing.<category>    one per area, see CATEGORIES. Level INFO by default; DEBUG when the
                          category is switched on (config routing['debug']['categories'],
                          CLI ROUTING DEBUG, GUI, or env POPT_ROUTING_DEBUG=all|l3,l4,...).
    Routing.frame         every interlink frame of the trace ring buffer as one decoded line
                          plus hex (only with frames on, optionally only some calls).
    Routing.status        every status_min minutes a status block (all links, counters, queue,
                          check, autorouting), see RoutingEngine._log_status.
    Routing.error         ERROR/CRITICAL records of the main PoPT log that come from routing code
                          (or whose traceback runs through it), copied with traceback.
    Routing.mark          sysop marks (CLI ROUTING DEBUG MARK <text>) to find a moment again.
Every routing change log entry (RoutingDB.log_change) is written here as well, so the
file is a time line of links, nodes, circuits, checks and config changes.

Output:
    - routing.log, rotated by size (log_mb x log_files), never more than that on disk;
    - WARNING and above also go to the main PoPT log (popt*.log and console).

Thread model: any thread may log. Records go through a queue to one listener thread that
formats them (frame decoding included) and writes the file, so the routing worker never
waits for the disk or for decoding. The file is only opened by start() (PoPT core); tests
and tools without a core get no routing.log, their warnings still reach the main log.
"""
from __future__ import annotations
import copy
import logging
import logging.handlers
import os
import queue
import threading

from cfg.constant import CFG_logging_path
from cfg.log_files import PrivateRotatingFileHandler

ROOT = 'Routing'
LOG_FILE = 'routing.log'
ENV_DEBUG = 'POPT_ROUTING_DEBUG'
CATEGORIES = ('link', 'l3', 'l4', 'nrr', 'check', 'ip', 'cfg', 'worker')
FRAME = 'frame'
# (default, low, high)
DEBUG_LIMITS = dict(log_mb=(5, 1, 100), log_files=(5, 1, 50), status_min=(15, 0, 1440))
# source files whose errors are copied from the main log into routing.log
ROUTING_CODE = (os.sep.join(('core', 'routing', '')), os.sep.join(('ax25', 'ax25_netrom', '')),
                os.sep.join(('gui', 'routing', '')), 'cli_cmd_routing.py', 'cli_cmd_ip.py')
MARK_MAX = 200
DEBUG_SWITCHES = dict(frames=False, anonymize=True)
FORMAT = '%(asctime)s.%(msecs)03d %(levelname).1s [%(threadName)s] %(name)s: %(message)s'
DATEFMT = '%Y-%m-%d %H:%M:%S'

# change log kind -> (category, level). rtt and route+/route- are very frequent in a live
# network: only with debug on.
CHANGE_KINDS = {
    'link': ('link', logging.INFO), 'type': ('link', logging.INFO), 'clear': ('link', logging.INFO),
    'rtt': ('link', logging.DEBUG),
    'node+': ('l3', logging.INFO), 'node-': ('l3', logging.INFO),
    'route+': ('l3', logging.DEBUG), 'route-': ('l3', logging.DEBUG), 'best': ('l3', logging.DEBUG),
    'l4': ('l4', logging.INFO), 'nrr': ('nrr', logging.INFO), 'check': ('check', logging.INFO),
    'cfg': ('cfg', logging.INFO), 'ip': ('ip', logging.INFO),
}


def getNew_debug_cfg() -> dict:
    cfg = {key: value[0] for key, value in DEBUG_LIMITS.items()}
    cfg.update(DEBUG_SWITCHES)
    cfg.update(categories=[], frame_calls=[])
    return cfg


def normalize_debug_cfg(debug) -> dict:
    debug = debug if isinstance(debug, dict) else {}
    result = getNew_debug_cfg()
    for key, (default, low, high) in DEBUG_LIMITS.items():
        try:
            value = int(debug.get(key, default))
        except (TypeError, ValueError):
            value = default
        result[key] = max(low, min(high, value))
    for key, default in DEBUG_SWITCHES.items():
        result[key] = bool(debug.get(key, default))
    result['categories'] = [c for c in CATEGORIES if c in set(debug.get('categories', []) or [])]
    calls = set()
    for call in list(debug.get('frame_calls', []) or []):
        call = str(call or '').strip().upper()
        if call:
            calls.add(call)
    result['frame_calls'] = sorted(calls)
    return result


def env_categories(value: str | None = None) -> set:
    """POPT_ROUTING_DEBUG: 'all', or a list like 'l3,l4,frame'. Adds to the config."""
    value = os.environ.get(ENV_DEBUG, '') if value is None else value
    words = {w.strip().lower() for w in value.replace(';', ',').replace(' ', ',').split(',') if w.strip()}
    if 'all' in words or '1' in words:
        return set(CATEGORIES) | {FRAME}
    return words & (set(CATEGORIES) | {FRAME})


def get(category: str) -> logging.Logger:
    return logging.getLogger(f'{ROOT}.{category}')


class _ForwardWarnings(logging.Handler):
    """WARNING and above also into the main PoPT log (file + console)."""
    def __init__(self):
        super().__init__(logging.WARNING)

    def emit(self, record):
        try:
            logging.getLogger('PoPT').handle(record)
        except Exception:
            self.handleError(record)


def is_routing_record(record: logging.LogRecord) -> bool:
    """Error of routing code: logged there, or its traceback runs through it."""
    if any(part in (record.pathname or '') for part in ROUTING_CODE):
        return True
    tb = record.exc_info[2] if record.exc_info else None
    while tb is not None:
        if any(part in tb.tb_frame.f_code.co_filename for part in ROUTING_CODE):
            return True
        tb = tb.tb_next
    return any(part.replace(os.sep, '/') in (record.exc_text or '').replace(os.sep, '/')
               for part in ROUTING_CODE)


class _MirrorErrors(logging.Handler):
    """On the main PoPT logger: copies ERROR and above from routing code into routing.log, so
    one file holds the time line and the traceback. Records that came from the Routing loggers
    (_ForwardWarnings) are skipped: no loop, no double lines."""
    def __init__(self, sink):
        super().__init__(logging.ERROR)
        self._sink = sink

    def emit(self, record):
        try:
            if record.name.startswith(ROOT) or not is_routing_record(record):
                return
            mirror = copy.copy(record)
            mirror.name = f'{ROOT}.error'
            mirror.msg = f'[{record.name} {os.path.basename(record.pathname or "?")}:{record.lineno}] ' \
                         f'{record.getMessage()}'
            mirror.args = None
            self._sink.handle(mirror)
        except Exception:
            self.handleError(record)


class _DeferredQueueHandler(logging.handlers.QueueHandler):
    """Formatting happens in the listener thread (frame decoding costs CPU). Messages and
    args are immutable (str/bytes/_FrameText); a traceback is rendered here, at once."""
    def prepare(self, record):
        if record.exc_info:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.exc_info = None
        return record


class _FrameText:
    """Lazy text of one trace frame: decoded only when the listener writes it."""
    __slots__ = ('direction', 'call', 'port', 'frame', 'size')

    def __init__(self, direction, call, port, frame, size):
        self.direction, self.call, self.port, self.frame, self.size = direction, call, port, frame, size

    def __str__(self):
        from core.routing.frame_text import describe
        size = self.size if self.size is not None else len(self.frame)
        return (f'{self.direction:<5} {self.call:<9} p{self.port} len={size} '
                f'{describe(self.direction, self.frame)} | {bytes(self.frame[:64]).hex()}')


class RoutingDebugLog:
    """Module singleton LOG. configure() and start() may be called from any thread."""
    def __init__(self, path: str | None = None):
        self._lock = threading.Lock()
        self._root = logging.getLogger(ROOT)
        self._root.setLevel(logging.DEBUG)
        self._root.propagate = False
        if not any(isinstance(h, _ForwardWarnings) for h in self._root.handlers):
            self._root.addHandler(_ForwardWarnings())
        self._queue = queue.SimpleQueue()
        self._queue_handler = _DeferredQueueHandler(self._queue)
        self._mirror = _MirrorErrors(self._queue_handler)
        self._file = None
        self._listener = None
        self._file_size = None
        self.path = path or os.path.join(CFG_logging_path, LOG_FILE)
        self.cfg = getNew_debug_cfg()
        self.env = env_categories()
        self.frames_on = False                 # read without lock by the worker (trace())
        self.last_bundle = ''                  # path of the last debug bundle (CLI/GUI)
        self._frame_calls = frozenset()
        self._apply_levels()

    # ---------------------------------------------------------------- config
    def enabled_categories(self) -> set:
        return set(self.cfg.get('categories', [])) | (self.env & set(CATEGORIES))

    def configure(self, debug: dict):
        with self._lock:
            self.cfg = normalize_debug_cfg(debug)
            self._apply_levels()
            if self._file is not None and self._file_size != (self.cfg['log_mb'], self.cfg['log_files']):
                self._open_file()

    def _apply_levels(self):
        on = self.enabled_categories()
        for cat in CATEGORIES:
            get(cat).setLevel(logging.DEBUG if cat in on else logging.INFO)
        frames = bool(self.cfg.get('frames')) or FRAME in self.env
        get(FRAME).setLevel(logging.DEBUG if frames else logging.WARNING)
        self._frame_calls = frozenset(self.cfg.get('frame_calls', []))
        self.frames_on = frames

    # ---------------------------------------------------------------- file
    def start(self):
        """PoPT core: open routing.log (rotating) and start the writer thread."""
        with self._lock:
            if self._file is None:
                self._open_file()
            main = logging.getLogger('PoPT')
            if self._mirror not in main.handlers:
                main.addHandler(self._mirror)
        get('cfg').info(f'routing debug log started: debug={sorted(self.enabled_categories()) or "-"} '
                        f'frames={self.frames_on} env={os.environ.get(ENV_DEBUG, "") or "-"}')

    def _open_file(self):
        os.makedirs(os.path.dirname(self.path) or '.', exist_ok=True)
        handler = PrivateRotatingFileHandler(
            self.path, maxBytes=self.cfg['log_mb'] * 1024 * 1024, backupCount=self.cfg['log_files'],
            encoding='utf-8')
        handler.setFormatter(logging.Formatter(FORMAT, DATEFMT))
        if self._listener is not None:
            self._listener.stop()
        if self._file is not None:
            self._file.close()
        else:
            self._root.addHandler(self._queue_handler)
        self._file = handler
        self._file_size = (self.cfg['log_mb'], self.cfg['log_files'])
        self._listener = logging.handlers.QueueListener(self._queue, handler, respect_handler_level=False)
        self._listener.start()
        if self._listener._thread is not None:
            self._listener._thread.name = 'RoutingLogWriter'

    def stop(self):
        """Never raises: on a full disk the last flush fails (OSError), the handlers go anyway (CORE>NETROM-12)."""
        with self._lock:
            logging.getLogger('PoPT').removeHandler(self._mirror)
            if self._listener is not None:
                try:
                    self._listener.stop()       # writes what is still queued
                except OSError as ex:
                    logging.getLogger('PoPT').warning(f'Routing debug log: last write failed on stop: {ex}')
                self._listener = None
            if self._file is not None:
                self._root.removeHandler(self._queue_handler)
                try:
                    self._file.close()
                except OSError as ex:
                    logging.getLogger('PoPT').warning(f'Routing debug log: close failed on stop: {ex}')
                self._file = None

    @property
    def active(self) -> bool:
        return self._file is not None

    def files(self) -> list:
        """routing.log and its rotated copies, newest first."""
        names = [self.path] + [f'{self.path}.{n}' for n in range(1, self.cfg['log_files'] + 1)]
        return [n for n in names if os.path.exists(n)]

    def flush(self):
        """Debug bundle: write what is queued (stop and restart the listener)."""
        with self._lock:
            if self._listener is not None:
                self._listener.stop()
                self._listener.start()
                if self._listener._thread is not None:
                    self._listener._thread.name = 'RoutingLogWriter'
                self._file.flush()

    # ---------------------------------------------------------------- hooks
    def change(self, kind: str, text: str):
        """RoutingDB.log_change(): every change log entry."""
        cat, level = CHANGE_KINDS.get(kind, ('l3', logging.INFO))
        logger = get(cat)
        if logger.isEnabledFor(level):
            logger.log(level, '%s: %s', kind, text)

    def mark(self, text: str, by: str = '') -> str:
        """Sysop mark (CLI ROUTING DEBUG MARK): a line that is easy to find (grep MARK)."""
        text = ' '.join(str(text or '').split())[:MARK_MAX] or '-'
        line = f'===== MARK {by or "-"}: {text} ====='
        get('mark').info(line)
        return line

    def frame(self, direction: str, call: str, port: int, frame: bytes, size=None):
        """Engine.trace(): only called while frames_on."""
        if self._frame_calls and call not in self._frame_calls:
            return
        get(FRAME).debug('%s', _FrameText(direction, call, port, bytes(frame), size))

    @staticmethod
    def get_logger(category: str) -> logging.Logger:
        return get(category)

    def status(self) -> dict:
        return dict(file=self.path if self.active else '', categories=sorted(self.enabled_categories()),
                    env=sorted(self.env), frames=self.frames_on, frame_calls=sorted(self._frame_calls),
                    log_mb=self.cfg['log_mb'], log_files=self.cfg['log_files'],
                    status_min=self.cfg['status_min'],
                    anonymize=self.cfg['anonymize'], last_bundle=self.last_bundle)


LOG = RoutingDebugLog()
