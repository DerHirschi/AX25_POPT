"""
    PoPT - statistics provider 'security': events, bans and alerts of the IP security system in the central
    statistics window (DEV-Statistik hub, spec doc/specs/statistics_provider.txt).

    Read only. Sources: the published snapshot of the security worker (memory: hours since start, active
    bans, traffic) and the archive (core/security/store.py: hours, actions, events - blocking file reads,
    so only in the hub thread, never in the Tk thread). Sysop area (public = False). KOORDINATION R83 point 6:
    hosts plain like the Security Center (the local window); masked for a remote client without standing
    (core/statistics/stats_ui_port, the 'host' columns; the answer's redaction, the 'host' argument of an event)
    and in every export (core/statistics/audit.export_event: the CSV, the audit file, the CLI lines).
    Agreed with DEV-Statistik: DEV-Statistik/berichte/ABSTIMMUNG_SECURITY_ANBIETER.md
"""
import logging
import time
from datetime import datetime

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.security.stats import GROUP_IDS, NOT_COUNTED, group_of
from core.security.traffic import split_key
from core.statistics.periods import bucket_of, bucket_seconds, bucket_starts
from core.statistics.provider import StatProvider
from core.statistics.types import (ROW_MANUAL, ROW_NO_SERVICE, TOTAL_KEY_SEP, ColumnDef, Entity, Event, Kpi, MetricDef,
                                   PanelDef, Series, SeriesSet, Snapshot, Table, TableDef, ViewDef)
try:
    from core.statistics.types import Condition     # hub contract C6 (feature/statistik 20d76c23)
except ImportError:                                 # older hub: no states NOW
    Condition = None

NOTICE_SEVERITIES = ('info', 'warn', 'alarm')
NOW_MAX_AGE = 120.0         # s: state 'now' (active bans, traffic) only for periods ending about now
COVERAGE_TTL = 3600.0       # s: oldest archive hour is looked up once an hour
TOP_EVENTS_LIMIT = 50000    # archive event records read at most for the host table (newest first)
TOP_EVENTS_SECONDS = 0.15   # s: and at most this long, the hub thread must not stall
RES = ['hour', 'day']
GROUP_METRICS = tuple(f'ev_{g}' for g in GROUP_IDS + ('other',))
HOUR_COUNTERS = ('bans', 'unbans', 'alerts', 'banned_hits', 'tx_blocked')
AUDIT_LIMIT = 20000         # audit records read at most per query (the archive keeps 20000 a day at most)
SERVICE_LABEL = {'axip': 'AXIP', 'mcast': 'MCast', 'telnet': 'Telnet', 'tnc_emu': 'TNC-EMU', 'pipe': 'Pipe',
                 'sys_login': 'SYS login', 'prp': 'PRP', 'cli': 'CLI', 'ax25': 'AX.25', 'web_bbs': 'BBS web',
                 'web_sys': 'System web', 'bbs_login': 'BBS login', 'meshtastic': 'Meshtastic',
                 'converse_tcp': 'Converse TCP', 'aprs_srv': 'APRS server', 'gui': 'Remote GUI'}


def _label(service: str) -> str:
    return SERVICE_LABEL.get(service, service)


