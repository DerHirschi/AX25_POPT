"""
External process manager (DEV-Direwolf, PLAN_PROTOKOLL §3.5, variant C).

Generic, Tk-free manager for helper programs PoPT starts itself
(Dire Wolf first; later soundmodem, rigctld, kissattach ...).

* Start:   subprocess.Popen(argv, shell=False) - never a shell, never sudo.
           stdout+stderr go through one reader thread into a ring buffer.
* Ready:   optional TCP probe (host, port). Only when the program accepts
           connections the instance counts as ready (port_manager waits for it).
           If the port is already taken before the start, another program
           ("foreign instance") runs there: PoPT starts nothing, only connects.
* Watch:   tick() (own supervisor thread or a core task) checks the process.
           Exit with error -> restart after 5 / 10 / 30 / 60 s, at most
           5 restarts in 10 min, then state 'given_up'.
* Stop:    terminate() -> wait 5 s -> kill(). At PoPT exit only instances that
           PoPT started itself are ended (user decision P-15).

States:
    stopped   not running (never started or stopped by the user)
    starting  process started, not ready yet
    running   process runs (and accepts connections if a probe is set)
    stopping  terminate sent, waiting for the end
    exited    process ended with exit code 0 - no restart
    crashed   ended with an error, restart pending (next_restart_at)
    given_up  too many restarts in the window, needs a manual (re)start
    foreign   port taken by a program PoPT did not start
    failed    start not possible (program missing, no permission ...)

Threads and listeners (DEV-Core review R1/R2):
    The instance lock is never held over slow calls (TCP probe, Popen, wait).
    Log and state listeners run in the reader thread (one per process), the
    supervisor thread or the caller's thread, partly while the instance lock
    is held. Listeners must not block and must NEVER touch Tk: a GUI only
    queues the event and reads snapshot()/get_log() in its own thread
    (e.g. via after()).

Foreign instance (review R3): if PoPT crashed or was killed, a Dire Wolf it had
started keeps running. At the next start it is found on its port and used as
'foreign' - PoPT never ends it. snapshot()['note'] says so. (Later: PID file.)

No Tk dependency; stdlib plus core.statistics.hourly (Tk-free, stdlib only) (Python >= 3.8).
"""
import math
import os
import signal
import socket
import subprocess
import threading
import time
from collections import deque
from typing import Callable, Dict, List, NamedTuple, Optional

from cfg.logger_config import logger
from core.statistics.hourly import HourlyCounters

STATE_STOPPED  = 'stopped'
STATE_STARTING = 'starting'
STATE_RUNNING  = 'running'
STATE_STOPPING = 'stopping'
STATE_EXITED   = 'exited'
STATE_CRASHED  = 'crashed'
STATE_GIVEN_UP = 'given_up'
STATE_FOREIGN  = 'foreign'
STATE_FAILED   = 'failed'

ALL_STATES = (STATE_STOPPED, STATE_STARTING, STATE_RUNNING, STATE_STOPPING, STATE_EXITED,
              STATE_CRASHED, STATE_GIVEN_UP, STATE_FOREIGN, STATE_FAILED)
# States in which PoPT owns a living process (or is about to restart it)
ACTIVE_STATES = (STATE_STARTING, STATE_RUNNING, STATE_STOPPING, STATE_CRASHED)

# Factory values; every instance may set its own (ExtProcessSpec, user rule B-0141 'all adjustable')
RESTART_BACKOFF  = (5.0, 10.0, 30.0, 60.0)    # s, index = restarts in the window
RESTART_MAX      = 5                          # restarts ...
RESTART_WINDOW   = 600.0                      # ... within 10 min
READY_TIMEOUT    = 10.0                       # s, wait for the TCP port
STOP_TIMEOUT     = 5.0                        # s, terminate -> kill (DEV-Core deadline)
STOP_TIMEOUT_MAX = 30.0
RESTART_WAIT_MAX = 3600.0
RESTART_MAX_MAX  = 100
RESTART_WINDOW_MIN = 10.0
RESTART_WINDOW_MAX = 86400.0
LOG_LINES        = 500                        # ring buffer per instance
PROBE_TIMEOUT    = 0.5                        # s, one TCP connect
SUPERVISOR_POLL  = 0.5                        # s
READY_TIMEOUT_MIN = 1.0                       # s, allowed range of ready_timeout
READY_TIMEOUT_MAX = 120.0
LOG_LINE_READ    = 4096                       # bytes per readline (a line without newline cannot grow)
LOG_LINE_MAX     = 1000                       # characters kept per log line
LISTENER_ERROR_EVERY_S = 60.0                 # a failing log/state listener: one ERROR per minute and instance
# Level of an output line, set once when it is read (DW monitor sketch §5). Only a few general words, nothing taken
# from the programs' own texts; a line of PoPT itself starts with POPT_PREFIX.
LEVEL_INFO = 'info'
LEVEL_WARN = 'warn'
LEVEL_ERR  = 'err'
LEVEL_POPT = 'popt'
LEVELS     = (LEVEL_INFO, LEVEL_WARN, LEVEL_ERR, LEVEL_POPT)
POPT_PREFIX = '[PoPT]'
ERR_WORDS   = ('error', 'fatal', 'could not', 'cannot', "can't", 'failed', 'failure')
WARN_WORDS  = ('warning',)
KILL_WAIT        = 2.0                        # s, wait for the end after kill

FOREIGN_NOTE = ('program not started by PoPT (maybe left over from an earlier PoPT run); '
                'PoPT uses it but never ends it')
LEFTOVER_NOTE = ('left over from an earlier PoPT run (PID {pid}); '
                 'PoPT uses it but never ends it')


