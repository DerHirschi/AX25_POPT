"""
Observe providers of the planner (PRIO 69, step S3, sketch §2 point 5 and §10.3). Tk-free, Python 3.8.

Jobs with their own time logic (DB night job, autosave, APRS retention, MAIL beacon of the BBS) keep it;
the planner only shows their next date and their results ('observe', no buttons). Each source offers
one cheap call that never blocks (it runs in the core thread):

    plan_status() -> [dict(eid,                 'job:<name>' or 'mailbeacon:<port>'
                           title,               text for the list
                           kind='JOB',          'JOB' | 'MAIL-BEACON'
                           next_due=None,       epoch of the next run; None = none (note says why)
                           note='',             e.g. 'off', 'MySQL'
                           rule_text='',        e.g. 'daily 03:30', 'every 60 min'
                           enabled=True,
                           port_ids=(),
                           last=[dict(ts, result, reason)])]     results so far, result ok|skipped|error

A result is reported once (newest ts per eid). The DB night job of DEV-Core has no plan_status: its
public get_status() and db_maint_cfg are read here (nightjob_status).
Automation rules have their own provider (DEV-Plan-Automation).
"""
import logging
from datetime import datetime
from typing import Callable, List, Optional

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from schedule.plan_rules import KIND_DUE, KIND_IMPOSSIBLE, DailyRule
from schedule.planner import ERROR, KIND_JOB, KIND_MAILBEACON, MODE_OBSERVE, OK, SKIPPED

ALLOWED_PREFIXES = {'job:': KIND_JOB, 'mailbeacon:': KIND_MAILBEACON}
POLL_S = 5.0                        # read the sources every 5 s (the list shows minutes)
_RESULTS = (OK, SKIPPED, ERROR)


class StatusRule:
    """ rule of an observe entry whose source knows its next date itself; the object stays the same
    for an eid, so the planner keeps it over a refresh """

    def __init__(self, eid: str):
        self.conf = eid
        self._item = {}

    def update(self, item: dict):
        self._item = item

    def next_due(self) -> Optional[float]:
        nxt = self._item.get('next_due')
        if isinstance(nxt, bool) or not isinstance(nxt, (int, float)) or nxt <= 0 or nxt != nxt:
            return None
        return float(nxt)

    def next_kind(self) -> str:
        return KIND_DUE if self.next_due() is not None else KIND_IMPOSSIBLE

    def poll(self, now=None):
        return None

    def restart(self, now=None):
        pass

    def describe(self, lang='de') -> str:
        text, note = str(self._item.get('rule_text') or ''), str(self._item.get('note') or '')
        return f'{text} ({note})' if text and note else (text or note)


def clean_items(raw, source: str) -> List[dict]:
    """ items of a source, checked: unknown prefixes, missing eids and duplicates are dropped """
    out, seen = [], set()
    if not isinstance(raw, (list, tuple)):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        eid = str(item.get('eid') or '')
        kind = next((k for p, k in ALLOWED_PREFIXES.items() if eid.startswith(p) and len(eid) > len(p)), None)
        if kind is None or eid in seen:
            log_throttled(logger, logging.WARNING, ('plan_observe', source, eid),
                          f"Planner: observe source {source}: entry {eid!r} ignored")
            continue
        seen.add(eid)
        item = dict(item)
        item['eid'], item['kind'] = eid, kind
        out.append(item)
    return out


class ObserveProvider:
    """ one source (getter -> plan_status list); poll() in the scheduler round refreshes its entries
    when they change and reports new results """

    def __init__(self, source: str, getter: Callable[[], list], poll_s: float = POLL_S):
        self.source = source
        self._getter = getter
        self._poll_s = poll_s
        self._items = []
        self._rules = {}
        self._sig = None
        self._seen = {}             # eid -> ts of the newest result reported
        self._next_poll = None

    def entries(self) -> List[dict]:
        out = []
        for item in self._items:
            eid = item['eid']
            rule = self._rules.get(eid)
            if rule is None:
                rule = self._rules[eid] = StatusRule(eid)
            rule.update(item)
            out.append(dict(eid=eid, kind=item['kind'], title=str(item.get('title') or eid),
                            target='', port_ids=tuple(item.get('port_ids') or ()), rule=rule,
                            mode=MODE_OBSERVE, enabled=bool(item.get('enabled', True))))
        return out

    def poll(self, planner, now: float):
        if self._next_poll is not None and now < self._next_poll:
            return
        self._next_poll = now + self._poll_s
        try:
            items = clean_items(self._getter(), self.source)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('plan_observe', self.source),
                          f"Planner: observe source {self.source}: {ex!r}")
            return
        self._items = items
        sig = tuple((i['eid'], str(i.get('title') or ''), bool(i.get('enabled', True)),
                     tuple(i.get('port_ids') or ())) for i in items)
        if sig != self._sig:
            self._sig = sig
            planner.refresh(self.source)
        else:
            for item in items:
                rule = self._rules.get(item['eid'])
                if rule is not None:
                    rule.update(item)
        for item in items:
            self._report_new(planner, item)

    def _report_new(self, planner, item: dict):
        eid = item['eid']
        last = item.get('last') or ()
        news = []
        for res in last if isinstance(last, (list, tuple)) else ():
            ts = res.get('ts') if isinstance(res, dict) else None
            if isinstance(ts, bool) or not isinstance(ts, (int, float)):
                continue
            if ts > self._seen.get(eid, float('-inf')):
                news.append(res)
        for res in sorted(news, key=lambda r: r['ts']):
            result = res.get('result') if res.get('result') in _RESULTS else ERROR
            planner.report(eid, result, str(res.get('reason') or ''), ts=float(res['ts']))
            self._seen[eid] = res['ts']


# ---------------------------------------------------------------- DB night job (DEV-Core, read only)
def _nightjob_result(ev: dict) -> str:
    if ev.get('ok'):
        return OK
    return SKIPPED if ev.get('level') == 'warn' else ERROR


def nightjob_status(job, get_cfg: Callable[[], dict], clock: Callable[[], float]) -> list:
    """ core/db_nightjob.DbNightJob through get_status() and db_maint_cfg: starts daily at cfg time
    (within 4 h; not in the first 10 min after start) """
    status = job.get_status() if job is not None and hasattr(job, 'get_status') else None
    if not isinstance(status, dict):
        return []
    cfg = get_cfg() or {}
    at = str(cfg.get('time', '03:30') if isinstance(cfg, dict) else '03:30')
    rule = DailyRule(at, clock=clock)
    last = []
    events = status.get('last')
    for action, ev in (events.items() if isinstance(events, dict) else ()):
        if not isinstance(ev, dict):
            continue
        when = ev.get('time')
        ts = when.timestamp() if isinstance(when, datetime) else when
        reason = str(ev.get('reason') or '') or ('' if ev.get('ok') else str(ev.get('line') or ''))
        last.append(dict(ts=ts, result=_nightjob_result(ev), reason=f'{action}: {reason}' if reason else action))
    return [dict(eid='job:db_nightjob', title='DB-Nachtjob', kind=KIND_JOB, next_due=rule.next_due(),
                 rule_text=rule.describe(), note=str(status.get('disabled') or ''),
                 enabled=True, last=last)]


def source_status(obj) -> list:
    """ plan_status() of a source object if it has one (DEV-Core autosave, DEV-APRS retention,
    DEV-BBS MAIL beacon); else nothing """
    fnc = getattr(obj, 'plan_status', None) if obj is not None else None
    if not callable(fnc):
        return []
    res = fnc()
    return list(res) if isinstance(res, (list, tuple)) else []
