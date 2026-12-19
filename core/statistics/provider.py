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
from typing import List, Optional, Tuple

from core.statistics.types import Event, Kpi, MetricDef, Query, SeriesSet, Snapshot, Table, TableDef, ViewDef


class StatProvider:
    id = ''                     # short, unique: 'ports', 'routing', 'bbs' ...
    title_key = ''              # string table key of the area name
    order = 100                 # position in the navigation
    public = False              # True: also for non-sysop CLI users (DEV-CLI S2)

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

    def snapshot(self) -> Optional[Snapshot]:
        """ optional: state NOW from memory only (no file/DB access) """
        return None

    def describe(self) -> dict:
        return {
            'id': self.id,
            'title_key': self.title_key,
            'order': self.order,
            'public': self.public,
            'metrics': [m.to_dict() for m in self.metrics()],
            'tables': [t.to_dict() for t in self.tables()],
            'views': [v.to_dict() for v in self.views()],
        }
