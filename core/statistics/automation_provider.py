"""
    PoPT - statistics provider 'automation': rules of the automation (DEV-Plan-Automation).

    Reads popt_core.get_automation() (automation/manager.AutomationManager), attributes only:
      .engine                     automation/rules.RuleEngine: rules(), is_active(rule id),
                                  .brake.denied (send brake refusals since start, all rules)
      .stat_hourly                optional core.statistics.hourly.HourlyCounters (counting patch to
                                  DEV-Plan-Automation), names:
                                    fired:<rule id>        rule became active ('on')
                                    brake:<rule id>        radio action refused by the send brake
                                    action:<type>          action executed ('on' / 'off', not 'tick')
                                    action_error:<type>    action raised an exception
                                  without it: rules now and the brake total since start only.
    Sysop area (public = False): rule names are the sysop's own texts.
    Hub thread only. Spec: doc/specs/statistics_provider.txt
"""
import time
from datetime import datetime

from core.statistics.audit import ring_events
from core.statistics.periods import bucket_of, bucket_starts
from core.statistics.provider import StatProvider
from core.statistics.types import (ColumnDef, Entity, Kpi, MetricDef, PanelDef, Series, SeriesSet, Snapshot, Table,
                                   TableDef, ViewDef)

NOW_SLACK_S = 120.0
# metric id -> (ring prefix, entity type)
METRICS = {
    'fired': ('fired', 'rule'),
    'brake': ('brake', 'rule'),
    'actions': ('action', 'action'),
    'action_errors': ('action_error', 'action'),
}


