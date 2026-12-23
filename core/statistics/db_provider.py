"""
    PoPT - statistics provider 'database': is the database there, and what does PoPT lose without it (L18, gap
    audit R42 T2).

    Without a database the connection history falls back to memory and popt_cfg.popt and drops its oldest
    entries above CONN_HIST_NODB_MAX; BBS mails, APRS data and statistics are not stored. Before this was only a
    log line. Sources (no DB access, any thread):
      * db.db_state() (DEV-DB, sql_db/db_base.py): ok, backend, lost_since, reason, dropped, fallback
      * MH.conn_hist_store_state() (ax25Statistics): history in the database or not, entries dropped by the cap
    Shown as KPIs and events in the overview of the statistics window, as conditions for CLI/remote, and once per
    cause to Notify (category 'database', key = cause; the loss itself is DEV-Core's message, L2).
    Memory only, since the start of PoPT. Core module: no Tk, Python >= 3.8.
"""
import threading
import time

from core.statistics.provider import StatProvider, log_source_error
from core.statistics.types import Condition, Event, Kpi, MetricDef

EVENT_KINDS = ('db_none', 'db_lost', 'db_fallback', 'conn_hist_cut')
NOTIFY_CATEGORY = 'database'     # shared with DEV-Core L2 (key 'db_lost'); ours: key = the cause
# cause -> (string key, severity); texts with named fields (DEV-DB's db_lost_msg has a positional one)
CAUSES = {
    'db_none': ('stat_db_none', 'alarm'),
    'db_lost': ('stat_db_lost', 'alarm'),
    'db_fallback': ('db_fallback_msg', 'warn'),
    'conn_hist_cut': ('stat_db_conn_hist_cut', 'warn'),
}


class DbStateProvider(StatProvider):
    id = 'database'
    title_key = 'stat_area_db'
    order = 96
    public = False
    area = 'system'         # no own tab: KPIs and events in the overview (and audit), conditions for CLI/remote

    def __init__(self, get_db, get_mh, clock=time.time, notify=None):
        self._get_db = get_db
        self._get_mh = get_mh
        self._clock = clock
        self._notify = notify                   # callable(key, on, text_key, args) or None
        self._lock = threading.Lock()
        self._since = {}                        # cause -> (ts it began, args)
        self._events = []                       # [Event] of this run (few: one per cause)
        self._started = clock()

    # ---------------------------------------------------------------- sources
    def _db_state(self):
        db = self._source(self._get_db, 'database')
        fnc = getattr(db, 'db_state', None)
        if not callable(fnc):
            return None
        try:
            state = fnc()
        except Exception:
            log_source_error(self.id, 'db_state')
            return None
        return state if isinstance(state, dict) else None

    def _hist_state(self):
        mh = self._source(self._get_mh, 'MH')
        fnc = getattr(mh, 'conn_hist_store_state', None)
        if not callable(fnc):
            return None
        try:
            state = fnc()
        except Exception:
            log_source_error(self.id, 'conn_hist_store_state')
            return None
        return state if isinstance(state, dict) else None

    def _source(self, getter, name):
        try:
            return getter()
        except Exception:
            log_source_error(self.id, name)
            return None

    def available(self):
        return (True, '') if self._db_state() is not None else (False, 'stat_db_no_state')

    # ---------------------------------------------------------------- state -> causes
    def _causes(self) -> dict:
        """ {cause: (since, args)} that hold now; records a new one as event (and Notify) once """
        db = self._db_state() or {}
        hist = self._hist_state() or {}
        now = self._clock()
        found = {}
        if db and not db.get('ok', True):
            if db.get('lost_since'):
                reason = str(db.get('reason') or '–')
                found['db_lost'] = (float(db['lost_since']), {'reason': reason})
            else:
                found['db_none'] = (self._started, {'limit': hist.get('limit') or 0})
        if db.get('fallback'):
            found['db_fallback'] = (self._started, {})
        if hist.get('dropped'):
            found['conn_hist_cut'] = (float(hist.get('first_drop') or now),
                                      {'n': int(hist['dropped']), 'limit': int(hist.get('limit') or 0)})
        new = []
        with self._lock:
            for cause, (since, args) in found.items():
                old = self._since.get(cause)
                if old is None:
                    new.append(cause)
                    key, sev = CAUSES[cause]
                    self._events.append(Event(since, cause, key, dict(args), severity=sev))
                    self._since[cause] = (since, args)
                else:
                    self._since[cause] = (old[0], args)     # keep the start, update the numbers
            for cause in [c for c in self._since if c not in found]:
                del self._since[cause]
            current = dict(self._since)
        for cause in new:
            self._tell(cause, True, current[cause][1])
        return current

    def _tell(self, cause, on, args):
        if self._notify is None or cause == 'db_lost':     # the loss in operation: DEV-Core (L2)
            return
        try:
            self._notify(cause, on, CAUSES[cause][0], args)
        except Exception:
            log_source_error(self.id, 'notify')

    def poll(self):
        """ called by the hub thread every POLL_S (hub.py): notices a cause also while nobody looks """
        self._causes()

    # ---------------------------------------------------------------- description
    def metrics(self):
        return [MetricDef('db_ok', 'stat_m_db_state', 'ok', 'gauge', cli_label='DB', public=False),
                MetricDef('conn_hist_cut', 'stat_m_db_conn_hist_cut', 'count', 'counter',
                          cli_label='Conn-History dropped', public=False)]

    def coverage(self):
        return {'minute': self._started}

    # ---------------------------------------------------------------- data
    def kpis(self, start, end):
        db = self._db_state()
        if db is None:
            return []
        causes = self._causes()
        hist = self._hist_state() or {}
        sev = 'alarm' if ('db_lost' in causes or 'db_none' in causes) else ('warn' if causes else 'ok')
        cut = int(hist.get('dropped') or 0)
        return [Kpi('db_ok', 'stat_m_db_state', 1.0 if db.get('ok') else 0.0, 'ok', severity=sev, cli_label='DB',
                    public=False),
                Kpi('conn_hist_cut', 'stat_m_db_conn_hist_cut', float(cut), 'count',
                    severity='warn' if cut else 'ok', cli_label='Conn-History dropped', public=False)]

    def events(self, start, end, kinds=None):
        self._causes()
        wanted = set(kinds or EVENT_KINDS)
        with self._lock:
            return [ev for ev in self._events if ev.kind in wanted and start <= ev.ts <= end]

    def conditions(self):
        return [Condition(cause, CAUSES[cause][0], dict(args), severity=CAUSES[cause][1], since=since)
                for cause, (since, args) in sorted(self._causes().items())]


def _notify(cause, on, text_key, args):
    from core import notify
    from fnc.str_fnc import get_strTab
    from cfg.popt_config import POPT_CFG
    text = get_strTab(text_key, POPT_CFG.get_guiCFG_language())
    try:
        text = text.format(**args)
    except (KeyError, IndexError, ValueError):
        pass        # a translation with other fields: the plain text
    notify.alarm(NOTIFY_CATEGORY, on, text, key=cause)


def make(popt_core):
    if popt_core is None:
        return None
    return DbStateProvider(get_db=popt_core.get_database, get_mh=lambda: popt_core.get_MH, notify=_notify)