def tcp_probe(host: str, port: int, timeout: float = PROBE_TIMEOUT) -> bool:
    """ True if something accepts TCP connections on host:port """
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def check_ready_timeout(value) -> float:
    """ Finite number in READY_TIMEOUT_MIN..READY_TIMEOUT_MAX, else ValueError (review R17b D3: nan/inf) """
    try:
        val = float(value)
    except (TypeError, ValueError):
        raise ValueError("ready_timeout: number required")
    if isinstance(value, bool) or not math.isfinite(val) or not READY_TIMEOUT_MIN <= val <= READY_TIMEOUT_MAX:
        raise ValueError(f"ready_timeout: {READY_TIMEOUT_MIN:.0f}-{READY_TIMEOUT_MAX:.0f} s")
    return val


def _signal_group(proc, kill: bool):
    """ terminate/kill the whole process group of a real child (review R17b D1): a wrapper
        script or helper processes of the program end too. POSIX + real Popen only; the
        leader is not reaped yet (caller checked poll() is None), so its pid is still its pgid. """
    if os.name != 'nt' and isinstance(proc, subprocess.Popen):
        try:
            os.killpg(proc.pid, signal.SIGKILL if kill else signal.SIGTERM)
            return
        except ProcessLookupError:
            return
        except OSError:
            pass    # fall back to the single process
    if kill:
        proc.kill()
    else:
        proc.terminate()


def _finite(value, name, lo, hi) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name}: number required")
    try:
        val = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: number required")
    if not math.isfinite(val) or not lo <= val <= hi:
        raise ValueError(f"{name}: {lo:g}-{hi:g}")
    return val


def check_restart_params(backoff=RESTART_BACKOFF, restart_max=RESTART_MAX, window=RESTART_WINDOW,
                         stop_timeout=STOP_TIMEOUT, min_wait: float = 0.1):
    """ Normalized (backoff tuple, max, window, stop_timeout) or ValueError """
    if isinstance(backoff, (str, bytes)) or not isinstance(backoff, (list, tuple)) or not 1 <= len(backoff) <= 8:
        raise ValueError("restart_backoff: list of 1-8 waits (s)")
    waits = tuple(_finite(w, 'restart_backoff', min_wait, RESTART_WAIT_MAX) for w in backoff)
    if isinstance(restart_max, bool) or not isinstance(restart_max, int) or not 1 <= restart_max <= RESTART_MAX_MAX:
        raise ValueError(f"restart_max: 1-{RESTART_MAX_MAX}")
    win = _finite(window, 'restart_window', RESTART_WINDOW_MIN, RESTART_WINDOW_MAX)
    stop = _finite(stop_timeout, 'stop_timeout', 1.0, STOP_TIMEOUT_MAX)
    return waits, restart_max, win, stop


def missing_file(paths) -> Optional[OSError]:
    """ None if every path is a readable file, else the error (start not possible) """
    for path in paths:
        try:
            if not os.path.isfile(path):
                raise FileNotFoundError(f"file not found: {path}")
            with open(path, 'rb'):
                pass
        except OSError as ex:
            return ex
    return None


class _ErrorThrottle:
    """ one log entry per key and period (B-0318): a listener that fails on every line must not flood the log """
    def __init__(self, every_s: float = LISTENER_ERROR_EVERY_S):
        self._every = float(every_s)
        self._lock = threading.Lock()
        self._next = {}
        self._skipped = {}

    def ready(self, key, now: float) -> int:
        """ -1 = not now (counted); else how many were left out since the last one """
        with self._lock:
            if now < self._next.get(key, -math.inf):
                self._skipped[key] = self._skipped.get(key, 0) + 1
                return -1
            self._next[key] = now + self._every
            return self._skipped.pop(key, 0)


def _log_listener_error(throttle: _ErrorThrottle, key: str, now: float, text: str):
    skipped = throttle.ready(key, now)
    if skipped >= 0:
        logger.error(text + (f" ({skipped} more left out)" if skipped else ''))


class ExtProcessSpec:
    """ What to start. Built by a profile (e.g. core/ext_process/direwolf.py) """
    def __init__(self,
                 name: str,
                 argv: List[str],
                 profile: str = '',
                 cwd: Optional[str] = None,
                 ready_host: str = '127.0.0.1',
                 ready_port: Optional[int] = None,
                 ready_timeout: float = READY_TIMEOUT,
                 autostart: bool = False,
                 restart: bool = True,
                 env: Optional[Dict[str, str]] = None,
                 restart_backoff=RESTART_BACKOFF,
                 restart_max: int = RESTART_MAX,
                 restart_window: float = RESTART_WINDOW,
                 stop_timeout: float = STOP_TIMEOUT,
                 conf_key: str = '',
                 need_files=(),
                 start_fail_lines=(),
                 ):
        if not name or not isinstance(name, str):
            raise ValueError("ExtProcessSpec: name missing")
        if not argv or not isinstance(argv, (list, tuple)) or not all(isinstance(a, str) for a in argv):
            raise ValueError("ExtProcessSpec: argv must be a non-empty list of str")
        self.name          = name
        self.argv          = list(argv)
        self.profile       = profile
        self.cwd           = cwd
        self.ready_host    = ready_host or '127.0.0.1'
        self.ready_port    = int(ready_port) if ready_port else None
        self.ready_timeout = check_ready_timeout(ready_timeout)
        self.autostart     = bool(autostart)
        self.restart       = bool(restart)
        self.env           = dict(env) if env else None
        self.conf_key      = str(conf_key or '')   # e.g. digest of a generated conf: change = restart
        # files the program needs: checked before every start (a Dire Wolf without its conf runs with its own
        # defaults: default sound card, AGW 8000 and KISS 8001 on all interfaces - measured with 1.6)
        self.need_files    = tuple(str(f) for f in (need_files or ()))
        # start of an output line that means 'this start failed, the program runs on uselessly' (e.g. Dire
        # Wolf without its KISS port). Only while starting, only whole line starts: the program is ended and
        # counts as crashed (restart with backoff)
        self.start_fail_lines = tuple(str(t) for t in (start_fail_lines or ()) if t)
        (self.restart_backoff, self.restart_max,
         self.restart_window, self.stop_timeout) = check_restart_params(restart_backoff, restart_max,
                                                                        restart_window, stop_timeout)

    def key(self) -> tuple:
        """ Everything that matters for the running program (compare old/new config) """
        return (self.name, tuple(self.argv), self.profile, self.cwd, self.ready_host, self.ready_port,
                self.ready_timeout, self.autostart, self.restart, tuple(sorted((self.env or {}).items())),
                self.restart_backoff, self.restart_max, self.restart_window, self.stop_timeout, self.conf_key,
                self.need_files, self.start_fail_lines)