class AutomationStatProvider(StatProvider):
    id = 'automation'
    title_key = 'stat_area_automation'
    order = 82
    public = False

    def __init__(self, get_automation, clock=time.time):
        """ get_automation() -> AutomationManager or None (automation off) """
        self._get = get_automation
        self._clock = clock

    # ---------------------------------------------------------------- sources
    def _auto(self):
        try:
            return self._get()
        except Exception:
            return None

    def _engine(self):
        return getattr(self._auto(), 'engine', None)

    def _rules(self) -> list:
        try:
            rules = self._engine().rules()
        except Exception:
            return []
        return [r for r in rules or [] if isinstance(r, dict) and r.get('id') is not None]

    def _ring(self):
        ring = getattr(self._auto(), 'stat_hourly', None)
        return ring if callable(getattr(ring, 'hours', None)) else None

    def _hours(self, start=None, end=None) -> list:
        ring = self._ring()
        if ring is None:
            return []
        try:
            return ring.hours(start, end) if start is not None else ring.hours()
        except Exception:
            return []

    def _ids(self, entity_type, hours=None) -> list:
        """ rule ids (rules now, then rules only in the ring) or action types (rules, then ring) """
        out = []
        if entity_type == 'rule':
            out = [str(r['id']) for r in self._rules()]
        elif entity_type == 'action':
            for r in self._rules():
                for act in r.get('actions') or []:
                    kind = str((act or {}).get('type') or '')
                    if kind and kind not in out:
                        out.append(kind)
        prefixes = {p for p, et in METRICS.values() if et == entity_type}
        extra = set()
        for _h, counts in (self._hours() if hours is None else hours):
            for name in counts:
                prefix, _, key = name.partition(':')
                if prefix in prefixes and key and key not in out:
                    extra.add(key)
        return out + sorted(extra)

    def _brake_total(self):
        try:
            return int(self._engine().brake.denied)
        except Exception:
            return None

    def _is_active(self, rid) -> bool:
        try:
            return bool(self._engine().is_active(rid))
        except Exception:
            return False

    def _is_now(self, end) -> bool:
        return not end or end >= self._clock() - NOW_SLACK_S

    # ---------------------------------------------------------------- description
    def available(self):
        if self._engine() is None:
            return False, 'stat_no_automation'
        if not self._rules() and not self._hours():
            return False, 'stat_no_automation_rules'
        return True, ''

    def metrics(self):
        res = ['hour', 'day']
        labels = {'fired': 'Fired', 'brake': 'Brake', 'actions': 'Actions', 'action_errors': 'Errors'}
        return [MetricDef(mid, f'stat_m_auto_{mid}', 'count', 'counter', et, res, cli_label=labels[mid])
                for mid, (_p, et) in METRICS.items()]

    def tables(self):
        def c(cid, unit='count', label=''):
            return ColumnDef(cid, f'stat_c_auto_{cid}', unit, cli_label=label or cid)
        return [
            TableDef('rules', 'stat_t_auto_rules', [
                c('rule', 'text', 'Rule'), c('trigger', 'text', 'Trigger'), c('state', 'key', 'State'),
                c('actions_n', label='Actions'), c('fired', label='Fired'), c('brake', label='Brake'),
            ], default_sort='fired', entity_type='rule'),
            TableDef('actions', 'stat_t_auto_actions', [
                c('action', 'text', 'Action'), c('radio', 'key', 'Radio'), c('rules_n', label='Rules'),
                c('actions', label='Executed'), c('action_errors', label='Errors'),
            ], default_sort='actions', entity_type='action'),
        ]

    def views(self):
        return [
            ViewDef('rules', 'stat_v_auto_rules', [
                PanelDef('kpi', ['rules', 'active', 'fired', 'brake']),
                PanelDef('bar', ['fired'], {'by_entity': True}),
                PanelDef('bar', ['brake'], {'by_entity': True}),
                PanelDef('table', ['rules']),
            ]),
            ViewDef('actions', 'stat_v_auto_actions', [
                PanelDef('kpi', ['actions', 'action_errors']),
                PanelDef('bar', ['actions'], {'by_entity': True}),
                PanelDef('timeseries', ['action_errors']),
                PanelDef('table', ['actions']),
            ]),
        ]

    def entities(self, entity_type='rule', start=0.0, end=0.0):
        if entity_type == 'rule':
            names = {str(r['id']): str(r.get('name') or r['id']) for r in self._rules()}
            return [Entity(i, names.get(i, i)) for i in self._ids('rule')]
        if entity_type == 'action':
            return [Entity(i, i) for i in self._ids('action')]
        return []

    def coverage(self) -> dict:
        hours = self._hours()
        if not hours:
            return {}
        return {'minute': self._clock(), 'hour': hours[0][0], 'day': hours[0][0]}

    # ---------------------------------------------------------------- series
    def series(self, query):
        if self._ring() is None:
            return None
        res = 'hour' if query.resolution == 'minute' else query.resolution
        buckets = bucket_starts(query.start, query.end, res)
        index = {b: i for i, b in enumerate(buckets)}
        hours = self._hours(query.start, query.end)
        out = []
        for mid in query.metric_ids:
            if mid not in METRICS:
                continue
            prefix, etype = METRICS[mid]
            ids = [i for i in self._ids(etype) if not query.entity_ids or i in query.entity_ids]
            values = {i: [None] * len(buckets) for i in ids}
            for hour, counts in hours:
                idx = index.get(bucket_of(datetime.fromtimestamp(hour), res))
                if idx is None:
                    continue
                for i in ids:
                    v = float(counts.get(f'{prefix}:{i}', 0))
                    cur = values[i][idx]
                    values[i][idx] = v if cur is None else cur + v
            out.extend(Series(mid, values[i], i) for i in ids)
        return SeriesSet(res, buckets, out, source='automation (memory, 48 h)')

    # ---------------------------------------------------------------- tables / KPIs
    @staticmethod
    def _sum(hours, prefix, key=None) -> int:
        total = 0
        for _h, counts in hours:
            for name, n in counts.items():
                p, _, k = name.partition(':')
                if p == prefix and (key is None or k == key):
                    total += n
        return total

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id not in ('rules', 'actions') or self._engine() is None:
            return None
        now = self._is_now(end)
        has_ring = self._ring() is not None
        if not now and not has_ring:
            return None
        hours = self._hours(start, end)
        rules = self._rules()
        rows = []
        if table_id == 'rules':
            by_id = {str(r['id']): r for r in rules}
            for rid in self._ids('rule'):
                if entity_ids and rid not in entity_ids:
                    continue
                rule = by_id.get(rid)
                if rule is None:
                    state = 'stat_auto_state_removed'
                elif not rule.get('enabled', True):
                    state = 'stat_auto_state_off'
                else:
                    state = 'stat_auto_state_active' if self._is_active(rule['id']) else 'stat_auto_state_idle'
                trig = str(((rule or {}).get('trigger') or {}).get('type') or '')
                label = str((rule or {}).get('name') or rid)
                rows.append([label, trig, state, len((rule or {}).get('actions') or []),
                             self._sum(hours, 'fired', rid) if has_ring else '',
                             self._sum(hours, 'brake', rid) if has_ring else ''])
            first_num = 3
        else:
            from_rules = {}
            radio = set()
            for r in rules:
                for act in r.get('actions') or []:
                    kind = str((act or {}).get('type') or '')
                    if kind:
                        from_rules[kind] = from_rules.get(kind, 0) + 1
            try:
                from automation.rules import RADIO_ACTIONS
                radio = set(RADIO_ACTIONS)
            except Exception:
                radio = set()
            for kind in self._ids('action'):
                if entity_ids and kind not in entity_ids:
                    continue
                rows.append([kind, 'stat_auto_radio_yes' if kind in radio else 'stat_auto_radio_no',
                             from_rules.get(kind, 0),
                             self._sum(hours, 'action', kind) if has_ring else '',
                             self._sum(hours, 'action_error', kind) if has_ring else ''])
            first_num = 2
        total = None
        if len(rows) > 1:
            total = ['Total'] + [''] * (first_num - 1) + [
                sum(r[i] for r in rows) if all(isinstance(r[i], int) for r in rows) else ''
                for i in range(first_num, len(rows[0]))]
        return Table(table_id, rows[:limit], total=total)

    def kpis(self, start, end):
        engine = self._engine()
        if engine is None:
            return []
        out = []
        now = self._is_now(end)
        rules = self._rules()
        if now:
            out.append(Kpi('rules', 'stat_k_auto_rules', float(len(rules)), 'count', cli_label='Rules'))
            out.append(Kpi('active', 'stat_k_auto_active', float(sum(1 for r in rules if self._is_active(r['id']))),
                           'count', cli_label='Active'))
        if self._ring() is not None:
            hours = self._hours(start, end)
            for kid, prefix, label in (('fired', 'fired', 'Fired'), ('brake', 'brake', 'Brake'),
                                       ('actions', 'action', 'Actions'),
                                       ('action_errors', 'action_error', 'Errors')):
                out.append(Kpi(kid, f'stat_k_auto_{kid}', float(self._sum(hours, prefix)), 'count',
                               cli_label=label))
        elif now:
            brake = self._brake_total()
            if brake is not None:
                out.append(Kpi('brake', 'stat_k_auto_brake_start', float(brake), 'count', cli_label='Brake'))
        return out

    def snapshot(self):
        rules = self._rules()
        if not rules:
            return None
        state = {'rules': len(rules), 'active': sum(1 for r in rules if self._is_active(r['id'])),
                 'brake_denied': self._brake_total()}
        return Snapshot(ts=self._clock(), kpis=[], state={'automation': state})


    # ---------------------------------------------------------------- events (PRIO 71 A3)
    EVENT_SPEC = (('brake', None, 'auto_brake', 'stat_e_auto_brake', 'warn'),
                  ('action_error', None, 'auto_action_error', 'stat_e_auto_action_error', 'warn'))

    def events(self, start, end, kinds=None):
        """ per hour: send brake per rule, failed actions per action type """
        evs = ring_events(self._hours(), start, end, self.EVENT_SPEC)
        return [e for e in evs if not kinds or e.kind in kinds]


def make(popt_core):
    if popt_core is None:
        return None
    get = getattr(popt_core, 'get_automation', None)
    if not callable(get):
        # ai-dev before S4c: the automation is not wired in yet; ask again on every call
        return AutomationStatProvider(get_automation=lambda: getattr(popt_core, 'get_automation', lambda: None)())
    return AutomationStatProvider(get_automation=get)
