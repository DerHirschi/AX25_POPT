"""
    PoPT - statistics provider 'sched': runs of the planner (PRIO 69) that failed or were refused, as events of the
    audit window (gap audit B28 A4, KOORDINATION>CORE-437).

    No ring of its own: reads Planner.history() (schedule/planner.py, memory, history_max records) - only what the
    planner still holds. Events only (like 'database'), no series:
      sched_error     a run raised or its action answered ERROR (warn)
      sched_refused   a run SKIPPED for a reason that is not routine: the gate, the send brake, remote forbidden,
                      a command switched off ... (info); routine skips (schedule, window, paused, suspended,
                      disabled, observe only, queued) are no event
    The title and the reason are the sysop's (also set from the remote GUI): printable characters only, fixed
    length (TITLE_MAX, REASON_MAX). Sysop area (public = False). Core module: no Tk, Python >= 3.8.
"""
from core.statistics.provider import StatProvider, log_source_error
from core.statistics.types import Event

EVENT_KINDS = ('sched_error', 'sched_refused')
SEVERITY = {'sched_error': 'warn', 'sched_refused': 'info'}
TITLE_MAX = 40
REASON_MAX = 80
HISTORY_READ_MAX = 5000         # = the planner's history_max upper limit


def _printable(text, limit: int) -> str:
    return ''.join(ch for ch in str(text or '') if ch.isprintable())[:limit]


def _routine() -> frozenset:
    from schedule import planner as pl      # lazy: the statistics hub loads without the planner
    return frozenset((pl.REASON_SCHEDULE, pl.REASON_WINDOW, pl.REASON_SUSPENDED, pl.REASON_PAUSED,
                      pl.REASON_DISABLED, pl.REASON_OBSERVE, pl.REASON_QUEUED))


def kind_of(rec, routine) -> str:
    """ 'sched_error' / 'sched_refused' / '' (no event) of one history record """
    result = rec.get('result')
    if result == 'error':
        return 'sched_error'
    if result != 'skipped':
        return ''
    reason = str(rec.get('reason') or '')
    head = reason.split(':', 1)[0].strip()
    return '' if not reason or head in routine else 'sched_refused'


class SchedStatProvider(StatProvider):
    id = 'sched'
    title_key = 'stat_area_sched'
    order = 85
    public = False

    def __init__(self, get_planner):
        self._get_planner = get_planner

    def _planner(self):
        try:
            return self._get_planner()
        except Exception:   # noqa: BLE001  no planner: no events
            log_source_error('sched', 'planner')
            return None

    def available(self):
        return (True, '') if self._planner() is not None else (False, 'stat_sched_none')

    def events(self, start, end, kinds=None):
        planner = self._planner()
        if planner is None:
            return []
        wanted = set(kinds or EVENT_KINDS)
        try:
            recs = planner.history(limit=HISTORY_READ_MAX, results=('error', 'skipped'), since=start)
            routine = _routine()
        except Exception:   # noqa: BLE001  a broken history: no events, logged once per source
            log_source_error('sched', 'history')
            return []
        out = []
        for rec in recs:
            ts = rec.get('ts')
            if not isinstance(ts, (int, float)) or ts < start or (end and ts > end):
                continue
            kind = kind_of(rec, routine)
            if not kind or kind not in wanted:
                continue
            title = _printable(rec.get('title') or rec.get('eid'), TITLE_MAX) or '–'
            args = {'entity': title, 'text': _printable(rec.get('reason'), REASON_MAX) or '–'}
            out.append(Event(float(ts), kind, 'stat_e_' + kind, args, entity_id=_printable(rec.get('eid'), 40),
                             severity=SEVERITY[kind]))
        out.sort(key=lambda ev: ev.ts)
        return out


def make(popt_core):
    if popt_core is None or not callable(getattr(popt_core, 'get_scheduled_tasker', None)):
        return None

    def get_planner():
        tasker = popt_core.get_scheduled_tasker()
        get = getattr(tasker, 'get_planner', None)
        return get() if callable(get) else None
    return SchedStatProvider(get_planner)