class SecurityStatProvider(StatProvider):
    id = 'security'
    title_key = 'stat_area_security'
    order = 70
    public = False

    def __init__(self, get_sec, clock=time.time):
        """ get_sec() -> the running security API (core.security.get_security) """
        self._get_sec = get_sec
        self._clock = clock
        self._coverage = (0.0, {})          # (looked up at, result)

    # ---------------------------------------------------------------- sources
    def _sec(self):
        sec = self._get_sec()
        return sec if getattr(sec, 'active', False) else None

    def _snap(self) -> dict:
        sec = self._sec()
        return (sec.snapshot() or {}) if sec is not None else {}

    def _is_now(self, end: float) -> bool:
        return end >= self._clock() - NOW_MAX_AGE

    def _hours(self, start: float, end: float) -> list:
        """ Hour records overlapping [start, end): archive for hours before the memory, memory after.
            A partial hour of an earlier run (written at shutdown) is kept next to the new run's hour. """
        mem = [h for h in self._snap().get('hours', []) if h.get('events') or any(h.get(k) for k in HOUR_COUNTERS)]
        mem_start = min((h['t'] for h in mem), default=None)
        out = [h for h in mem if start - 3600 < h['t'] < end]
        if mem_start is None or start - 3600 < mem_start:
            sec = self._sec()
            if sec is not None:
                for rec in sec.load_archive('hours', start - 3600, end):
                    if mem_start is None or rec['t'] < mem_start or (rec['t'] == mem_start and rec.get('partial')):
                        out.append(rec)
        return [h for h in out if h['t'] + 3600 > start]

    def _actions(self, start: float, end: float, kinds=('ban', 'alert')) -> list:
        sec = self._sec()
        if sec is None:
            return []
        return sec.load_archive('actions', start, end, lambda r: r.get('action') in kinds)

    # ---------------------------------------------------------------- description
    def available(self):
        if self._sec() is None:
            return False, 'stat_sec_down'
        return True, ''

    def metrics(self):
        mets = [MetricDef('events', 'stat_m_sec_events', 'count', 'counter', 'service', list(RES), cli_label='Events',
                          public=False),
                MetricDef('connects', 'stat_m_sec_connects', 'count', 'counter', 'service', list(RES),
                          cli_label='Connects', public=False)]
        mets += [MetricDef(m, f'stat_m_sec_{m}', 'count', 'counter', None, list(RES), cli_label=m[3:13], public=False)
                 for m in GROUP_METRICS]
        labels = {'bans': 'Bans', 'unbans': 'Unbans', 'alerts': 'Alerts', 'banned_hits': 'Ban hits',
                  'tx_blocked': 'TX blocked'}
        mets += [MetricDef(m, f'stat_m_sec_{m}', 'count', 'counter', None, list(RES), cli_label=labels[m],
                           public=False) for m in HOUR_COUNTERS]
        mets.append(MetricDef('audit', 'stat_m_sec_audit', 'count', 'counter', 'service', list(RES), cli_label='Audit',
                              public=False))
        return mets

    def tables(self):
        return [
            TableDef('kinds', 'stat_t_sec_kinds', [
                ColumnDef('kind', 'stat_c_sec_kind', 'text', cli_label='Kind'),
                ColumnDef('group', 'stat_c_sec_group', 'text', cli_label='Group'),
                ColumnDef('n', 'stat_c_sec_n', 'count', cli_label='Count'),
                ColumnDef('share', 'stat_c_sec_share', 'percent', cli_label='Share'),
            ], default_sort='n', public=False),
            TableDef('services', 'stat_t_sec_services', [
                ColumnDef('service', 'stat_c_sec_service', 'text', cli_label='Service'),
                ColumnDef('events', 'stat_c_sec_events', 'count', cli_label='Events'),
                ColumnDef('connects', 'stat_c_sec_connects', 'count', cli_label='Connects'),
                ColumnDef('alerts', 'stat_c_sec_alerts', 'count', cli_label='Alerts'),
                ColumnDef('bans', 'stat_c_sec_bans', 'count', cli_label='Bans'),
            ], default_sort='events', entity_type='service', public=False),
            TableDef('top_hosts', 'stat_t_sec_top_hosts', [
                ColumnDef('host', 'stat_c_sec_host', 'text', cli_label='Host'),
                ColumnDef('n', 'stat_c_sec_events', 'count', cli_label='Events'),
                ColumnDef('services', 'stat_c_sec_service', 'text', cli_label='Services'),
                ColumnDef('banned', 'stat_c_sec_banned', 'text', cli_label='Banned'),
            ], default_sort='n', public=False),
            TableDef('ban_rules', 'stat_t_sec_ban_rules', [
                ColumnDef('rule', 'stat_c_sec_rule', 'text', cli_label='Rule'),
                ColumnDef('bans', 'stat_c_sec_bans', 'count', cli_label='Bans'),
                ColumnDef('permanent', 'stat_c_sec_permanent', 'count', cli_label='Permanent'),
            ], default_sort='bans', public=False),
            TableDef('traffic', 'stat_t_sec_traffic', [
                ColumnDef('service', 'stat_c_sec_service', 'text', cli_label='Service'),
                ColumnDef('port', 'stat_c_sec_port', 'text', cli_label='Port'),
                ColumnDef('proto', 'stat_c_sec_proto', 'text', cli_label='Proto'),
                ColumnDef('rx', 'stat_c_sec_rx', 'bytes', cli_label='RX'),
                ColumnDef('tx', 'stat_c_sec_tx', 'bytes', cli_label='TX'),
                ColumnDef('packets', 'stat_c_sec_packets', 'count', cli_label='Packets'),
            ], default_sort='rx', public=False),
            # audit channel (A5): what users did in the admin parts (web admin, PRP, CLI sysop). Calls are
            # shown - it is the sysop's own record; hosts only masked, details never (no secrets in them anyway)
            TableDef('audit', 'stat_t_sec_audit', [
                ColumnDef('time', 'stat_c_sec_time', 'text', cli_label='Time'),
                ColumnDef('service', 'stat_c_sec_service', 'text', cli_label='Service'),
                ColumnDef('action', 'stat_c_sec_action', 'text', cli_label='Action'),
                ColumnDef('call', 'stat_c_sec_call', 'text', cli_label='Call'),
                ColumnDef('host', 'stat_c_sec_host', 'text', cli_label='Host'),
            ], default_sort='time', entity_type='service', public=False),
            # calls that wait after failed logins (login_guard, L25) - state now
            TableDef('login_waits', 'stat_t_sec_login_waits', [
                ColumnDef('call', 'stat_c_sec_call', 'text', cli_label='Call'),
                ColumnDef('service', 'stat_c_sec_service', 'text', cli_label='Service'),
                ColumnDef('fails', 'stat_c_sec_fails', 'count', cli_label='Fails'),
                ColumnDef('left', 'stat_c_sec_left', 's', cli_label='Left'),
            ], default_sort='left', public=False),
        ]

    def views(self):
        return [
            ViewDef('overview', 'stat_v_sec_overview', [
                PanelDef('kpi', ['bans_active', 'events', 'alerts']),
                PanelDef('stacked', list(GROUP_METRICS), {'events': ['ban', 'alert']}),
                PanelDef('table', ['kinds']),
            ]),
            ViewDef('services', 'stat_v_sec_services', [
                PanelDef('timeseries', ['events'], {'by_entity': True}),
                PanelDef('timeseries', ['connects'], {'by_entity': True}),
                PanelDef('table', ['services']),
                PanelDef('table', ['traffic']),
            ]),
            ViewDef('bans', 'stat_v_sec_bans', [
                # rare counters: bars per bucket (bans, with marks) and the period totals, not 0-1-0 lines
                PanelDef('bar', ['bans'], {'events': ['ban', 'alert']}),
                PanelDef('bar', ['bans', 'unbans', 'alerts']),
                PanelDef('timeseries', ['banned_hits', 'tx_blocked']),
                PanelDef('table', ['ban_rules']),
                PanelDef('table', ['top_hosts']),
            ]),
            ViewDef('profile', 'stat_v_sec_profile', [
                PanelDef('heatmap', ['events'], {'x': 'hour', 'y': 'weekday'}),
            ]),
            ViewDef('audit', 'stat_v_sec_audit', [
                PanelDef('bar', ['audit'], {'by_entity': True}),
                PanelDef('table', ['audit']),
                PanelDef('table', ['login_waits']),
            ]),
        ]

    # ---------------------------------------------------------------- data
    @staticmethod
    def _split(key: str):
        service, _, kind = str(key).rpartition(':')
        return service, kind

    def _service_counts(self, hours: list) -> dict:
        """ {service: [events, connects]} """
        out = {}
        for hour in hours:
            for key, num in (hour.get('events') or {}).items():
                service, kind = self._split(key)
                ent = out.setdefault(service, [0, 0])
                if kind == 'tcp_connect':
                    ent[1] += num
                elif kind not in NOT_COUNTED:
                    ent[0] += num
        return out

    def _audit(self, start: float, end: float) -> list:
        """ Audit records in [start, end), oldest first (file read: hub thread only). """
        sec = self._sec()
        if sec is None:
            return []
        return sec.load_archive('audit', start, end, None, AUDIT_LIMIT)

    def entities(self, entity_type='service', start=0.0, end=0.0):
        if entity_type != 'service':
            return []
        counts = self._service_counts(self._hours(start, end or self._clock()))
        for rec in self._audit(start, end or self._clock()):            # services known only from the audit
            counts.setdefault(rec.get('service') or '', [0, 0])
        counts.pop('', None)
        order = sorted(counts.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))
        return [Entity(service, _label(service)) for service, _n in order]

    def series(self, query):
        res = 'day' if query.resolution == 'day' else 'hour'          # no minute data: minute -> hour
        buckets = bucket_starts(query.start, query.end, res)
        result = SeriesSet(resolution=res, buckets=buckets, source='security')
        index = {b: i for i, b in enumerate(buckets)}
        hours = self._hours(query.start, query.end)
        wanted = set(query.entity_ids or [])
        sums = {}                       # (metric, entity) -> [value per bucket]

        def add(metric, entity, idx, num):
            vals = sums.get((metric, entity))
            if vals is None:
                vals = sums[(metric, entity)] = [0.0] * len(buckets)
            vals[idx] += num

        for hour in hours:
            idx = index.get(bucket_of(datetime.fromtimestamp(hour['t']), res))
            if idx is None:
                continue
            for key, num in (hour.get('events') or {}).items():
                service, kind = self._split(key)
                if kind == 'tcp_connect':
                    if not wanted or service in wanted:
                        add('connects', service, idx, num)
                    continue
                if kind in NOT_COUNTED:
                    continue
                add(f'ev_{group_of(kind)}', None, idx, num)
                if not wanted or service in wanted:
                    add('events', service, idx, num)
            for metric in HOUR_COUNTERS:
                add(metric, None, idx, hour.get(metric, 0) or 0)
        if 'audit' in query.metric_ids:
            for rec in self._audit(query.start, query.end):
                idx = index.get(bucket_of(datetime.fromtimestamp(rec.get('t', 0)), res))
                service = rec.get('service') or ''
                if idx is not None and (not wanted or service in wanted):
                    add('audit', service, idx, 1)
        # quiet hours are not archived (0); before the oldest archived hour there is no data (None)
        oldest = self.coverage().get('hour')
        known = [oldest is not None and b + bucket_seconds(b, res) > oldest for b in buckets]
        for metric in query.metric_ids:
            if metric in ('events', 'connects', 'audit'):
                entities = sorted(wanted) if wanted else sorted({e for m, e in sums if m == metric})
                for entity in entities:
                    vals = sums.get((metric, entity), [0.0] * len(buckets))
                    result.series.append(Series(metric, self._gaps(vals, known), entity_id=entity))
            elif metric in GROUP_METRICS or metric in HOUR_COUNTERS:
                vals = sums.get((metric, None), [0.0] * len(buckets))
                result.series.append(Series(metric, self._gaps(vals, known)))
        result.coverage = [1.0 if k else 0.0 for k in known]
        return result

    @staticmethod
    def _gaps(vals, known):
        return [v if k else None for v, k in zip(vals, known)]

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id == 'kinds':
            counts = {}
            for hour in self._hours(start, end):
                for key, num in (hour.get('events') or {}).items():
                    kind = self._split(key)[1]
                    if kind not in NOT_COUNTED:
                        counts[kind] = counts.get(kind, 0) + num
            total = sum(counts.values())
            rows = [[kind, group_of(kind), n, round(n / total * 100.0, 2) if total else 0.0]
                    for kind, n in sorted(counts.items(), key=lambda kv: -kv[1])]
            # WEB-76 (user): no total row - the KPI events of the overview shows the same sum (same filter)
            return Table('kinds', rows[:limit])
        if table_id == 'services':
            counts = self._service_counts(self._hours(start, end))
            acts = {}
            for rec in self._actions(start, end):
                ent = acts.setdefault(rec.get('service') or '', [0, 0])
                ent[0 if rec.get('action') == 'alert' else 1] += 1
            rows = []
            for service in sorted(set(counts) | set(acts)):
                if entity_ids and service not in entity_ids:
                    continue
                ev, con = counts.get(service, (0, 0))
                al, bn = acts.get(service, (0, 0))
                rows.append([_label(service) if service else ROW_NO_SERVICE, ev, con, al, bn])     # WEB-76
            rows.sort(key=lambda r: (-r[1], r[0]))
            total = ['Total'] + [sum(r[i] for r in rows) for i in range(1, 5)]
            return Table('services', rows[:limit], total=total)
        if table_id == 'top_hosts':
            return self._top_hosts(start, end, limit)
        if table_id == 'audit':
            rows = []
            for rec in reversed(self._audit(start, end)):                       # newest first
                service = rec.get('service') or ''
                if entity_ids and service not in entity_ids:
                    continue
                rows.append([datetime.fromtimestamp(rec.get('t', 0)).strftime('%Y-%m-%d %H:%M:%S'), _label(service),
                             rec.get('action') or '', rec.get('call') or '',
                             str(rec.get('ip') or '')])
            return Table('audit', rows[:limit], total=[f'Total {len(rows)}', '', '', '', ''])
        if table_id == 'login_waits':
            if not self._is_now(end):
                return None
            rows = [[w.get('call', ''), _label(w.get('service', '')), int(w.get('fails', 0)),
                     float(w.get('left', 0.0))] for w in self._snap().get('login_waits') or []]
            rows.sort(key=lambda r: -r[3])
            return Table('login_waits', rows[:limit], total=[f'Total {len(rows)}', '', sum(r[2] for r in rows), None])
        if table_id == 'ban_rules':
            counts = {}
            for rec in self._actions(start, end, ('ban',)):
                # WEB-76: a ban without rule - by hand (source 'manual', the default of admin / CLI) or of no
                # source - is the labelled row ROW_MANUAL, not the raw 'manual'
                source = rec.get('source') or ''
                key = rec.get('rule') or (source if source not in ('', 'manual') else ROW_MANUAL)
                ent = counts.setdefault(key, [0, 0])
                ent[0] += 1
                ent[1] += 1 if not rec.get('until') else 0
            rows = [[rule, n, perm] for rule, (n, perm) in sorted(counts.items(), key=lambda kv: -kv[1][0])]
            return Table('ban_rules', rows[:limit], total=['Total', sum(r[1] for r in rows), sum(r[2] for r in rows)])
        if table_id == 'traffic':
            if not self._is_now(end):
                return None
            snap = self._snap()
            protos = {(s.get('service'), s.get('port_id')): s.get('proto', '') for s in snap.get('services', [])}
            rows = []
            for key, val in ((snap.get('traffic') or {}).get('services') or {}).items():
                service, port_id = split_key(key)                  # 'service|port' (R65) or a tuple
                rx_b, tx_b, rx_p, tx_p = (list(val) + [0, 0, 0, 0])[:4]
                rows.append([_label(service), str(port_id) if port_id is not None and port_id >= 0 else '-',
                             protos.get((service, port_id), ''), rx_b, tx_b, rx_p + tx_p])
            rows.sort(key=lambda r: -(r[3] + r[4]))
            return Table('traffic', rows[:limit],
                         total=['Total', '', '', sum(r[3] for r in rows), sum(r[4] for r in rows),
                                sum(r[5] for r in rows)])
        return None

    def _top_hosts(self, start, end, limit):
        sec = self._sec()
        if sec is None:
            return Table('top_hosts', [])
        counts, read, cut = {}, 0, False
        deadline = time.monotonic() + TOP_EVENTS_SECONDS
        for rec in sec.iter_archive_newest('events', start, end, lambda r: r.get('kind') not in NOT_COUNTED):
            read += 1
            if read > TOP_EVENTS_LIMIT or (not read % 1000 and time.monotonic() > deadline):
                cut = True
                break
            ip = rec.get('ip')
            if not ip:
                continue
            ent = counts.setdefault(ip, [0, set()])
            ent[0] += int(rec.get('n', 1))
            ent[1].add(rec.get('service') or '')
        now = self._is_now(end)
        rows = []
        for ip, (num, services) in sorted(counts.items(), key=lambda kv: -kv[1][0])[:limit]:
            state = ('yes' if sec.is_banned(ip) else 'no') if now else ''     # all bans, also networks
            rows.append([str(ip), num, ', '.join(_label(s) for s in sorted(services) if s), state])
        # WEB-76 (user): the sum of the shown top hosts only - labelled as such ("Summe der Top N"), translated; cut:
        # only the newest records were counted, the label says so
        if not rows:
            return Table('top_hosts', rows)
        label = (TOTAL_KEY_SEP.join(('stat_sec_top_sum', str(len(rows)))) if not cut else
                 TOTAL_KEY_SEP.join(('stat_sec_top_sum_cut', str(len(rows)), str(read - 1))))
        return Table('top_hosts', rows, total=[label, sum(r[1] for r in rows), '', ''])

    def kpis(self, start, end):
        hours = self._hours(start, end)
        events = sum(n for h in hours for k, n in (h.get('events') or {}).items()
                     if self._split(k)[1] not in NOT_COUNTED)
        alerts = sum(h.get('alerts', 0) or 0 for h in hours)
        out = []
        if self._is_now(end):
            snap = self._snap()
            bans = snap.get('bans', [])                         # cut to SNAPSHOT_BANS, permanent ones first
            permanent = any(not b.get('until') for b in bans)
            count = (snap.get('status') or {}).get('bans', len(bans))
            out.append(Kpi('bans_active', 'stat_k_sec_bans_active', float(count), 'count',
                           severity='warn' if permanent else 'ok', cli_label='Bans', public=False))
        out.append(Kpi('events', 'stat_k_sec_events', float(events), 'count', cli_label='Events', public=False))
        out.append(Kpi('alerts', 'stat_k_sec_alerts', float(alerts), 'count', severity='warn' if alerts else 'ok',
                       cli_label='Alerts', public=False))
        return out

    def events(self, start, end, kinds=None):
        want = tuple(k for k in ('ban', 'alert') if not kinds or k in kinds)
        if not want:
            return []
        out = []
        for rec in self._actions(start, end, want):
            action = rec.get('action')
            host = str((rec.get('key') if action == 'ban' else rec.get('ip')) or '')
            args = {'host': host, 'rule': rec.get('rule') or '', 'service': rec.get('service') or ''}
            if action == 'ban':
                args['permanent'] = not rec.get('until')
            out.append(Event(rec.get('t', 0), action, f'stat_e_sec_{action}', args, rec.get('service') or None,
                             'alarm' if action == 'ban' else 'warn'))
        return out

    def coverage(self):
        now = self._clock()
        looked, result = self._coverage
        if now - looked < COVERAGE_TTL:
            return dict(result)
        result = {}
        sec = self._sec()
        store = getattr(getattr(sec, 'engine', None), 'store', None)
        oldest = store.oldest('hours') if hasattr(store, 'oldest') else None
        if oldest is None:
            oldest = min((h['t'] for h in self._snap().get('hours', [])), default=None)
        if oldest is not None:
            result = {'hour': float(oldest), 'day': float(oldest)}
            self._coverage = (now, result)              # an empty result is looked up again next time
        return dict(result)

    # ---------------------------------------------------------------- states NOW (C6, spec section 10)
    acks = True         # one acknowledgement state: the notices of the security system ('seen' is audited)

    def conditions(self):
        """ Every open notice (all areas) as a Condition: key 'notice:<id>', severity 1:1, since = first,
            open ['security', 'notices', '<id>']. Memory only (published snapshot). A notice with a finished
            text gets title_key 'sec_ntc_plain' with {'text'}. """
        if Condition is None:
            return []
        out = []
        for ntc in self._snap().get('notices') or []:
            if ntc.get('state', 'open') != 'open' or ntc.get('id') is None:
                continue
            nid = str(ntc['id'])
            key = str(ntc.get('text_key') or '')
            args = dict(ntc.get('args') or {})
            if key:
                args.setdefault('text', str(ntc.get('text') or ''))
            else:
                key, args = 'sec_ntc_plain', {'text': str(ntc.get('text') or ntc.get('kind') or '')}
            sev = ntc.get('severity') if ntc.get('severity') in NOTICE_SEVERITIES else 'warn'
            out.append(Condition(f'notice:{nid}', key, args, sev, None,
                                 float(ntc['first']) if ntc.get('first') else None, ['security', 'notices', nid]))
        return out

    def ack(self, keys, who: str = 'GUI') -> int:
        """ 'seen' for own keys 'notice:<id>' at the security system (audited with who). Foreign or broken keys
            are skipped; an error acknowledges nothing (0, logged throttled). """
        ids = []
        for key in keys or []:
            kind, _, nid = str(key).partition(':')
            if kind == 'notice' and nid.isdigit():
                ids.append(int(nid))
        if not ids:
            return 0
        sec = self._sec()
        if sec is None:
            return 0
        try:
            return len(sec.admin.notice_state(ids, 'seen', who=str(who or 'GUI')[:40]) or [])
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('sec-stat', 'ack'),
                          f"Security statistics: acknowledging notices failed: {ex!r}")
            return 0

    def snapshot(self):
        snap = self._snap()
        if not snap:
            return None
        st = snap.get('status') or {}
        now = self._clock()
        hours = snap.get('hours', [])
        last = [h for h in hours if h.get('t', 0) > now - 3600]
        per = (st.get('per_service') or {}).get('lines', {})
        lines = {f'{k[0]}:{k[1]}' if isinstance(k, (tuple, list)) else str(k): dict(v) for k, v in per.items()}
        bans_active = st.get('bans', len(snap.get('bans', [])))
        state = {
            'running': bool(st.get('running', True)),
            'enabled': bool(st.get('enabled', True)),
            'bans_active': bans_active,
            'events_1h': sum(n for h in last for k, n in (h.get('events') or {}).items()
                             if self._split(k)[1] not in NOT_COUNTED),
            'alerts_1h': sum(h.get('alerts', 0) or 0 for h in last),
            'per_service': lines,
            'login_waits': len(snap.get('login_waits') or []),
        }
        kpis = [Kpi('bans_active', 'stat_k_sec_bans_active', float(bans_active), 'count', cli_label='Bans',
                    public=False)]
        return Snapshot(ts=now, kpis=kpis, state={'security': state})


def make(popt_core=None):
    from core.security import get_security
    return SecurityStatProvider(get_security)
