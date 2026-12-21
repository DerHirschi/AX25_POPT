"""
    PoPT - statistics: audit area "Events" (PRIO 71 A1, sketch berichte/SKIZZE_PRIO71_AUDIT.md).

    One time line of the events and warnings of all statistics providers (StatProvider.events()),
    with filters, events per hour by severity and a few tiles. Core module: no Tk, Python >= 3.8.

    collect() runs in the hub thread (StatisticsHub.cached('audit', ...)): it asks the providers and
    the security engine's cheap state() for the count of open security notices. Everything else here
    works on that result and is cheap enough for the Tk thread (no locks, no files).

    The area only shows and counts. Acknowledging notices and acting (unban, rules) stay in the
    Security Center (PRIO 72, DEV-Security): the area shows only the number of open notices.
"""
from datetime import datetime
from typing import Callable, Iterable, List, Optional

from core.statistics.periods import MAX_POINTS, bucket_of, bucket_starts
from core.statistics.types import Kpi, Series, SeriesSet

AUDIT_SEVERITIES = ('alarm', 'warn', 'info')      # stacking order of the chart, list filter
DEFAULT_SEVERITIES = ('alarm', 'warn')            # info is off until switched on
LIST_MAX = 2000                                   # list rows; more: hint "narrow the filter"
SECURITY_ID = 'security'                          # provider id of the security area (jump target)


def collect(hub, start: float, end: float, notice_counts: Optional[Callable[[], Optional[tuple]]] = None) -> dict:
    """ hub thread: {'events': [(provider id, Event)] oldest first, 'notices': (open, alarm) or None,
    'since': {provider id: first second with data} for providers with events whose data start after start} """
    events = list(hub.events(start, end) or [])
    since = {}
    for pid in areas(events):
        cov = hub.coverage(pid) if hasattr(hub, 'coverage') else {}
        first = min((v for v in (cov or {}).values() if v), default=None)
        if first is not None and first > start:
            since[pid] = first
    notices = None
    if notice_counts is not None:
        try:
            notices = notice_counts()
        except Exception:               # the security engine must never break the audit area
            notices = None
    return {'events': events, 'notices': notices, 'since': since}


def event_text(ev, tr: Callable[[str], str]) -> str:
    """ translated text of an event, its args filled in (a missing arg leaves the template) """
    text = tr(ev.title_key)
    try:
        return text.format(**(ev.args or {}))
    except (KeyError, IndexError, ValueError, AttributeError):
        return text


def severity(ev) -> str:
    """ 'ok' and unknown severities count as info """
    sev = getattr(ev, 'severity', 'info')
    return sev if sev in AUDIT_SEVERITIES else 'info'


def areas(events) -> List[str]:
    """ provider ids that have events, in first-seen order """
    out = []
    for pid, _ev in events or []:
        if pid not in out:
            out.append(pid)
    return out


def filter_events(events, severities: Iterable[str] = DEFAULT_SEVERITIES, area_ids=None, text: str = '',
                  tr: Callable[[str], str] = None, area_titles: dict = None) -> list:
    """ [(provider id, Event)] that pass the filters, newest first.
    area_ids None: all areas; text: case-insensitive part of the translated text, the entity or the
    area title. """
    sev = set(severities or ())
    wanted = None if area_ids is None else set(area_ids)
    needle = (text or '').strip().casefold()
    out = []
    for pid, ev in reversed(list(events or [])):
        if severity(ev) not in sev:
            continue
        if wanted is not None and pid not in wanted:
            continue
        if needle:
            hay = ' '.join((event_text(ev, tr) if tr else ev.title_key, str(ev.entity_id or ''),
                            str((area_titles or {}).get(pid, pid)))).casefold()
            if needle not in hay:
                continue
        out.append((pid, ev))
    return out


def resolution_for(start: float, end: float) -> str:
    """ hour buckets up to MAX_POINTS['hour'] (31 days), else days """
    return 'hour' if (end - start) / 3600 <= MAX_POINTS['hour'] else 'day'


def per_bucket(events, start: float, end: float, severities: Iterable[str] = AUDIT_SEVERITIES) -> SeriesSet:
    """ events per hour (day for long periods) and severity, one series per severity in
    AUDIT_SEVERITIES order (only the given ones) """
    res = resolution_for(start, end)
    buckets = bucket_starts(start, end, res)
    index = {b: i for i, b in enumerate(buckets)}
    shown = [s for s in AUDIT_SEVERITIES if s in set(severities or ())]
    counts = {s: [0.0] * len(buckets) for s in shown}
    for _pid, ev in events or []:
        sev = severity(ev)
        if sev not in counts or not start <= ev.ts < end:
            continue
        pos = index.get(bucket_of(datetime.fromtimestamp(ev.ts), res))
        if pos is not None:
            counts[sev][pos] += 1
    return SeriesSet(resolution=res, buckets=buckets, series=[Series(s, counts[s]) for s in shown],
                     source='audit')


def tiles(events, notices=None, area_ids=None) -> list:
    """ [(provider id, Kpi)]: alarms, warnings, links down (of the chosen areas, every severity),
    open security notices (when the engine answered) """
    wanted = None if area_ids is None else set(area_ids)
    chosen = [(pid, ev) for pid, ev in events or [] if wanted is None or pid in wanted]
    alarms = sum(1 for _p, ev in chosen if severity(ev) == 'alarm')
    warns = sum(1 for _p, ev in chosen if severity(ev) == 'warn')
    links_down = sum(1 for _p, ev in chosen if ev.kind == 'link_down')
    out = [('', Kpi('alarms', 'stat_k_audit_alarms', float(alarms), 'count',
                    severity='alarm' if alarms else 'ok', cli_label='Alarms', public=False)),
           ('', Kpi('warnings', 'stat_k_audit_warnings', float(warns), 'count',
                    severity='warn' if warns else 'ok', cli_label='Warnings', public=False)),
           ('', Kpi('links_down', 'stat_k_audit_links_down', float(links_down), 'count',
                    severity='warn' if links_down else 'ok', cli_label='Links down', public=False))]
    if notices:
        open_n, alarm_n = (list(notices) + [0, 0])[:2]
        out.append((SECURITY_ID, Kpi('notices_open', 'stat_k_audit_notices', float(open_n or 0), 'count',
                                     severity='alarm' if alarm_n else ('warn' if open_n else 'ok'),
                                     cli_label='Notices', public=False)))
    return out