def line_level(line: str) -> str:
    """ LEVEL_* of one output line (case ignored); PoPT's own lines always LEVEL_POPT """
    if line.startswith(POPT_PREFIX):
        return LEVEL_POPT
    low = line.lower()
    if any(w in low for w in ERR_WORDS):
        return LEVEL_ERR
    if any(w in low for w in WARN_WORDS):
        return LEVEL_WARN
    return LEVEL_INFO


class LogEntry(NamedTuple):
    seq: int            # 1, 2, ... per instance, never reused
    gen: int            # generation of the process the line belongs to (0 = before the first start)
    level: str          # LEVEL_*
    text: str


class LogSlice(NamedTuple):
    """ Result of get_log_since(): new lines after a sequence number """
    next_seq: int       # pass this to the next call
    entries: tuple      # LogEntry, oldest first
    skipped: int        # lines the ring dropped before the caller could read them
    reset: bool         # the caller's number is unknown here (new instance): read from the start


class ExtProcessInstance:
    """ One managed program. All public methods are thread safe. """
    def __init__(self, spec: ExtProcessSpec,
                 clock: Callable[[], float] = time.monotonic,
                 probe: Callable[[str, int], bool] = tcp_probe,
                 popen=subprocess.Popen,
                 on_log: Optional[Callable[[str, str], None]] = None,
                 on_state: Optional[Callable[[str, str], None]] = None,
                 log_lines: int = LOG_LINES,
                 on_spawn: Optional[Callable[[str, int, str], None]] = None,
                 leftover_pid: Optional[int] = None,
                 ):
        self.spec       = spec
        self._on_spawn  = on_spawn        # (name, pid, argv0) after an own start, called without the lock
        self._leftover_pid = leftover_pid  # PID file: program of an earlier PoPT run still running
        self._clock     = clock
        self._probe     = probe
        self._popen     = popen
        self._err_throttle = _ErrorThrottle()
        self._on_log    = on_log
        self._on_state  = on_state
        self._lock      = threading.RLock()
        self._log       = deque(maxlen=int(log_lines))
        self._proc      = None
        self._reader    = None
        self._state     = STATE_STOPPED
        self._own       = False           # PoPT started the running process
        self._ready     = False
        self._started_at   = None
        self._ready_warned = False
        self._stop_requested = False
        self._stop_deadline  = None
        self._removed        = False    # remove_instance: never started again (a port init may still hold it)
        self._last_rc        = None
        self._last_error     = ''
        self._restart_times  = []         # clock() of automatic restarts in the window
        self._restarts_total = 0
        self._next_restart_at = None
        self._spawning       = False      # Popen/probe running outside the lock
        self._gen            = 0          # generation of the started process
        self._log_seq        = 0          # sequence number of the last output line (get_log_since)
        self._note           = ''         # hint for the status (e.g. foreign instance)

    # == Info
    @property
    def name(self):
        return self.spec.name

    @property
    def state(self):
        with self._lock:
            return self._state

    def is_own(self):
        with self._lock:
            return self._own

    def is_ready(self):
        with self._lock:
            return self._ready

    def get_pid(self):
        with self._lock:
            return self._proc.pid if self._proc is not None else None

    @property
    def generation(self) -> int:
        """ Counts the started processes (each spawn, manual or automatic, adds one) """
        with self._lock:
            return self._gen

    def get_log(self, last: Optional[int] = None) -> List[str]:
        with self._lock:
            lines = list(self._log)
        lines = [e.text for e in lines]
        if last is not None:
            return lines[-int(last):] if last > 0 else []
        return lines

    def get_log_since(self, seq: int = 0, limit: Optional[int] = None) -> LogSlice:
        """ Lines after sequence number seq (0 = all in the ring), at most limit of them (oldest first).
            For a monitor that only fetches what is new; get_log() stays for the full view. """
        with self._lock:
            entries = list(self._log)
            last = self._log_seq
        seq = int(seq)
        reset = seq > last or seq < 0
        if reset:
            seq = 0
        first = entries[0].seq if entries else last + 1
        skipped = max(0, first - seq - 1)
        new = entries[max(0, seq + 1 - first):]
        if limit is not None:
            new = new[:max(0, int(limit))]
        next_seq = new[-1].seq if new else max(seq, first - 1)
        return LogSlice(next_seq, tuple(new), skipped, reset)

    def snapshot(self) -> dict:
        """ Plain dict for GUI / CLI / PRP status (no objects) """
        with self._lock:
            now = self._clock()
            uptime = 0.0
            if self._started_at is not None and self._state in (STATE_STARTING, STATE_RUNNING):
                uptime = max(0.0, now - self._started_at)
            next_in = None
            if self._state == STATE_CRASHED and self._next_restart_at is not None:
                next_in = max(0.0, self._next_restart_at - now)
            return dict(
                name=self.spec.name,
                profile=self.spec.profile,
                state=self._state,
                own=self._own,
                ready=self._ready,
                pid=self._proc.pid if (self._proc is not None and self._own) else None,
                leftover_pid=self._leftover_pid if self._state == STATE_FOREIGN else None,
                uptime=uptime,
                last_rc=self._last_rc,
                last_error=self._last_error,
                restarts=self._restarts_total,
                restarts_window=len(self._restart_times),
                next_restart_in=next_in,
                ready_port=self.spec.ready_port,
                autostart=self.spec.autostart,
                note=self._note,
                restart_max=self.spec.restart_max,
                restart_window=self.spec.restart_window,
            )

    # == Control
    def start(self) -> str:
        """ Manual start (also leaves 'given_up'). Returns the new state. """
        with self._lock:
            if self._removed:
                logger.info(f"ExtProc {self.name}: removed, not started")
                return self._state
            if self._spawning or self._state in (STATE_STARTING, STATE_RUNNING, STATE_STOPPING):
                return self._state
            self._restart_times = []
            self._next_restart_at = None
        return self._spawn()

    def stop(self, timeout: Optional[float] = None, sleep=time.sleep) -> str:
        """ Blocking stop: terminate -> wait timeout (spec.stop_timeout) -> kill. Foreign programs are never touched. """
        self.begin_stop()
        deadline = self._clock() + float(self.spec.stop_timeout if timeout is None else timeout)
        while self.pending():
            if self._clock() >= deadline:
                self.force_stop()
                break
            sleep(0.05)
        self._wait_reader(1.0)
        return self.state

    def begin_stop(self):
        """ Non blocking: send terminate to an own process """
        with self._lock:
            self._stop_requested = True
            self._next_restart_at = None
            if self._state in (STATE_CRASHED, STATE_GIVEN_UP, STATE_EXITED, STATE_FAILED, STATE_FOREIGN):
                self._own = False
                self._ready = False
                self._note = ''
                self._set_state(STATE_STOPPED)
                return
            if self._proc is None or not self._own:
                self._set_state(STATE_STOPPED)
                return
            if self._proc.poll() is not None:
                self._handle_exit(self._proc.returncode)
                return
            self._terminate_locked()

    def pending(self) -> bool:
        """ True while an own process is still alive after begin_stop() """
        with self._lock:
            if self._state != STATE_STOPPING:
                return False
            if self._proc is None or self._proc.poll() is not None:
                self._handle_exit(self._proc.returncode if self._proc is not None else None)
                return False
            return True

    def force_stop(self):
        """ kill() an own process that is still alive. Waits (max 2 s) without holding the lock. """
        proc = self.send_kill()
        if proc is not None:
            self.reap_after_kill(proc, KILL_WAIT)

    def send_kill(self):
        """ Non blocking: SIGKILL to the process group of an own living process. Returns the proc or None. """
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None:
                if self._state == STATE_STOPPING:
                    self._handle_exit(proc.returncode if proc is not None else None)
                return None
            if not self._own:
                return None
            logger.warning(f"ExtProc {self.name}: no end after terminate, kill (PID {proc.pid})")
            try:
                _signal_group(proc, kill=True)
            except OSError as ex:
                logger.error(f"ExtProc {self.name}: kill failed: {ex}")
                return None
            return proc

    def reap_after_kill(self, proc, timeout: float) -> bool:
        """ Wait (without the lock) for the end of a killed process and record it """
        try:
            proc.wait(timeout=max(0.0, timeout))
        except subprocess.TimeoutExpired:
            logger.error(f"ExtProc {self.name}: process does not end after kill (PID {proc.pid})")
            return False
        with self._lock:
            if self._proc is proc and self._state in (STATE_STOPPING, STATE_STARTING, STATE_RUNNING):
                self._handle_exit(proc.returncode)
        return True

    def restart(self, timeout: Optional[float] = None, sleep=time.sleep) -> str:
        self.stop(timeout=timeout, sleep=sleep)
        return self.start()

    def tick(self):
        """ Supervision step: readiness, exit detection, delayed restarts.
            The TCP probe and Popen run without the lock (DEV-Core R1). """
        probe_gen = None
        do_spawn = False
        do_force = False
        with self._lock:
            now = self._clock()
            st = self._state
            if st == STATE_STOPPING:
                do_force = self.pending() and self._stop_deadline is not None and now >= self._stop_deadline
            elif st in (STATE_STARTING, STATE_RUNNING):
                rc = self._proc.poll() if self._proc is not None else -1
                if rc is not None:
                    self._handle_exit(rc)
                elif st == STATE_STARTING:
                    probe_gen = self._gen
            elif st == STATE_CRASHED and not self._spawning and not self._removed \
                    and self._next_restart_at is not None and now >= self._next_restart_at:
                self._next_restart_at = None
                self._restart_times.append(now)
                self._restarts_total += 1
                logger.info(f"ExtProc {self.name}: automatic restart "
                            f"({len(self._restart_times)}/{self.spec.restart_max} in {int(self.spec.restart_window)} s)")
                do_spawn = True
        if do_force:
            self.force_stop()
        elif probe_gen is not None:
            self._probe_ready(probe_gen)
        elif do_spawn:
            self._spawn()

    def wait_ready(self, timeout: float, sleep=time.sleep) -> bool:
        """ Block until the instance is ready (or foreign = port usable). For port_manager. """
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            timeout = 0.0
        if not math.isfinite(timeout):
            timeout = READY_TIMEOUT_MAX
        deadline = self._clock() + max(0.0, min(timeout, READY_TIMEOUT_MAX))
        while True:
            self.tick()
            with self._lock:
                if self._ready:
                    return True
                if self._state not in (STATE_STARTING, STATE_CRASHED):
                    return False
            if self._clock() >= deadline:
                return False
            sleep(0.1)

    # == Internals. '_locked' = caller holds self._lock; listeners may run under it (R2).
    def _set_state(self, state: str):
        if state == self._state:
            return
        old, self._state = self._state, state
        logger.debug(f"ExtProc {self.name}: {old} -> {state}")
        if self._on_state is not None:
            try:
                self._on_state(self.name, state)
            except Exception as ex:
                _log_listener_error(self._err_throttle, 'state', self._clock(),
                                    f"ExtProc {self.name}: state listener: {ex}")

    def _add_log(self, line: str, gen: Optional[int] = None):
        """ gen: the process the line comes from (reader thread); a late line of an ended process keeps its own """
        if len(line) > LOG_LINE_MAX:
            line = line[:LOG_LINE_MAX] + ' [...]'
        level = line_level(line)
        with self._lock:
            self._log_seq += 1
            self._log.append(LogEntry(self._log_seq, self._gen if gen is None else gen, level, line))
        if self._on_log is not None:
            try:
                self._on_log(self.name, line)
            except Exception as ex:
                _log_listener_error(self._err_throttle, 'log', self._clock(),
                                    f"ExtProc {self.name}: log listener: {ex}")

    def _terminate_locked(self):
        self._stop_deadline = self._clock() + self.spec.stop_timeout
        self._set_state(STATE_STOPPING)
        try:
            _signal_group(self._proc, kill=False)
        except OSError as ex:
            logger.warning(f"ExtProc {self.name}: terminate failed: {ex}")

    def _popen_kwargs(self) -> dict:
        spec = self.spec
        kwargs = dict(
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=spec.cwd or None,
            close_fds=True,
        )
        if spec.env is not None:
            env = dict(os.environ)
            env.update(spec.env)
            kwargs['env'] = env
        if os.name == 'nt':
            # no console window of its own for the console program (PoPT as a windowed exe): closing that
            # window would end the program behind PoPT's back; the output comes through the pipe anyway
            kwargs['creationflags'] = (getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0x00000200)
                                       | getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000))
        else:
            # Own session: Ctrl-C at PoPT does not hit the child, PoPT ends it in order
            kwargs['start_new_session'] = True
        return kwargs

    def _spawn(self) -> str:
        """ Foreign check + Popen. Called WITHOUT the lock; probe and Popen run unlocked (R1). """
        spec = self.spec
        with self._lock:
            if self._spawning:
                return self._state
            self._spawning = True
            self._ready = False
            self._ready_warned = False
            self._last_error = ''
            self._note = ''
            self._stop_requested = False
        gen = None
        spawned_pid = None
        try:
            foreign = bool(spec.ready_port) and self._probe(spec.ready_host, spec.ready_port)
            proc, err = None, None
            if not foreign:
                err = missing_file(spec.need_files)
            if not foreign and err is None:
                try:
                    proc = self._popen(spec.argv, **self._popen_kwargs())
                except (OSError, ValueError, subprocess.SubprocessError) as ex:
                    err = ex
            with self._lock:
                if foreign:
                    if self._stop_requested:
                        self._set_state(STATE_STOPPED)
                        return self._state
                    # Another program already serves the port: never start a second one.
                    # It may be a Dire Wolf left over from an earlier PoPT run (R3): PoPT uses it but never ends it.
                    logger.info(f"ExtProc {self.name}: port {spec.ready_port} already in use, "
                                f"foreign instance - not started")
                    self._own = False
                    self._ready = True
                    self._proc = None
                    self._note = (LEFTOVER_NOTE.format(pid=self._leftover_pid) if self._leftover_pid
                                  else FOREIGN_NOTE)
                    self._add_log(f"[PoPT] port {spec.ready_port} in use: {self._note}")
                    self._set_state(STATE_FOREIGN)
                    return self._state
                if err is not None:
                    self._proc = None
                    self._own = False
                    self._last_error = str(err)
                    logger.error(f"ExtProc {self.name}: start failed: {err}")
                    self._add_log(f"[PoPT] start failed: {err}")
                    self._set_state(STATE_FAILED)
                    return self._state
                self._proc = proc
                self._own = True
                self._leftover_pid = None
                spawned_pid = proc.pid
                self._gen += 1
                gen = self._gen
                self._started_at = self._clock()
                self._stop_deadline = None
                logger.info(f"ExtProc {self.name}: started (PID {proc.pid})")
                self._add_log(f"[PoPT] started, PID {proc.pid}")
                self._reader = threading.Thread(target=self._read_output, args=(proc, gen),
                                                name=f"ExtProc-{self.name}", daemon=True)
                self._reader.start()
                if self._stop_requested:
                    # stop() came in while Popen ran
                    self._terminate_locked()
                    return self._state
                self._set_state(STATE_STARTING)
        finally:
            with self._lock:
                self._spawning = False
        if spawned_pid is not None and self._on_spawn is not None:
            try:
                self._on_spawn(self.name, spawned_pid, spec.argv[0] if spec.argv else '')
            except Exception as ex:
                logger.error(f"ExtProc {self.name}: spawn hook: {ex!r}")
        self._probe_ready(gen)
        return self.state

    def set_leftover_pid(self, pid: Optional[int]):
        with self._lock:
            self._leftover_pid = pid

    def leftover_pid(self) -> Optional[int]:
        """ PID of the program of an earlier PoPT run now serving the port, else None """
        with self._lock:
            return self._leftover_pid if self._state == STATE_FOREIGN else None

    def leftover_ended(self, pid: int):
        """ The sysop ended the leftover: the port is free, nothing runs """
        with self._lock:
            if self._state != STATE_FOREIGN or self._leftover_pid != pid:
                return
            self._leftover_pid = None
            self._ready = False
            self._note = ''
            self._add_log(f"[PoPT] old instance PID {pid} ended by the sysop (SIGTERM)")
            self._set_state(STATE_STOPPED)

    def _probe_ready(self, gen):
        """ Readiness check of generation gen; the TCP probe runs without the lock (R1) """
        spec = self.spec
        with self._lock:
            if self._state != STATE_STARTING or gen != self._gen:
                return
        ok = True
        if spec.ready_port:
            ok = self._probe(spec.ready_host, spec.ready_port)
        with self._lock:
            if self._state != STATE_STARTING or gen != self._gen:
                return
            if ok:
                self._ready = True
                if spec.ready_port:
                    logger.info(f"ExtProc {self.name}: ready (port {spec.ready_port})")
                self._set_state(STATE_RUNNING)
                return
            now = self._clock()
            if not self._ready_warned and self._started_at is not None \
                    and now - self._started_at >= spec.ready_timeout:
                self._ready_warned = True
                logger.warning(f"ExtProc {self.name}: port {spec.ready_port} not ready after "
                               f"{spec.ready_timeout:.0f} s, still waiting")
                self._add_log(f"[PoPT] port {spec.ready_port} not ready after {spec.ready_timeout:.0f} s")

    def _handle_exit(self, rc):
        self._last_rc = rc
        self._ready = False
        self._own = False
        self._stop_deadline = None
        self._add_log(f"[PoPT] process ended, exit code {rc}")
        if self._stop_requested:
            self._stop_requested = False
            logger.info(f"ExtProc {self.name}: stopped (exit code {rc})")
            self._set_state(STATE_STOPPED)
            return
        if rc == 0:
            logger.info(f"ExtProc {self.name}: ended normally")
            self._set_state(STATE_EXITED)
            return
        logger.warning(f"ExtProc {self.name}: ended with exit code {rc}")
        if not self.spec.restart:
            self._note = 'no automatic restart configured'
            self._set_state(STATE_CRASHED)
            self._next_restart_at = None
            return
        now = self._clock()
        spec = self.spec
        self._restart_times = [t for t in self._restart_times if now - t < spec.restart_window]
        if len(self._restart_times) >= spec.restart_max:
            logger.error(f"ExtProc {self.name}: {spec.restart_max} restarts in {int(spec.restart_window)} s, given up")
            self._add_log(f"[PoPT] given up after {spec.restart_max} restarts")
            self._next_restart_at = None
            self._set_state(STATE_GIVEN_UP)
            return
        wait = spec.restart_backoff[min(len(self._restart_times), len(spec.restart_backoff) - 1)]
        self._next_restart_at = now + wait
        self._add_log(f"[PoPT] restart in {wait:.0f} s")
        self._set_state(STATE_CRASHED)

    def _read_output(self, proc, gen: Optional[int] = None):
        stream = proc.stdout
        if stream is None:
            return
        try:
            rest = False
            for raw in iter(lambda: stream.readline(LOG_LINE_READ), b''):
                if rest:
                    # rest of a line longer than LOG_LINE_READ: its start is in the log, cut off ([...]); the
                    # rest is never a line of its own (it could look like 'PTT 0 = 0', review SECURITY>DIREWOLF-1)
                    rest = not raw.endswith(b'\n')
                    continue
                rest = not raw.endswith(b'\n')
                line = raw.decode('utf-8', errors='replace').rstrip('\r\n')
                self._add_log(line, gen)
                if self.spec.start_fail_lines:
                    self._check_start_fail(proc, gen, line)
        except (OSError, ValueError):
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    def _check_start_fail(self, proc, gen, line: str):
        """ A start failure line while starting: end this process; tick() then sees a crash """
        if not line.startswith(self.spec.start_fail_lines):
            return
        with self._lock:
            if self._state != STATE_STARTING or self._proc is not proc or not self._own \
                    or (gen is not None and gen != self._gen) or proc.poll() is not None:
                return
            logger.error(f"ExtProc {self.name}: start failed ({line}) - ending the program")
            self._add_log(f"[PoPT] start failed: {line} - program ended")
            self._last_error = line
            try:
                _signal_group(proc, kill=False)
            except OSError as ex:
                logger.error(f"ExtProc {self.name}: terminate failed: {ex}")

    def _wait_reader(self, timeout: float):
        th = self._reader
        if th is not None and th is not threading.current_thread():
            th.join(timeout)


