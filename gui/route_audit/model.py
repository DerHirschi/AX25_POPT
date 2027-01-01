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

from core.statistics.scrub import scrub
from core.statistics.periods import period
import core.statistics.route_findings as rf
from core.statistics.route_const import ROUTE_COLUMNS

OVERVIEW = 'overview'
SUGGESTIONS = 'suggestions'             # R6: the suggestions of core/route_audit (not a provider)
PERIODS = ('24h', '7d', '30d', '1y')
ROUTES_TAB = 'routes'


@dataclass
class RouteRequest:
    """ hub.cached(kind, provider_id, callback, **args) """
    kind: str                               # 'kpis' | 'routes' | 'route_detail' | 'table' | 'suggestions'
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
        self.tab = ROUTES_TAB              # sub tab of the provider: 'routes' or one of its tables()
        self.show_hidden = False           # suggestions: list the hidden ones too
        self.show_resolved = False         # KOORDINATION>BBS-296: list the resolved ones too (to take the mark back)
        self.suggestion_id = ''            # chosen suggestion
        self._rev = 0                      # new suggestions request (cache key) after hide/unhide/open
        self._force = False                # opening the suggestions: run the rules now (not throttled)

    def subscribe(self, fnc):
        """ fnc(what): 'range' 'area' 'filter' 'route' 'tab' 'suggestion' """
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
        provs = self.providers()
        out += [{'id': p['id'], 'title_key': p['title_key'], 'available': p['available'], 'reason': p['reason']}
                for p in provs]
        out.append({'id': SUGGESTIONS, 'title_key': 'ra_suggestions', 'available': True, 'reason': ''})
        return out

    def select(self, area: str) -> bool:
        if area not in (OVERVIEW, SUGGESTIONS) and not any(p['id'] == area and p['available']
                                                           for p in self.providers()):
            return False
        if area == self.area:
            return True
        self.area, self.route_id, self.tab, self.suggestion_id = area, '', ROUTES_TAB, ''
        if area == SUGGESTIONS:
            self._force, self._rev = True, self._rev + 1
        self._changed('area')
        return True

    # ---------------------------------------------------------------- suggestions (R6)
    def set_show_hidden(self, on: bool):
        if bool(on) != self.show_hidden:
            self.show_hidden = bool(on)
            self._changed('filter')

    def set_show_resolved(self, on: bool):
        if bool(on) != self.show_resolved:
            self.show_resolved = bool(on)
            self._changed('filter')

    def select_suggestion(self, suggestion_id: str):
        if suggestion_id != self.suggestion_id:
            self.suggestion_id = suggestion_id or ''
            self._changed('suggestion')

    def suggestions_changed(self):
        """ after hide/unhide: ask the engine again (new cache key, not forced: the rules did not change) """
        self._rev += 1
        self._changed('filter')

    def tables(self) -> list:
        """ further tables of the open provider (sub tabs besides 'routes'): [TableDef as dict] """
        if self.area in (OVERVIEW, SUGGESTIONS):
            return []
        desc = self._hub.describe(self.area) or {}
        return [t for t in desc.get('tables', []) or [] if t.get('id') != ROUTES_TAB]

    def counted_hops(self) -> bool:
        """ the open provider's hops are a plain count (route_findings.COUNTED_KINDS: BBS boxes of R: lines) """
        if self.area in (OVERVIEW, SUGGESTIONS):
            return False
        return (self._hub.describe(self.area) or {}).get('route_kind') in rf.COUNTED_KINDS

    def tabs(self) -> list:
        """ [(tab id, title key)]: the route table first, then the provider's other tables """
        if self.area in (OVERVIEW, SUGGESTIONS):
            return []
        return [(ROUTES_TAB, 'ra_tab_routes')] + [(t['id'], t.get('title_key', t['id'])) for t in self.tables()]

    def select_tab(self, tab: str) -> bool:
        if tab not in [t for t, _k in self.tabs()]:
            return False
        if tab != self.tab:
            self.tab = tab
            self._changed('tab')
        return True

    def has_findings(self) -> bool:
        """ the provider delivers the neighbour table of the live findings (route_findings) """
        return any(t['id'] == rf.NEIGHBOUR_TABLE for t in self.tables())

    def hours(self) -> float:
        return rf.hours_of(self.start, self.end)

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
        if self.area in (OVERVIEW, SUGGESTIONS):
            # the suggestions do not depend on the period (rules read their own window, route_audit_cfg)
            sug = RouteRequest('suggestions', '', {'with_hidden': self.area == SUGGESTIONS and self.show_hidden,
                                                   'with_resolved': self.area == SUGGESTIONS and self.show_resolved,
                                                   'force': self._force, 'rev': self._rev})
            self._force = False
            if self.area == SUGGESTIONS:
                return [sug]
            return [RouteRequest('kpis', p['id'], dict(rng)) for p in self.providers() if p['available']] + [sug]
        out = [RouteRequest('kpis', self.area, dict(rng)),
               RouteRequest('routes', self.area, dict(rng, filters=self.filters()))]
        if self.route_id:
            out.append(RouteRequest('route_detail', self.area, dict(rng, route_id=self.route_id)))
        tables = {self.tab} if self.tab != ROUTES_TAB else set()
        if self.has_findings():
            tables.add(rf.NEIGHBOUR_TABLE)        # the tiles count the findings on every sub tab
        for table_id in sorted(tables):
            out.append(RouteRequest('table', self.area, dict(rng, table_id=table_id)))
        return out


