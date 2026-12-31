"""
    PoPT - statistics: data types shared by the statistics hub, its providers and the readers
    (GUI, CLI, later the remote GUI interface).

    Core module: no Tk, Python >= 3.8. Every type is a plain dataclass whose fields hold only
    str/int/float/bool/None/list/dict, so to_dict() gives JSON-ready data (B-0049).
    Values are metric and unformatted; units are converted and formatted by the reader
    (cfg/units.py). Texts are string table keys (title_key), not translated text.

    Spec: doc/specs/statistics_provider.txt
"""
from dataclasses import asdict, dataclass, field
from typing import List, Optional

# units a metric/column may carry (reader converts/formats them)
UNITS = ('count', 'bytes', 'bytes_s', 'percent', 'ms', 's', 'distance', 'temperature',
         'pressure', 'wind', 'rain', 'humidity', 'text', 'time', 'number',  # number: plain decimal (load)
         'key')       # key: the cell is a string table key, the window shows its text (CLI/CSV: the key)
# counter: sum per bucket | gauge: min/mean/max | peak: max per bucket | ratio: a / b (hub)
KINDS = ('counter', 'gauge', 'peak', 'ratio')
RESOLUTIONS = ('minute', 'hour', 'day')
PANEL_TYPES = ('timeseries', 'stacked', 'bar', 'heatmap', 'profile', 'pie', 'histogram', 'table', 'kpi')
SEVERITIES = ('ok', 'info', 'warn', 'alarm')
# WEB-76 (user): a row of "the rest" (frames of no known type, reasons past the limit) - a string table key in any
# column; the window shows its text ("übrige"), CLI/CSV the key. No unlabelled helper keys ('?', '…') as rows.
ROW_REST = 'stat_row_rest'
ROW_NO_SERVICE = 'stat_row_no_service'     # an event or action without a service (security, was '-')
ROW_MANUAL = 'stat_row_manual'             # a ban without rule and source (security, was 'manual')
ROW_KEYS = (ROW_REST, ROW_NO_SERVICE, ROW_MANUAL)
# CSV (WEB-76 review): readable words for a spreadsheet, not the string table keys
ROW_CSV = {ROW_REST: 'other', ROW_NO_SERVICE: 'no service', ROW_MANUAL: 'manual'}
# a total row whose first cell is 'key|arg|arg' (WEB-76): the window shows the string table text of key, formatted
# with the args (e.g. "Summe der Top 20"); a first cell 'Total' / 'Total 12' stays as before
TOTAL_KEY_SEP = '|'


class _Base:
    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MetricDef(_Base):
    id: str
    title_key: str
    unit: str = 'count'
    kind: str = 'counter'
    entity_type: Optional[str] = None       # None | 'port' | 'link' | 'node' | 'station' | 'service' | 'bbs'
    resolutions: List[str] = field(default_factory=lambda: list(RESOLUTIONS))
    ratio_of: Optional[List[str]] = None    # kind 'ratio': [numerator metric id, denominator metric id]
    cli_label: str = ''                     # <= 12 ASCII chars for the CLI (DEV-CLI S1)
    public: bool = True                     # may only restrict the provider's public flag


@dataclass
class ColumnDef(_Base):
    id: str
    title_key: str
    unit: str = 'count'
    cli_label: str = ''


@dataclass
class TableDef(_Base):
    id: str
    title_key: str
    columns: List[ColumnDef] = field(default_factory=list)
    default_sort: str = ''
    entity_type: Optional[str] = None
    public: bool = True


@dataclass
class PanelDef(_Base):
    type: str
    refs: List[str] = field(default_factory=list)       # metric ids or a table id
    options: dict = field(default_factory=dict)         # e.g. {'top': 20, 'stack_by': 'type'}
    title_key: str = ''


@dataclass
class ViewDef(_Base):
    id: str
    title_key: str
    panels: List[PanelDef] = field(default_factory=list)


@dataclass
class Entity(_Base):
    id: str
    label: str                              # no confidential data: hosts masked


@dataclass
class Query(_Base):
    metric_ids: List[str]
    start: float                            # epoch seconds (local time buckets, see periods.py)
    end: float
    resolution: str = 'auto'
    entity_ids: Optional[List[str]] = None


@dataclass
class Series(_Base):
    metric_id: str
    values: List[Optional[float]]           # one per bucket, None = no data
    entity_id: Optional[str] = None
    vmin: Optional[List[Optional[float]]] = None        # gauges
    vmax: Optional[List[Optional[float]]] = None


@dataclass
class SeriesSet(_Base):
    resolution: str
    buckets: List[float]                    # epoch seconds of bucket starts
    series: List[Series] = field(default_factory=list)
    coverage: Optional[List[float]] = None  # 0..1 per bucket (share of the bucket with data)
    source: str = ''


@dataclass
class Table(_Base):
    table_id: str
    rows: List[list] = field(default_factory=list)
    total: Optional[list] = None


@dataclass
class Kpi(_Base):
    id: str
    title_key: str
    value: Optional[float]
    unit: str = 'count'
    trend: List[Optional[float]] = field(default_factory=list)
    severity: str = 'ok'
    compare: Optional[float] = None         # value of the comparison period
    cli_label: str = ''
    public: bool = True


@dataclass
class Event(_Base):
    ts: float
    kind: str
    title_key: str
    args: dict = field(default_factory=dict)
    entity_id: Optional[str] = None
    severity: str = 'info'


@dataclass
class Condition(_Base):
    """ a state that holds until its cause is gone ('port 3 silent', 'open security notice'), unlike an Event
    (a moment). key unique within the provider; open = jump target in the owner's window, e.g.
    ('security', '<tab>', '<key>'); since = epoch s the state began (None: unknown) """
    key: str
    title_key: str
    args: dict = field(default_factory=dict)
    severity: str = 'warn'
    entity_id: Optional[str] = None
    since: Optional[float] = None
    open: Optional[list] = None


@dataclass
class Snapshot(_Base):
    """ State NOW (no history): kpis/tables for the dashboard, state for the provider's own
    status views (free keys, JSON-ready). """
    ts: float
    kpis: List[Kpi] = field(default_factory=list)
    tables: List[Table] = field(default_factory=list)
    state: dict = field(default_factory=dict)
