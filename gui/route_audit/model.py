"""
    PoPT - route audit window: view model (Tk-free, PRIO 73 R1, planung/ROUTEN_AUDIT/PLAN.md).

    Holds what the window shows: period, area (overview or a route provider of the statistics hub with
    area 'routes'), port and search filter, the chosen route. requests() turns that into hub requests
    (StatisticsHub.cached kinds 'kpis', 'routes', 'route_detail'). No Tk, no gui.* imports.
    Also the CSV rows of the route table: calls replaced by 'Station n' unless the user ticks
    'export calls', hosts never in plain text.
"""
import time
from dataclasses import dataclass, field
from typing import Callable, List

from core.statistics.log_ring import scrub
from core.statistics.periods import period
from core.statistics.provider import ROUTE_COLUMNS

OVERVIEW = 'overview'
PERIODS = ('24h', '7d', '30d', '1y')


@dataclass
class RouteRequest:
    """ hub.cached(kind, provider_id, callback, **args) """
    kind: str                               # 'kpis' | 'routes' | 'route_detail'
    provider_id: str
    args: dict = field(default_factory=dict)


class RouteAuditModel:
    def __init__(self, hub, clock: Callable[[], float] = time.time):
        self._hub = hub
        self._clock = clock
        self._listeners = []
        self.period_name = '7d'
        self.start, self.end = period(self.period_name, clock())
        self.area = OVERVIEW
        self.port = ''
        self.search = ''
        self.route_id = ''

    def subscribe(self, fnc):
        """ fnc(what): 'range' 'area' 'filter' 'route' """
        self._listeners.append(fnc)

    def _changed(self, what):
        for fnc in list(self._listeners):
            fnc(what)

    # ---------------------------------------------------------------- navigation
    def providers(self) -> list:
        """ route providers of the hub: [{id, title_key, available, reason}] """
        return [p for p in self._hub.providers() if p.get('area') == 'routes']

    def nav(self) -> list:
        out = [{'id': OVERVIEW, 'title_key': 'ra_overview', 'available': True, 'reason': ''}]
        out += [{'id': p['id'], 'title_key': p['title_key'], 'available': p['available'], 'reason': p['reason']}
                for p in self.providers()]
        return out

    def select(self, area: str) -> bool:
        if area != OVERVIEW and not any(p['id'] == area and p['available'] for p in self.providers()):
            return False
        if area == self.area:
            return True
        self.area, self.route_id = area, ''
        self._changed('area')
        return True

    def set_period(self, name: str):
        if name not in PERIODS:
            raise ValueError(f'unknown period {name!r}')
        self.period_name = name
        self.start, self.end = period(name, self._clock())
        self._changed('range')

    def refresh(self):
        """ the period follows the clock """
        self.start, self.end = period(self.period_name, self._clock())
        self._changed('range')

    def set_filter(self, port=None, search=None):
        changed = False
        if port is not None and port != self.port:
            self.port, changed = port, True
        if search is not None and search != self.search:
            self.search, changed = search, True
        if changed:
            self._changed('filter')

    def select_route(self, route_id: str):
        if route_id != self.route_id:
            self.route_id = route_id or ''
            self._changed('route')

    # ---------------------------------------------------------------- requests
    def filters(self) -> dict:
        return {'port': self.port, 'search': self.search}

    def requests(self) -> List[RouteRequest]:
        rng = {'start': self.start, 'end': self.end}
        if self.area == OVERVIEW:
            return [RouteRequest('kpis', p['id'], dict(rng)) for p in self.providers() if p['available']]
        out = [RouteRequest('kpis', self.area, dict(rng)),
               RouteRequest('routes', self.area, dict(rng, filters=self.filters()))]
        if self.route_id:
            out.append(RouteRequest('route_detail', self.area, dict(rng, route_id=self.route_id)))
        return out


# ---------------------------------------------------------------- export (PLAN §4.3)
def path_text(path, direct: str) -> str:
    return ' > '.join(path) if path else direct


def export_rows(rows, with_calls: bool, direct: str = 'direct', mask_host=None) -> list:
    """ route table rows (ROUTE_COLUMNS) -> CSV rows without the id: target, path, port, last, heard,
    connects, ok, quality. with_calls False: every call becomes 'Station n' (same call, same n, in target
    and path); IP addresses and other secrets always cleaned (log_ring.scrub; mask_host default: the
    installation key of cfg.log_helpers). """
    names = {}

    def call(text):
        text = str(text or '')
        if with_calls or not text:
            return text
        if text not in names:
            names[text] = f'Station {len(names) + 1}'
        return names[text]

    def hosts(text):
        return scrub(text, mask_host) if mask_host else scrub(text)

    out = []
    idx = {c: i for i, c in enumerate(ROUTE_COLUMNS)}
    for row in rows or []:
        target = hosts(call(row[idx['target']]))          # the target first: 'Station 1' is the first target
        path = [hosts(call(h)) for h in (row[idx['path']] or [])]
        out.append([target, path_text(path, direct), hosts(row[idx['port']] or ''),
                    row[idx['last']], row[idx['heard']], row[idx['connects']], row[idx['ok']],
                    row[idx['quality']]])
    return out