class ExtProcessManager:
    """ Holds all instances. Tk-free; the GUI only reads snapshot() / get_log(). """
    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 probe: Callable[[str, int], bool] = tcp_probe,
                 popen=subprocess.Popen,
                 log_lines: int = LOG_LINES,
                 pid_registry=None):
        self._pids      = pid_registry    # core/ext_process/pidfile.PidRegistry or None
        self._leftovers = {}              # name -> PID of a program of an earlier PoPT run
        self._clock     = clock
        self._probe     = probe
        self._popen     = popen
        self._log_lines = log_lines
        self._lock      = threading.RLock()
        self._instances = {}
        self._log_listeners   = []
        self._state_listeners = []
        self._err_throttle    = _ErrorThrottle()
        self._supervisor = None
        self._supervisor_stop = threading.Event()
        # statistics window (DEV-Statistik, core/statistics/extproc_provider.py): per hour, 48 h, memory.
        # start/restart/crash/fail:<name> from the state changes, up_s:<name> from tick()
        self.stat_hourly = HourlyCounters()
        self._stat_lock  = threading.Lock()     # own lock: _emit_state may run under an instance lock
        self._stat_prev  = {}                   # name -> last state seen
        self._stat_tick  = None                 # clock() of the last runtime count
        self._stat_error_logged = False         # AP-10 B13: a failing counter is logged once

    # == Instances
    def add_instance(self, spec: ExtProcessSpec) -> ExtProcessInstance:
        with self._lock:
            if spec.name in self._instances:
                raise ValueError(f"ExtProc: instance '{spec.name}' exists")
            inst = ExtProcessInstance(spec, clock=self._clock, probe=self._probe, popen=self._popen,
                                      on_log=self._emit_log, on_state=self._emit_state,
                                      log_lines=self._log_lines, on_spawn=self._emit_spawn,
                                      leftover_pid=self._leftovers.get(spec.name))
            self._instances[spec.name] = inst
            return inst

    def remove_instance(self, name: str, timeout: Optional[float] = None) -> bool:
        """ Stops an own program (blocking) and drops the instance. It is marked first: a port init that
            already holds it does not start it again (it would run on outside the manager, never stopped at
            the end, P-15). An instance with the same name added in the meantime (replace_instance) stays. """
        inst = self.get_instance(name)
        if inst is None:
            return False
        with inst._lock:
            inst._removed = True
        inst.stop(timeout=timeout)
        with self._lock:
            if self._instances.get(name) is inst:
                self._instances.pop(name, None)
        return True

    def replace_instance(self, spec: ExtProcessSpec) -> bool:
        """ New config for an instance: if it differs, an own running program is stopped
            (blocking, up to stop_timeout) and the instance replaced. True if replaced/added. """
        old = self.get_instance(spec.name)
        if old is not None and old.spec.key() == spec.key() and not old._removed:
            return False
        if old is not None:
            logger.info(f"ExtProc {spec.name}: config changed, instance replaced")
            old.stop()
            with self._lock:
                self._instances.pop(spec.name, None)
        self.add_instance(spec)
        if self._supervisor is None and not self._supervisor_stop.is_set():
            self.start_supervisor()
        return True

    # == PID file (leftover programs of an earlier PoPT run)
    def load_leftovers(self) -> dict:
        """ Reads the PID file once at core start (before the autostart): name -> PID """
        if self._pids is None:
            return {}
        try:
            found = self._pids.leftovers()
        except Exception as ex:
            logger.error(f"ExtProc: PID file check failed: {ex!r}")
            found = {}
        with self._lock:
            self._leftovers = dict(found)
            insts = list(self._instances.items())
        for name, inst in insts:
            inst.set_leftover_pid(found.get(name))
        return dict(found)

    def end_leftover(self, name: str, pid: int) -> str:
        """ Local GUI only, never remote (KOORDINATION): SIGTERM to the leftover program of
            instance <name>. <pid> is the PID the sysop confirmed in the dialog; it must still be
            the leftover of <name>, then PID, start time and program name are checked again.
            Returns 'ended', 'none' (no leftover), 'changed' or 'error'. """
        inst = self.get_instance(name)
        current = inst.leftover_pid() if inst is not None else None
        if current is None or self._pids is None:
            return 'none'
        if current != pid:
            logger.warning(f"ExtProc {name}: leftover PID {pid} not ended - leftover is now PID {current}")
            return 'changed'
        try:
            res = self._pids.end_leftover(name, pid)
        except Exception as ex:
            logger.error(f"ExtProc {name}: ending leftover PID {pid} failed: {ex!r}")
            return 'error'
        if res == 'ended':
            with self._lock:
                self._leftovers.pop(name, None)
            inst.leftover_ended(pid)
        return res

    def _emit_spawn(self, name: str, pid: int, argv0: str):
        with self._lock:
            self._leftovers.pop(name, None)
        if self._pids is not None:
            self._pids.record(name, pid, argv0)

    def _foreign_names(self) -> set:
        return {i.name for i in self._all() if i.state == STATE_FOREIGN}

    def _forget_pids(self, keep: set):
        """ After the shutdown: own programs are ended, leftovers (foreign before the shutdown)
            stay in the file for the next run """
        if self._pids is None:
            return
        try:
            names = set(self._pids.load()) - keep
            if names:
                self._pids.forget(names)
        except Exception as ex:
            logger.error(f"ExtProc: PID file update failed: {ex!r}")

    def get_instance(self, name: str) -> Optional[ExtProcessInstance]:
        with self._lock:
            return self._instances.get(name)

    def get_names(self) -> List[str]:
        with self._lock:
            return list(self._instances.keys())

    def _all(self) -> List[ExtProcessInstance]:
        with self._lock:
            return list(self._instances.values())

    # == Control by name (CLI/PRP: start/stop/status only, never paths - P-11)
    def start(self, name: str) -> Optional[str]:
        inst = self.get_instance(name)
        return inst.start() if inst is not None else None

    def stop(self, name: str, timeout: Optional[float] = None) -> Optional[str]:
        inst = self.get_instance(name)
        return inst.stop(timeout=timeout) if inst is not None else None

    def restart(self, name: str, timeout: Optional[float] = None) -> Optional[str]:
        inst = self.get_instance(name)
        return inst.restart(timeout=timeout) if inst is not None else None

    def start_autostart(self) -> List[str]:
        started = []
        for inst in self._all():
            if inst.spec.autostart:
                inst.start()
                started.append(inst.name)
        return started

    def wait_ready(self, name: str, timeout: Optional[float] = None) -> bool:
        inst = self.get_instance(name)
        if inst is None:
            return False
        return inst.wait_ready(inst.spec.ready_timeout if timeout is None else timeout)

    def snapshot(self) -> List[dict]:
        return [inst.snapshot() for inst in self._all()]

    def get_log(self, name: str, last: Optional[int] = None) -> List[str]:
        inst = self.get_instance(name)
        return inst.get_log(last) if inst is not None else []

    def get_log_since(self, name: str, seq: int = 0, limit: Optional[int] = None) -> Optional[LogSlice]:
        """ New output lines of one instance (None: no such instance) """
        inst = self.get_instance(name)
        return inst.get_log_since(seq, limit) if inst is not None else None

    # == Supervision
    def tick(self):
        for inst in self._all():
            try:
                inst.tick()
            except Exception as ex:
                logger.error(f"ExtProc {inst.name}: tick: {ex}")
        self._stat_runtime()

    # == Statistics (never raise)
    def _stat_state(self, name: str, state: str):
        with self._stat_lock:
            prev = self._stat_prev.get(name)
            self._stat_prev[name] = state
        key = None
        if state == STATE_STARTING:
            key = 'restart' if prev == STATE_CRASHED else 'start'
        elif state in (STATE_CRASHED, STATE_GIVEN_UP) and prev in (STATE_STARTING, STATE_RUNNING):
            key = 'crash'
        elif state == STATE_FAILED:
            key = 'fail'
        if key is not None:
            try:
                self.stat_hourly.add(f'{key}:{name}')
            except Exception as ex:
                self._stat_failed(ex)

    def _stat_failed(self, ex: Exception):
        """ AP-10 B13: statistics only - the supervisor goes on; one ERROR line, then quiet """
        with self._stat_lock:
            first, self._stat_error_logged = not self._stat_error_logged, True
        if first:
            logger.error(f"ExtProc: statistics counter failed, counting goes on without it: {ex!r}")

    def _stat_runtime(self):
        now = self._clock()
        with self._stat_lock:
            last, self._stat_tick = self._stat_tick, now
        if last is None or now <= last:
            return
        dt = min(now - last, 60.0)              # supervisor stalled: do not count the gap
        for inst in self._all():
            try:
                if inst.state in (STATE_STARTING, STATE_RUNNING) and inst.is_own():
                    self.stat_hourly.add(f'up_s:{inst.name}', dt)
            except Exception as ex:
                self._stat_failed(ex)

    def start_supervisor(self, interval: float = SUPERVISOR_POLL):
        with self._lock:
            if self._supervisor is not None and self._supervisor.is_alive():
                return
            self._supervisor_stop.clear()
            self._supervisor = threading.Thread(target=self._supervise, args=(float(interval),),
                                                name='ExtProc-Supervisor', daemon=True)
            self._supervisor.start()

    def stop_supervisor(self, timeout: float = 2.0):
        self._supervisor_stop.set()
        th = self._supervisor
        if th is not None and th is not threading.current_thread():
            th.join(timeout)
        self._supervisor = None

    def _supervise(self, interval: float):
        while not self._supervisor_stop.wait(interval):
            self.tick()

    # == Shutdown (only own processes, P-15)
    def begin_shutdown(self):
        self._supervisor_stop.set()
        for inst in self._all():
            inst.begin_stop()

    def pending_shutdown(self) -> List[str]:
        return [inst.name for inst in self._all() if inst.pending()]

    def force_shutdown(self, timeout: float = KILL_WAIT):
        """ kill all remaining own processes first, then wait for them together (review R17b D4) """
        killed = [(inst, proc) for inst in self._all() for proc in (inst.send_kill(),) if proc is not None]
        deadline = self._clock() + float(timeout)
        for inst, proc in killed:
            inst.reap_after_kill(proc, deadline - self._clock())

    def shutdown(self, timeout: Optional[float] = None, sleep=time.sleep):
        """ Blocking: all own instances parallel, terminate -> timeout -> kill.
            timeout None = the longest stop_timeout of the instances (factory 5 s). """
        if timeout is None:
            timeout = max([i.spec.stop_timeout for i in self._all()] or [STOP_TIMEOUT])
        foreign = self._foreign_names()
        self.begin_shutdown()
        deadline = self._clock() + float(timeout)
        while self.pending_shutdown():
            if self._clock() >= deadline:
                self.force_shutdown()
                break
            sleep(0.05)
        self.stop_supervisor()
        self._forget_pids(foreign)

    # == Listeners
    def add_log_listener(self, cb: Callable[[str, str], None]):
        with self._lock:
            if cb not in self._log_listeners:
                self._log_listeners.append(cb)

    def remove_log_listener(self, cb):
        with self._lock:
            if cb in self._log_listeners:
                self._log_listeners.remove(cb)

    def add_state_listener(self, cb: Callable[[str, str], None]):
        with self._lock:
            if cb not in self._state_listeners:
                self._state_listeners.append(cb)

    def remove_state_listener(self, cb):
        with self._lock:
            if cb in self._state_listeners:
                self._state_listeners.remove(cb)

    def _emit_log(self, name: str, line: str):
        with self._lock:
            listeners = list(self._log_listeners)
        for cb in listeners:
            try:
                cb(name, line)
            except Exception as ex:
                _log_listener_error(self._err_throttle, 'log ' + name, self._clock(),
                                    f"ExtProc {name}: log listener: {ex}")

    def _emit_state(self, name: str, state: str):
        self._stat_state(name, state)
        with self._lock:
            listeners = list(self._state_listeners)
        for cb in listeners:
            try:
                cb(name, state)
            except Exception as ex:
                _log_listener_error(self._err_throttle, 'state ' + name, self._clock(),
                                    f"ExtProc {name}: state listener: {ex}")
