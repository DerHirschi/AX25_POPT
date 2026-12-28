"""
Constants and pure checks of the external process manager (CONFIG-94): states, factory values, limits.
No I/O, no threads, stdlib only - the GUI pages import them (core/ext_process/manager.py re-exports every name).
"""
import math

# Dire Wolf's head lines ('[0.2] ...', '[0L] ...') carry the time of '-T fmt' before ']' when that option is set:
# '[0.2 12:34:56] ...'. fmt is a strftime format, so only its shape is known: a space, then 1..40 printable ASCII
# characters without ']' (the first one no space). PoPT keeps its own clock; the text is matched, never used.
DW_HEAD_TIME = r'(?: [!-\\^-~][ -\\^-~]{0,39})?'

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

# level of an output line (core/ext_process/manager.py line_level, DW monitor)
LEVEL_INFO = 'info'
LEVEL_WARN = 'warn'
LEVEL_ERR  = 'err'
LEVEL_POPT = 'popt'
LEVELS     = (LEVEL_INFO, LEVEL_WARN, LEVEL_ERR, LEVEL_POPT)


def check_ready_timeout(value) -> float:
    """ Finite number in READY_TIMEOUT_MIN..READY_TIMEOUT_MAX, else ValueError (review R17b D3: nan/inf) """
    try:
        val = float(value)
    except (TypeError, ValueError):
        raise ValueError("ready_timeout: number required")
    if isinstance(value, bool) or not math.isfinite(val) or not READY_TIMEOUT_MIN <= val <= READY_TIMEOUT_MAX:
        raise ValueError(f"ready_timeout: {READY_TIMEOUT_MIN:.0f}-{READY_TIMEOUT_MAX:.0f} s")
    return val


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
