"""
    PoPT - statistics: base class of a statistics provider.

    A provider lives in its own area (core/routing/stat_provider.py, bbs/bbs_stat_provider.py ...)
    and is registered at the hub with a factory path 'package.module:make'; make(popt_core)
    returns the provider. Rules (doc/specs/statistics_provider.txt):
      * read only, thread safe, fast (about < 200 ms per call, snapshot() < 50 ms)
      * no Tk, no gui.* imports; JSON-ready return values (core/statistics/types.py)
      * counters as sums per bucket, gauges as min/max/sum+count - never stored means
      * no passwords/login data, hosts only masked (cfg/log_helpers.mask_host)
    Errors raised here are caught by the hub (logged throttled, panel shows 'not available').
"""
import logging
from typing import List, Optional, Tuple

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

from core.statistics.types import Condition, Event, Kpi, MetricDef, Query, SeriesSet, Snapshot, Table, TableDef, ViewDef


class StatProvider:
    id = ''                     # short, unique: 'ports', 'routing', 'bbs' ...
    title_key = ''              # string table key of the area name
    order = 100                 # position in the navigation
    public = False              # True: also for non-sysop CLI users (DEV-CLI S2)
    area = 'stats'              # 'stats': statistics window | 'routes': route audit window (RouteProvider)

    def available(self) -> Tuple[bool, str]:
        """ (True, '') or (False, reason string table key) """
        return True, ''

    def metrics(self) -> List[MetricDef]:
        return []

    def tables(self) -> List[TableDef]:
        return []

    def views(self) -> List[ViewDef]:
        return []

    def entities(self, entity_type: str, start: float, end: float) -> list:
        return []

    def series(self, query: Query) -> Optional[SeriesSet]:
        return None

    def table(self, table_id: str, start: float, end: float, entity_ids=None, limit: int = 200) -> Optional[Table]:
        return None

    def kpis(self, start: float, end: float) -> List[Kpi]:
        return []

    def events(self, start: float, end: float, kinds=None) -> List[Event]:
        return []

    def coverage(self) -> dict:
        """ {resolution: oldest epoch second with data} - the hub picks 'auto' resolutions from it """
        return {}

    # states NOW and their acknowledgement (audit area, doc/specs/statistics_provider.txt section 10)
    acks = False                # True: ack() sets the owner's own acknowledgement (one state, e.g. security)

    def conditions(self) -> List[Condition]:
        """ optional: what is wrong NOW, from memory only (cheap, called every 30 s while a window shows it) """
        return []

    def ack(self, keys, who: str = 'GUI') -> int:
        """ optional (acks True): acknowledge the conditions keys at the owner ('seen'); returns how many were
        acknowledged. Providers without acks: the window only dims the rows itself. """
        return 0

    def snapshot(self) -> Optional[Snapshot]:
        """ optional: state NOW from memory only (no file/DB access) """
        return None

    def describe(self) -> dict:
        return {
            'id': self.id,
            'title_key': self.title_key,
            'order': self.order,
            'public': self.public,
            'area': self.area,
            'metrics': [m.to_dict() for m in self.metrics()],
            'tables': [t.to_dict() for t in self.tables()],
            'views': [v.to_dict() for v in self.views()],
        }


def log_source_error(provider_id: str, source: str):
    """ call in an except block: a data source failed. Logged with traceback at most once a minute per
    provider and source (AP-10) - the provider still answers 'no data', but a broken MH list or DB no
    longer looks like an empty one. """
    log_throttled(logger, logging.WARNING, ('stat-source', provider_id, source),
                  f'Statistics: {provider_id}: reading {source} failed', exc_info=True)


# ================================================================ route audit (PRIO 73, planung/ROUTEN_AUDIT/PLAN.md)
from core.statistics.route_const import ROUTE_COLUMNS, ROUTE_KINDS  # noqa: E402,F401 (pure part, R58)


class RouteProvider(StatProvider):
    """ A provider of the route audit window (area 'routes'; the statistics window does not show it).
    routes() rows follow ROUTE_COLUMNS:
        id       str, unique within the provider (route_detail key)
        target   station / node / BBS the route leads to
        path     [hop, ...] between us and the target ([] = direct)
        port     port name or ''
        last     epoch second of the last use or hearing, None = unknown
        heard    epoch second the route was last heard, None = not heard
        connects attempts in the range, None = not counted
        ok       successful ones, None = not counted
        quality  0..100 (percent) or None
        hops     optional (rows may end before it): INP3 hop count, None = unknown; 10/11 and
                 > l3_max_lt are judged by core/statistics/route_findings.hops_state
        hops_assumed optional: True = PoPT's own default (NODES / LEARN routes), not reported
    Further tables() (e.g. route_findings.NEIGHBOUR_TABLE) appear as sub tabs of the provider.
    Everything else (metrics, series, events, kpis) as for every StatProvider. Tk-free, read only. """
    area = 'routes'
    route_kind = ''

    def describe(self) -> dict:
        """ + 'route_kind': the window judges the hops of a kind in route_findings.COUNTED_KINDS (BBS boxes from
            R: lines) as a plain count, not as a NET/ROM hop field (10/11 'unknown', > l3_max_lt unreachable) """
        return dict(StatProvider.describe(self), route_kind=self.route_kind)

    def routes(self, start: float, end: float, filters: Optional[dict] = None) -> Optional[Table]:
        """ filters: {'port': name, 'search': text} (both optional) """
        return None

    def route_detail(self, route_id: str, start: float, end: float) -> Optional[dict]:
        """ {'chain': [hop, ...] from us to the target, 'rows': [[time, text_key, params], ...],
        'facts': {key: value}} or None """
        return None

    def facts(self) -> dict:
        """ raw data for the suggestion rules (R6), memory only, cheap """
        return {}