# ---------------------------------------------------------------- live findings (route_findings)
def port_filter(text, ports=None) -> tuple:
    """ (filter value, ok) of the field 'Port:' (user find R71: a call typed there filtered every route away
    without a word). The providers compare the filter with the port number or 'n name'. ok False: no such port -
    the window sets no port filter and marks the field. ports: {port id: name} of the configuration; None or {}:
    only a number counts (no list to check it against) """
    text = str(text or '').strip()
    if not text:
        return '', True
    ports = ports or {}
    if text.isdigit():
        return (text, True) if not ports or int(text) in ports else ('', False)
    want = text.upper()
    for pid, name in ports.items():
        name = str(name or '').strip()
        if name and want in (name.upper(), f'{pid} {name}'.upper()):
            return str(pid), True
    return '', False


def neighbour_view(rows, hours: float) -> list:
    """ neighbour table rows -> [(row dict, findings)], strongest findings first, then by name """
    out = [(rf.as_dict(row), rf.neighbour_findings(row, hours)) for row in rows or []]
    rank = {key: idx for idx, key in enumerate(rf.FINDINGS)}
    out.sort(key=lambda e: (min([rank[f] for f in e[1]] or [len(rank)]), str(e[0].get('nbr') or '')))
    return out


def _hops(row) -> tuple:
    """ (hops or None, assumed) of a route table row """
    idx, aidx = ROUTE_COLUMNS.index('hops'), ROUTE_COLUMNS.index('hops_assumed')
    hops = row[idx] if len(row) > idx else None
    return hops, bool(row[aidx]) if len(row) > aidx else False


def route_hops(rows) -> list:
    """ [(hops or None, assumed)] of route table rows """
    return [_hops(row) for row in rows or []]


def hops_states(rows, counted: bool = False) -> list:
    """ route_findings.hops_state() of every route table row (counted: RouteAuditModel.counted_hops) """
    return [rf.hops_state(hops, assumed=assumed, counted=counted) for hops, assumed in route_hops(rows)]


# ---------------------------------------------------------------- export (PLAN §4.3)
def path_text(path, direct: str) -> str:
    return ' > '.join(path) if path else direct


