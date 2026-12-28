"""
PRIO 131 (KOORDINATION b): a remote GUI gets slim node rows from routing.snapshot (core/routing/routing_ui_port.
_net_form: some routes per node, num_routes, routes_cut). The detail of one node asks its full routes with
routing.node_routes, once, without waiting; the tab draws again when they came.

    full = FullRoutes(owner=window, redraw=tab._show_detail)
    routes = full.routes(node)      # the node's routes now: all (cached or not cut) or the ones the row carries
    full.pending(node)              # True while its full routes are asked for

A local window never asks: its rows are never cut. Tk-free (the query goes through ui_access), Python >= 3.8.
"""
import time

from cfg.logger_config import logger
from gui.guiMain.ui_access import core_query_async

KEEP_S = 10.0           # full routes of a node are asked again after this long (the table changes)
ASKED_MAX = 64          # nodes kept at once (the oldest goes)


class FullRoutes:
    def __init__(self, owner, redraw, clock=time.monotonic, ask=core_query_async):
        self._owner, self._redraw, self._clock, self._ask = owner, redraw, clock, ask
        self._got = {}          # call -> (time, routes)
        self._asking = {}       # call -> ticket
        self._failed = {}       # call -> time of a failed answer (not asked again before KEEP_S)

    def routes(self, node) -> list:
        routes = list(node.get('routes') or [])
        if not node.get('routes_cut'):
            return routes
        call = node.get('call', '')
        got = self._got.get(call)
        if got is not None and self._clock() - got[0] < KEEP_S:
            return list(got[1])
        failed = self._failed.get(call)
        if call not in self._asking and (failed is None or self._clock() - failed >= KEEP_S):
            self._start(call)
        return list(got[1]) if got is not None else routes

    def pending(self, node) -> bool:
        return node.get('call', '') in self._asking

    def _start(self, call):
        def done(ok, _error, value):
            self._asking.pop(call, None)
            if ok and isinstance(value, dict) and isinstance(value.get('routes'), list):
                if len(self._got) >= ASKED_MAX:
                    self._got.pop(min(self._got, key=lambda c: self._got[c][0]), None)
                self._got[call] = (self._clock(), list(value['routes']))
                self._failed.pop(call, None)
                try:
                    self._redraw()
                except Exception as ex:     # noqa: BLE001 - a closed tab (TclError): nothing to draw on
                    logger.debug(f'Routing window: full routes of {call}: {ex!r}')
            else:
                self._failed[call] = self._clock()     # the gate logged it (P131 a); the row's routes stay
        ticket = self._ask(self._owner, 'routing.node_routes', done, call=call)
        if ticket:
            self._asking[call] = ticket
