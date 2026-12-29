"""
    PoPT - statistics window: view model (Tk-free, testable without a display, B-0049).

    Like the other *_model.py of the GUI: this module imports no Tk/matplotlib/gui.* (the gui
    package itself does, so 'Tk-free' means the code, tested by its imports).
    Holds what the window shows: period and resolution, area (provider) and view, selected
    entities, comparison period and the zoom/shift history. requests() turns the open view into
    hub requests (kind, provider id, arguments for StatisticsHub.cached()); the window runs them
    in the hub thread and draws the results. No Tk, no gui.* imports.
"""
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, List, Optional

from core.statistics.audit import AUDIT_SEVERITIES, DEFAULT_SEVERITIES
from core.statistics.periods import PERIODS, period
from core.statistics.types import Query

OVERVIEW = 'overview'                       # dashboard area (hub: kpis + events of all providers)
AUDIT = 'audit'                             # events area (PRIO 71: events of all providers, filters)
FIXED_AREAS = (OVERVIEW, AUDIT)             # areas of the window itself, not of a provider
PERIOD_NAMES = tuple(PERIODS) + ('all',)
RESOLUTIONS = ('auto', 'minute', 'hour', 'day')
COMPARE_MODES = ('', 'prev', 'year')        # off | period before | same period a year before
TABLE_PANELS = ('table', 'pie', 'histogram')   # refs[0] is a table id
SERIES_PANELS = ('timeseries', 'stacked', 'bar', 'heatmap', 'profile')
ENTITY_PANEL = -2                           # PanelRequest.panel of the entity list (selection bar)
HOUR_PANELS = ('heatmap', 'profile')        # need hour buckets whatever the resolution
ALL_FALLBACK_DAYS = 5 * 365                 # 'all' without known oldest data
HISTORY_MAX = 20
MIN_SPAN = 60.0


@dataclass
class PanelRequest:
    """ One hub request of a panel: hub.cached(kind, provider_id, callback, **args) """
    panel: int                              # index in the view's panels (-1: overview parts, -2: entities)
    kind: str                               # 'series' | 'table' | 'kpis' | 'events' | 'entities'
    provider_id: str
    args: dict = field(default_factory=dict)
    compare: bool = False                   # comparison period (drawn dashed / as delta)