def export_rows(rows, with_calls: bool, direct: str = 'direct', mask_host=None, counted: bool = False) -> list:
    """ route table rows (ROUTE_COLUMNS) -> CSV rows without the id: target, path, port, last, heard,
    connects, ok, quality, hops ('10?' unknown, '(10)' assumed, '∞' unreachable, '' not given). with_calls False: every
    call becomes 'Station n' (same call, same n, in target and path); IP addresses and other secrets
    always cleaned (log_ring.scrub; mask_host default: the installation key of cfg.log_helpers). """
    call, hosts = _maskers(with_calls, mask_host)
    out = []
    idx = {c: i for i, c in enumerate(ROUTE_COLUMNS)}
    for row in rows or []:
        target = hosts(call(row[idx['target']]))          # the target first: 'Station 1' is the first target
        path = [hosts(call(h)) for h in (row[idx['path']] or [])]
        hops, assumed = _hops(row)
        out.append([target, path_text(path, direct), hosts(row[idx['port']] or ''),
                    row[idx['last']], row[idx['heard']], row[idx['connects']], row[idx['ok']],
                    row[idx['quality']],
                    rf.hops_text(hops, assumed=assumed, counted=counted) if hops is not None else ''])
    return out


def _maskers(with_calls: bool, mask_host=None):
    """ (call, hosts): call() replaces every call by 'Station n' (same call, same n) unless with_calls;
    hosts() cleans IP addresses and other secrets (log_ring.scrub) """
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
    return call, hosts


NEIGHBOUR_EXPORT = ('nbr', 'finding', 'port', 'tries', 'tries_failed', 'ups', 'downs', 'flaps', 'echo', 'pingpong',
                    'p11', 'last')


def export_neighbour_rows(view, with_calls: bool, finding_text=str, mask_host=None) -> list:
    """ neighbour_view() entries -> CSV rows in NEIGHBOUR_EXPORT order (calls masked as in export_rows) """
    call, hosts = _maskers(with_calls, mask_host)
    out = []
    for row, found in view or []:
        cells = []
        for col in NEIGHBOUR_EXPORT:
            if col == 'nbr':
                cells.append(hosts(call(row.get('nbr'))))
            elif col == 'finding':
                cells.append(', '.join(finding_text(f) for f in found))
            elif col == 'port':
                cells.append(hosts(row.get('port') or ''))
            else:
                cells.append(row.get(col))
        out.append(cells)
    return out


# PRIO 96 9.3 (ROUTING_STABILITAET.md): the window shows the nine stability counters in four columns (nine would
# be ~1325 px at 1280x720); the query, provider export and CLI table keep all nine. None = no hour with a record
STAB_VIEW = (('susp', ('tnn64', 'p3', 'p4', 'p5')), ('ref_flood', ('out_refused', 'flood')),
             ('held', ('hold_unreach', 'hold_s')), ('demoted_h', ('demoted_h',)))
STAB_TIP = {'susp': ('tnn64', 'p3', 'p4', 'p5')}
STAB_TIP_KEYS = {'tnn64': 'ra_lb_c_tnn64', 'p3': 'ra_lb_c_p3', 'p4': 'ra_lb_c_p4', 'p5': 'ra_lb_c_p5'}


def stab_cell(row: dict, col: str) -> str:
    """ text of a stability column: 'Susp.' the sum, the others 'a/b'; '–' for hours before R68 (None) """
    keys = dict(STAB_VIEW)[col]
    values = [row.get(k) for k in keys]
    if all(v is None for v in values):
        return '–'
    values = [int(v or 0) for v in values]
    if col == 'susp':
        return str(sum(values))
    return '/'.join(str(v) for v in values)


def stab_tip(row: dict, col: str, tr) -> str:
    """ the single values behind a 'Susp.' cell ('' for the other columns and without a record) """
    keys = STAB_TIP.get(col)
    if not keys or all(row.get(k) is None for k in keys):
        return ''
    return '\n'.join(f"{tr(STAB_TIP_KEYS[k])}: {int(row.get(k) or 0)}" for k in keys)
