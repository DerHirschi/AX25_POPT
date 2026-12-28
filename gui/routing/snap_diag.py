"""
PRIO 131 (KOORDINATION, user: Routing window > Netz > network map empty on a Pi with ~150 NET/ROM nodes, no line in
the log): why the routing window shows no snapshot, in the log. Tk-free, Python >= 3.8.

    diag = SnapDiag(clock=time.monotonic)
    diag.asked(tab)                         every routing.snapshot asked for the visible tab
    diag.refused(tab, error)                the answer was a refusal / timeout (done ok False)
    diag.empty(tab)                         the answer was None (no engine, or the parts not published yet)
    diag.missing(tab, parts, snap)          a snapshot without all parts of the tab (an old one, or a failed build)
    diag.shown(tab, snap, took_s)           the tab got the snapshot: rows, age and drawing time

One INFO line the first time a tab shows a snapshot (rows, age, time to draw); a WARNING when a tab got none for
EMPTY_WARN_S (then at most every WARN_EVERY_S): how often asked, why empty, the age of the last snapshot seen.
A snapshot older than STALE_S (the routing worker publishes about every second) is said as such. Never raises.
"""
import logging
import time

from cfg.logger_config import logger

EMPTY_WARN_S = 10.0         # no snapshot for this long: a warning with the reasons
WARN_EVERY_S = 60.0         # then at most this often
SLOW_DRAW_S = 1.0           # drawing a snapshot this long: said in the warning
STALE_S = 10.0              # a published snapshot older than this: the routing worker does not publish


class _Tab:
    __slots__ = ('since', 'asks', 'refused', 'empty', 'missing', 'last_error', 'last_missing', 'shown',
                 'warned', 'snap_time')

    def __init__(self, now):
        self.since, self.asks, self.refused, self.empty, self.missing = now, 0, 0, 0, 0
        self.last_error, self.last_missing, self.shown, self.warned, self.snap_time = '', (), False, 0.0, None


class SnapDiag:
    def __init__(self, clock=time.monotonic, wall=time.time, log=logger):
        self._clock, self._wall, self._log = clock, wall, log
        self._tabs = {}

    def _tab(self, tab) -> _Tab:
        key = type(tab).__name__ if tab is not None else '-'
        t = self._tabs.get(key)
        if t is None:
            t = self._tabs[key] = _Tab(self._clock())
        return t

    def asked(self, tab):
        self._safe(self._asked, tab)

    def refused(self, tab, error):
        self._safe(self._refused, tab, error)

    def empty(self, tab):
        self._safe(self._empty, tab)

    def missing(self, tab, parts, snap=None):
        self._safe(self._missing, tab, parts, snap)

    def shown(self, tab, snap, took_s, copy_s=0.0):
        self._safe(self._shown, tab, snap, took_s, copy_s)

    def _safe(self, fnc, *args):
        try:
            fnc(*args)
        except Exception as ex:     # noqa: BLE001 - a diagnosis must never stop the window
            self._log.debug(f'Routing window: diagnosis: {ex!r}')

    # ------------------------------------------------------------------ inside
    def _asked(self, tab):
        t = self._tab(tab)
        t.asks += 1
        self._check(tab, t)

    def _refused(self, tab, error):
        t = self._tab(tab)
        t.refused += 1
        t.last_error = str(error or '-')[:120]

    def _empty(self, tab):
        self._tab(tab).empty += 1

    def _missing(self, tab, parts, snap):
        t = self._tab(tab)
        t.missing += 1
        t.last_missing = tuple(sorted(str(p) for p in parts))[:12]
        if isinstance(snap, dict):
            t.snap_time = _num(snap.get('time'))

    def _shown(self, tab, snap, took_s, copy_s=0.0):
        t = self._tab(tab)
        t.snap_time = _num(snap.get('time'))
        age = self._age(t.snap_time)
        copied = f', copied in {copy_s * 1000:.0f} ms' if copy_s else ''
        if not t.shown:
            t.shown = True
            self._log.info(f'Routing window: {_name(tab)} shows the routing snapshot: {_rows(snap)}, '
                           f'{_age_text(age)}, drawn in {took_s * 1000:.0f} ms{copied} '
                           f'(after {t.asks} asks, {self._clock() - t.since:.1f} s)')
        if took_s + copy_s >= SLOW_DRAW_S or (age is not None and age >= STALE_S):
            self._warn(tab, t, f'{_rows(snap)}, {_age_text(age)}, drawn in {took_s:.1f} s'
                               f'{", copied in " + format(copy_s, ".1f") + " s" if copy_s else ""}')

    def _check(self, tab, t):
        if t.shown:
            return
        waited = self._clock() - t.since
        if waited >= EMPTY_WARN_S:
            self._warn(tab, t, f'none shown for {waited:.0f} s: {t.asks} asks, {t.empty} empty answers (no '
                               f'engine or the parts not published), {t.refused} refused'
                               f'{" (" + t.last_error + ")" if t.last_error else ""}, {t.missing} without the '
                               f'parts{" " + ",".join(t.last_missing) if t.last_missing else ""}'
                               f'{", last snapshot " + _age_text(self._age(t.snap_time)) if t.snap_time else ""}')

    def _warn(self, tab, t, text):
        now = self._clock()
        if t.warned and now - t.warned < WARN_EVERY_S:
            return
        t.warned = now
        self._log.log(logging.WARNING, f'Routing window: {_name(tab)}: {text}')

    def _age(self, snap_time):
        return None if snap_time is None else max(0.0, self._wall() - snap_time)


def _num(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _name(tab) -> str:
    return type(tab).__name__ if tab is not None else '-'


def _rows(snap) -> str:
    def n(key):
        value = snap.get(key)
        shown = len(value) if isinstance(value, (list, tuple, dict)) else '-'
        total = snap.get(f'{key}_total')
        return f'{shown} of {total}' if isinstance(total, int) else shown
    return f'{n("nodes")} nodes, {n("peers")} links'


def _age_text(age) -> str:
    return 'age unknown' if age is None else f'built {age:.1f} s ago'
