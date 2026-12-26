"""
Own APRS bulletins (N128, doc/protokolle/aprs_bulletins.md): the send scheduler; the pure rules (parse_id,
addressee, check_text, sysop_limits, user_timing, normalize_line, normalize_cfg, tx_path, info_field and their
constants) live in cfg/schema/aprs_bln.py and are imported here under the same names.
Pure: no Tk, no DB, no core, no clock of its own (the caller gives `now`, epoch seconds, and `mono`,
time.monotonic()). Python >= 3.8.

    BlnScheduler                 4.2: queue per port, 30 s spacing, 30 per rolling hour, no catch-up,
                                 start hold 120 s and spreading over 600 s
"""
import random

from cfg.schema.aprs_bln import (  # noqa: F401  (N128: the pure rules live there; the names stay here)
    TEXT_MAX, GROUP_MAX, INET_PORT_IDS, BLN_INTERVAL, BLN_DURATION, ANN_INTERVAL, ANN_DURATION, USER_BLN_INTERVAL,
    USER_BLN_DURATION, USER_ANN_INTERVAL, USER_ANN_DURATION_MAX, SYSOP_ACTIVE_MAX, _ID_RE, _TEXT_FORBIDDEN, _UMLAUTS,
    CFG_DEFAULTS, BlnError, parse_id, addressee, is_announcement, check_text, sysop_limits, user_timing, _in,
    _port_list, _call_list, normalize_line, _reset, normalize_cfg, has_old_inet, tx_path, info_field)

SPACING_S = 30                  # per port, sysop and user lines together (N128)
HOUR_CAP = 30                   # bulletin frames per port and rolling hour
START_HOLD_S = 120              # no frame in the first 120 s after the start (or after switching on again)
START_SPREAD_S = 600
START_JITTER_S = 30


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

    def first_at(self, now: float, mono: float) -> float:
        """ epoch from which a new or changed line may send its first frame (6.2, A10): at once, or after the start
        hold that runs or that the first tick starts; spacing and the hourly cap can add a little """
        if self._hold_until is None:
            return now + START_HOLD_S
        return now + max(0.0, self._hold_until - mono)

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
