"""
Fern-GUI S2 order 5 (KOORDINATION>APRS-47/48): the WX window's statistics over the facade - stats.cached of
DEV-Statistik (core/statistics/stats_ui_port.py) instead of hub.cached() with a callback.

    stats.cached(kind, provider, args, max_age) -> {'value': the last result (plain) or None, 'pending': bool}

The answer comes without waiting (R68: over query_async, at once the old way); the old value, if any, is shown
first. While a refresh runs (pending) the
window asks again once a second, at most MISS_WAIT_S; the event stats_ready(kind, provider) - routed to
stats_ready() - ends the waiting at once with one more question. The plain answers become the dataclasses of
core/statistics/types again (Table, SeriesSet), so the view model keeps its code.
"""
import dataclasses
import time
import tkinter as tk

from cfg.logger_config import logger
from gui.aprs import aprs_ui

PROVIDER = 'aprs'
POLL_MS = 1000              # KOORDINATION>APRS-48: ask again once a second while a refresh runs
MISS_WAIT_S = 120.0         # a refresh not done by then is no longer waited for (as the old hub client did)
DEFAULT_MAX_AGE = 30.0      # the hub's CACHE_MAX_AGE: asking again after a refresh needs no forcing


def plain_args(kind: str, args: dict) -> dict:
    """ request arguments as plain data (series: the Query as a dict) """
    out = dict(args)
    query = out.get('query')
    if kind == 'series' and query is not None and not isinstance(query, dict):
        out['query'] = query.to_dict() if hasattr(query, 'to_dict') else dataclasses.asdict(query)
    return out


def _fields(cls, value: dict) -> dict:
    names = {f.name for f in dataclasses.fields(cls)}
    return {k: v for k, v in value.items() if k in names}


def typed(kind: str, value):
    """ the plain answer of stats.cached as the hub's own result (Table / SeriesSet); others unchanged """
    if not isinstance(value, dict):
        return value
    from core.statistics.types import Series, SeriesSet, Table
    if kind == 'table':
        return Table(**_fields(Table, value))
    if kind == 'series':
        out = SeriesSet(**_fields(SeriesSet, value))
        out.series = [Series(**_fields(Series, s)) for s in (value.get('series') or []) if isinstance(s, dict)]
        return out
    return value


class StatsClient:
    """ request(kind, on_result, max_age, **args) as HubClient, over stats.cached """

    def __init__(self, widget):
        self._widget = widget
        self._waiting = {}          # token -> [kind, plain args, on_result, deadline]
        self._token = 0
        self._poll_id = None

    def _query(self, kind, args, max_age):
        """ stats.cached the old way (waits) - without query_async """
        return aprs_ui.query(self._widget, 'stats.cached', kind=kind, provider=PROVIDER, args=args,
                             max_age=float(max_age))

    def _ask(self, kind, args, max_age, show):
        """ stats.cached; show(answer) - later without waiting (R68, query_async), else at once over _query """
        def done(ok, _error='', value=None):
            show(value if ok else None)
        if aprs_ui.query_async(self._widget, 'stats.cached', done, kind=kind, provider=PROVIDER, args=args,
                               max_age=float(max_age)):
            return
        show(self._query(kind, args, max_age))

    def request(self, kind, on_result, max_age=DEFAULT_MAX_AGE, **args):
        args = plain_args(kind, args)
        self._ask(kind, args, max_age, lambda answer: self._first(kind, args, on_result, answer))

    def _first(self, kind, args, on_result, answer):
        if not isinstance(answer, dict):
            return                          # no statistics / no answer: nothing to show (as without hub)
        try:
            if answer.get('value') is not None:
                on_result(typed(kind, answer['value']))
            if answer.get('pending'):
                self._token += 1
                self._waiting[self._token] = [kind, args, on_result, time.monotonic() + MISS_WAIT_S, False]
                self._schedule()
        except tk.TclError:
            self.stop()                     # the window closed before the answer came

    @property
    def pending(self) -> int:
        return len(self._waiting)

    def _schedule(self):
        if self._poll_id is None and self._waiting:
            self._poll_id = self._widget.after(POLL_MS, self._poll)

    def _ask_again(self, token):
        """ one waiting request: its new value once the refresh is done (one question on the way at a time) """
        entry = self._waiting.get(token)
        if entry is None or entry[4]:
            return
        entry[4] = True
        self._ask(entry[0], entry[1], DEFAULT_MAX_AGE, lambda answer: self._again(token, answer))

    def _again(self, token, answer):
        entry = self._waiting.get(token)
        if entry is None:
            return                          # stopped meanwhile
        entry[4] = False
        kind, _args, on_result, deadline = entry[:4]
        if isinstance(answer, dict) and answer.get('pending') and time.monotonic() < deadline:
            return                          # still running: the old value is shown already
        self._waiting.pop(token, None)
        if isinstance(answer, dict) and answer.get('value') is not None:
            try:
                on_result(typed(kind, answer['value']))
            except tk.TclError:
                self.stop()                 # window closed meanwhile
            except Exception as ex:   # noqa: BLE001 - one bad result must not end the waiting of the others
                logger.error(f'APRS-WX: showing a statistics result failed: {ex}', exc_info=True)

    def _poll(self):
        self._poll_id = None
        try:
            for token in list(self._waiting):
                self._ask_again(token)
        except tk.TclError:
            self._waiting.clear()           # window closed meanwhile
            return
        self._schedule()

    def stats_ready(self, kind: str, provider: str = PROVIDER):
        """ the event stats_ready: the waiting requests of this kind are asked again now """
        if provider != PROVIDER:
            return
        try:
            for token in [t for t, entry in self._waiting.items() if entry[0] == kind]:
                self._ask_again(token)
        except tk.TclError:
            self._waiting.clear()

    def stop(self):
        self._waiting.clear()
        if self._poll_id is not None:
            try:
                self._widget.after_cancel(self._poll_id)
            except tk.TclError:
                pass                        # the window is gone already: nothing left to cancel
            self._poll_id = None
