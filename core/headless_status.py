"""
Sign of life for the core without GUI (server, 24/7).

Without a GUI the sysop only sees error lines in the log. The heartbeat writes one
INFO line every few minutes: uptime, ports running/configured, connections,
threads and (Linux) memory. run_core() (core/headless.py) calls Heartbeat.tick().

No Tk dependency, stdlib only (Python >= 3.8).
"""
import threading
import time

from cfg.logger_config import logger

HEARTBEAT_DEFAULT_MIN = 15      # minutes between two lines, 0 = off


def fmt_uptime(seconds) -> str:
    seconds = max(0, int(seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"{days}d {hours:02d}h{minutes:02d}m"
    return f"{hours:02d}h{minutes:02d}m"


def rss_mb(path='/proc/self/status'):
    """ Resident memory in MB (Linux), None elsewhere """
    try:
        with open(path, 'r') as f:
            for line in f:
                if line.startswith('VmRSS:'):
                    return round(int(line.split()[1]) / 1024)
    except (OSError, ValueError, IndexError):
        return None
    return None


def collect_status(popt_core) -> dict:
    """ Counts from the running core, read only and without side effects """
    ports = {}
    port_manager = getattr(popt_core, 'port_manager', None)
    if port_manager is not None:
        ports = dict(getattr(port_manager, 'ax25_ports', {}) or {})
    running = 0
    conns = 0
    for port in ports.values():
        if getattr(port, 'device_is_running', False):
            running += 1
        port_conns = getattr(port, 'connections', None) or {}
        conns += len([c for c in list(port_conns.values()) if c is not None])
    conn_manager = getattr(popt_core, 'connection_manager', None)
    l4 = getattr(conn_manager, 'l4_sessions', None) or {}
    conns += len([c for c in list(l4.values()) if c is not None])
    return dict(
        ports_running=running,
        ports=len(ports),
        connections=conns,
        threads=threading.active_count(),
        rss_mb=rss_mb(),
    )


def status_line(popt_core, uptime_s) -> str:
    st = collect_status(popt_core)
    line = (f"Headless: running {fmt_uptime(uptime_s)}, ports {st['ports_running']}/{st['ports']}, "
            f"connections {st['connections']}, threads {st['threads']}")
    if st['rss_mb'] is not None:
        line += f", RSS {st['rss_mb']} MB"
    return line


class Heartbeat:
    """ tick() writes a status line every interval_min minutes (0 = off) """
    def __init__(self, interval_min=HEARTBEAT_DEFAULT_MIN, clock=time.monotonic, log=None):
        self._interval = max(0.0, float(interval_min or 0)) * 60
        self._clock    = clock
        self._log      = log or logger.info
        self._t_start  = clock()
        self._t_next   = self._t_start + self._interval

    @property
    def enabled(self):
        return self._interval > 0

    def tick(self, popt_core):
        """ Returns the written line or None """
        if not self.enabled:
            return None
        now = self._clock()
        if now < self._t_next:
            return None
        self._t_next = now + self._interval
        try:
            line = status_line(popt_core, now - self._t_start)
        except Exception as ex:     # a status line must never stop the core
            logger.debug(f"Headless: heartbeat failed: {ex}")
            return None
        self._log(line)
        return line