class StatViewModel:
    def __init__(self, hub, clock: Callable[[], float] = time.time, oldest: Callable[[], Optional[float]] = None):
        """ hub: StatisticsHub (providers/describe only, data goes through requests());
        oldest() -> epoch second of the oldest data for 'all' (None: ALL_FALLBACK_DAYS) """
        self._hub = hub
        self._clock = clock
        self._oldest = oldest
        self._listeners = []
        self._describe = {}
        self.period_name = '24h'            # '' = custom range (zoomed/shifted/entered)
        self.start, self.end = period('24h', clock())
        self.resolution = 'auto'
        self.area = OVERVIEW
        self.view_id = ''
        self.compare = ''
        self._entities = {}                 # (provider id, entity type) -> [entity ids] (missing: all)
        self._history = []                  # previous (period_name, start, end)
        self.ev_severities = set(DEFAULT_SEVERITIES)    # audit area filters (no new hub request)
        self.ev_areas = None                # provider ids, None = all
        self.ev_text = ''
        self.ev_kind = ''                   # '' = every kind

    # ---------------------------------------------------------------- listeners
    def subscribe(self, fnc):
        """ fnc(what) after every change; what: 'range' 'resolution' 'view' 'entities' 'compare'
        'filter' (audit area: shown rows only, the data stays) """
        self._listeners.append(fnc)

    def _changed(self, what):
        for fnc in list(self._listeners):
            fnc(what)

    # ---------------------------------------------------------------- navigation
    def describe(self, provider_id: str) -> dict:
        if provider_id not in self._describe:
            got = self._hub.describe(provider_id)
            if not got:
                return {}           # NETMAP-LEER (R73): no answer is not kept - read again at the next use
            self._describe[provider_id] = got
        return self._describe[provider_id]

    def nav(self) -> list:
        """ [{id, title_key, available, reason, views: [{id, title_key}], loading}], overview first; loading: the
        provider's description is not there yet (its views follow) """
        out = [{'id': OVERVIEW, 'title_key': 'stat_area_overview', 'available': True, 'reason': '',
                'views': [], 'loading': False},
               {'id': AUDIT, 'title_key': 'stat_area_audit', 'available': True, 'reason': '', 'views': [],
                'loading': False}]
        for info in self._hub.providers():
            if info.get('area', 'stats') != 'stats':
                continue                    # route audit providers have their own window (PRIO 73)
            views = []
            loading = False
            if info['available']:
                desc = self.describe(info['id'])
                loading = not desc          # GUI-2-112: its description is on the way (remote GUI: never waited for)
                views = [{'id': v['id'], 'title_key': v['title_key']} for v in desc.get('views', [])]
            out.append({'id': info['id'], 'title_key': info['title_key'], 'available': info['available'],
                        'reason': info['reason'], 'views': views, 'loading': loading})
        return out

    def refresh_nav(self):
        """ forget provider descriptions (a provider came or went) """
        self._describe = {}

    def select(self, area: str, view_id: str = ''):
        """ area = OVERVIEW, AUDIT or a provider id; view_id '' = first view of the area """
        if area not in FIXED_AREAS:
            if not any(i['id'] == area and i['available'] for i in self._hub.providers()):
                return False
            views = self.describe(area).get('views', [])
            ids = [v['id'] for v in views]
            if not ids:
                return False
            if view_id not in ids:
                view_id = ids[0]
        else:
            view_id = ''
        if (area, view_id) == (self.area, self.view_id):
            return True
        self.area, self.view_id = area, view_id
        self._changed('view')
        return True

    def panels(self) -> list:
        """ panel dicts (PanelDef.to_dict()) of the open view; [] for the overview and the audit area """
        if self.area in FIXED_AREAS:
            return []
        for view in self.describe(self.area).get('views', []):
            if view['id'] == self.view_id:
                return list(view.get('panels', []))
        return []

    def entity_type(self):
        """ entity type of the open view (first metric or table of its non-kpi panels that has one),
        None: no selection """
        desc = self.describe(self.area) if self.area not in FIXED_AREAS else {}
        defs = {m['id']: m for m in desc.get('metrics', [])}
        defs.update({t['id']: t for t in desc.get('tables', [])})
        for panel in self.panels():
            if panel.get('type') == 'kpi':
                continue                        # tiles are totals, a selection would not change them
            for ref in panel.get('refs') or []:
                etype = defs.get(ref, {}).get('entity_type')
                if etype:
                    return etype
        return None

    # ---------------------------------------------------------------- entities
    def _sel_key(self, provider_id: str = None, entity_type: str = None) -> tuple:
        """ the selection is kept per (provider, entity type): one provider may offer several types
        (sensors: 'sensor' and 'host_sensor'), a choice in one view must not reach the other """
        pid = provider_id or self.area
        if entity_type is None and pid == self.area:
            entity_type = self.entity_type()
        return pid, entity_type

    def entities(self, provider_id: str = None, entity_type: str = None):
        """ selected entity ids of a provider (of the open view's entity type), None = all """
        sel = self._entities.get(self._sel_key(provider_id, entity_type))
        return list(sel) if sel is not None else None

    def set_entities(self, ids, provider_id: str = None, entity_type: str = None):
        key = self._sel_key(provider_id, entity_type)
        new = None if ids is None else sorted({str(i) for i in ids})
        if self._entities.get(key) == new:
            return
        if new is None:
            self._entities.pop(key, None)
        else:
            self._entities[key] = new
        self._changed('entities')

    # ---------------------------------------------------------------- period
    @property
    def span(self) -> float:
        return self.end - self.start

    def _push(self):
        self._history.append((self.period_name, self.start, self.end))
        del self._history[:-HISTORY_MAX]

    def _set(self, name, start, end, push=True):
        if (name, start, end) == (self.period_name, self.start, self.end):
            return
        if push:
            self._push()
        self.period_name, self.start, self.end = name, start, end
        self._changed('range')

    def _preset(self, name):
        now = self._clock()
        if name == 'all':
            oldest = self._oldest() if self._oldest else None
            start = oldest if oldest and oldest < now else now - ALL_FALLBACK_DAYS * 86400
            return start, now
        return period(name, now)

    def set_period(self, name: str):
        if name not in PERIOD_NAMES:
            raise ValueError(f'unknown period {name!r}')
        self._set(name, *self._preset(name))

    def set_range(self, start: float, end: float):
        """ custom range (entered or zoomed); swapped if reversed, at least MIN_SPAN, not past now """
        start, end = sorted((float(start), float(end)))
        end = min(end, self._clock())
        start = min(start, end - MIN_SPAN)
        self._set('', start, end)

    zoom = set_range

    def shift(self, direction: int):
        """ move by one span back (-1) or forward (+1, not past now) """
        step = self.span * (1 if direction > 0 else -1)
        now = self._clock()
        end = min(self.end + step, now)
        start = end - self.span
        self._set('', start, end)

    def back(self) -> bool:
        """ previous range (zoom/shift history) """
        if not self._history:
            return False
        name, start, end = self._history.pop()
        self._set(name, start, end, push=False)
        return True

    @property
    def can_back(self) -> bool:
        return bool(self._history)

    def refresh(self):
        """ preset periods follow the clock (end = now); custom ranges stay """
        if self.period_name:
            self._set(self.period_name, *self._preset(self.period_name), push=False)

    # ---------------------------------------------------------------- resolution, comparison
    def set_resolution(self, res: str):
        if res not in RESOLUTIONS:
            raise ValueError(f'unknown resolution {res!r}')
        if res != self.resolution:
            self.resolution = res
            self._changed('resolution')

    def set_compare(self, mode: str):
        if mode not in COMPARE_MODES:
            raise ValueError(f'unknown comparison {mode!r}')
        if mode != self.compare:
            self.compare = mode
            self._changed('compare')

    def compare_range(self):
        """ (start, end) of the comparison period, None when off """
        if self.compare == 'prev':
            return self.start - self.span, self.start
        if self.compare == 'year':
            def year_back(ts):
                dt = datetime.fromtimestamp(ts)
                try:
                    return dt.replace(year=dt.year - 1).timestamp()
                except ValueError:                  # 29 February
                    return dt.replace(year=dt.year - 1, day=28).timestamp()
            return year_back(self.start), year_back(self.end)
        return None

    # ---------------------------------------------------------------- audit filters
    def set_event_filter(self, severities=None, area_ids=..., text=None, kind=None):
        """ audit area: severities (iterable of AUDIT_SEVERITIES), area_ids (None = all, ... = unchanged),
        text (search), kind ('' = all); only changed parts count """
        changed = False
        if severities is not None:
            sev = {s for s in severities if s in AUDIT_SEVERITIES}
            if sev != self.ev_severities:
                self.ev_severities, changed = sev, True
        if area_ids is not ...:
            areas = None if area_ids is None else {str(a) for a in area_ids}
            if areas != self.ev_areas:
                self.ev_areas, changed = areas, True
        if text is not None and text != self.ev_text:
            self.ev_text, changed = text, True
        if kind is not None and kind != self.ev_kind:
            self.ev_kind, changed = kind, True
        if changed:
            self._changed('filter')

    # ---------------------------------------------------------------- requests
    def requests(self) -> List[PanelRequest]:
        """ hub requests of the open view (comparison requests after the normal ones) """
        if self.area == AUDIT:              # one request; filters work on its result (no comparison)
            return [PanelRequest(-1, 'audit', '', {'start': self.start, 'end': self.end})]
        if self.area == OVERVIEW:
            out = [PanelRequest(-1, 'kpis', '', {'start': self.start, 'end': self.end}),
                   PanelRequest(-1, 'events', '', {'start': self.start, 'end': self.end})]
            cmp_range = self.compare_range()
            if cmp_range:
                out.append(PanelRequest(-1, 'kpis', '', {'start': cmp_range[0], 'end': cmp_range[1]},
                                        compare=True))
            return out
        out = []
        ranges = [((self.start, self.end), False)]
        cmp_range = self.compare_range()
        if cmp_range:
            ranges.append((cmp_range, True))
        entity_ids = self.entities()
        etype = self.entity_type()
        if etype:
            out.append(PanelRequest(ENTITY_PANEL, 'entities', self.area,
                                    {'entity_type': etype, 'start': self.start, 'end': self.end}))
        for idx, panel in enumerate(self.panels()):
            kinds = (panel.get('options') or {}).get('events')
            if kinds:
                out.append(PanelRequest(idx, 'events', self.area,
                                        {'start': self.start, 'end': self.end, 'kinds': list(kinds)}))
        for (start, end), is_cmp in ranges:
            for idx, panel in enumerate(self.panels()):
                req = self._panel_request(idx, panel, start, end, entity_ids, is_cmp)
                if req is not None:
                    out.append(req)
        return out

    def _table_entity_type(self, table_id: str):
        tables = {t['id']: t for t in self.describe(self.area).get('tables', [])}
        return (tables.get(table_id) or {}).get('entity_type')

    def _panel_request(self, idx, panel, start, end, entity_ids, is_cmp):
        ptype, refs = panel.get('type'), panel.get('refs') or []
        if ptype in TABLE_PANELS and refs:
            if is_cmp:
                return None                         # tables/pies: no comparison
            if ptype == 'table' and self._table_entity_type(refs[0]):
                entity_ids = None                   # R48: the entity table lists all, a click picks for the charts
            return PanelRequest(idx, 'table', self.area, {'table_id': refs[0], 'start': start, 'end': end,
                                                          'entity_ids': entity_ids,
                                                          'limit': int(panel.get('options', {}).get('top', 200))})
        if ptype == 'kpi':
            return PanelRequest(idx, 'kpis', self.area, {'start': start, 'end': end}, compare=is_cmp)
        if ptype in SERIES_PANELS and refs:
            if is_cmp and ptype in HOUR_PANELS:
                return None
            res = 'hour' if ptype in HOUR_PANELS else self.resolution
            query = Query(metric_ids=list(refs), start=start, end=end, resolution=res, entity_ids=entity_ids)
            return PanelRequest(idx, 'series', self.area, {'query': query}, compare=is_cmp)
        return None
