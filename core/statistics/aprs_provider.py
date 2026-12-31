"""
    PoPT - statistics provider 'aprs_traffic': APRS packets, stations, messages, IGate and digi in the
    statistics window (PRIO_LISTE "APRS-Statistiken ins Hauptstatistikfenster"). Weather stays out (PRIO 37,
    WX window, provider 'aprs' of DEV-APRS).

    Only from counters the APRS station already keeps (ax25aprs/aprs_mon_stats.APRSmonStats, memory only):
      mon_stats.hourly     optional core.statistics.hourly.HourlyCounters, fed by APRSmonStats (patch to
                           DEV-APRS) under the names in RING_* below - history of the last 48 hours, any range
      mon_stats.snapshot('start')  counters since start - used without the ring, and only for a range that
                           covers the program start and ends now (otherwise the figures would not fit the range)
    Public: APRS is broadcast to everyone; the tables with calls (stations, digis) are sysop only all the same.
    Hub thread only, never Tk. Spec: doc/specs/statistics_provider.txt
"""
import time
from datetime import datetime

from core.statistics.audit import ring_events
from core.statistics.hourly import hour_start
from core.statistics.periods import bucket_of, bucket_starts
from core.statistics.provider import StatProvider, log_source_error
from core.statistics.types import ColumnDef, Event, Kpi, MetricDef, PanelDef, Series, SeriesSet, Table, TableDef, ViewDef

NOW_SLACK_S = 120.0
START_SLACK_S = 60.0        # a range starting up to a minute after the program start still covers it
TOP_N = 20

# hourly ring names (contract with APRSmonStats.hourly, DEV-APRS)
RING_RX_RF, RING_RX_IS, RING_DUPES = 'rx_rf', 'rx_is', 'dupes'
RING_TYPE = 'type:'         # + pack_type: pos, msg, wx, obj, status, telem, other (RF and APRS-IS)
RING_STATION = 'st:'        # + sender call, RF only
RING_DIGI = 'dg:'           # + call of a digi that repeated the packet, RF only
RING_DECISION = 'dec:'      # + IGate / digi decision code (ax25aprs/aprs_decisions)

DEC_IGATE_RF_IS = 'ig_is_ok'    # heard on RF, gated to APRS-IS
DEC_IGATE_IS_RF = 'ig_rf_ok'    # from APRS-IS, sent on RF
DEC_DIGI = 'digi_ok'            # digipeated
RING_MSG = 'msg:'               # + rx tx ack rej timeout resent unsent: own messages (DEV-APRS 85510f84, b2d5025b)
RING_BEACON_TX = 'bcn:tx'       # beacons sent, per beacon and port

# metric id -> ring name (counter metrics)
COUNTERS = {
    'rx_rf': RING_RX_RF,
    'rx_is': RING_RX_IS,
    'msg': RING_TYPE + 'msg',
    'igate_rf_is': RING_DECISION + DEC_IGATE_RF_IS,
    'igate_is_rf': RING_DECISION + DEC_IGATE_IS_RF,
    'digi': RING_DECISION + DEC_DIGI,
    'dupes': RING_DUPES,
    'msg_rx': RING_MSG + 'rx',
    'msg_tx': RING_MSG + 'tx',
    'msg_ack': RING_MSG + 'ack',
    'msg_rej': RING_MSG + 'rej',
    'msg_timeout': RING_MSG + 'timeout',
    'msg_resent': RING_MSG + 'resent',
    'msg_unsent': RING_MSG + 'unsent',      # never went out (APRS>STATISTIK-19)
    'bcn_tx': RING_BEACON_TX,
}
CLI = {'rx_rf': 'RX RF', 'rx_is': 'RX IS', 'msg': 'Msg', 'igate_rf_is': 'IG RF>IS', 'igate_is_rf': 'IG IS>RF',
       'digi': 'Digi', 'dupes': 'Dupes', 'stations': 'Stations', 'msg_rx': 'Msg RX', 'msg_tx': 'Msg TX',
       'msg_ack': 'Ack', 'msg_rej': 'Rej', 'msg_timeout': 'Timeout', 'msg_resent': 'Resent', 'msg_unsent': 'Unsent',
       'bcn_tx': 'Beacons'}


class APRSTrafficProvider(StatProvider):
    id = 'aprs_traffic'
    title_key = 'stat_area_aprs_traffic'
    order = 51
    public = True               # APRS is public; tables with calls are marked sysop only

    def __init__(self, get_mon_stats, clock=time.time, get_open_msgs=None):
        """ get_mon_stats() -> APRSmonStats of the APRS station, or None (no APRS station);
        get_open_msgs() -> own messages waiting for an answer (APRS station msg_open_count), optional """
        self._get_mon_stats = get_mon_stats
        self._get_open_msgs = get_open_msgs
        self._clock = clock

    # ---------------------------------------------------------------- sources
    def _stats(self):
        try:
            stats = self._get_mon_stats()
        except Exception:
            log_source_error(self.id, 'APRS station')
            return None
        return stats if callable(getattr(stats, 'snapshot', None)) else None

    @staticmethod
    def _ring(stats):
        ring = getattr(stats, 'hourly', None)
        return ring if callable(getattr(ring, 'hours', None)) else None

    def _is_now(self, end) -> bool:
        return not end or end >= self._clock() - NOW_SLACK_S

    def _since_start(self, stats, start, end):
        """ snapshot since start when the range covers the program start and ends now, else None """
        if not self._is_now(end):
            return None
        started = getattr(stats, 'started', None)
        if started is None or start > float(started) + START_SLACK_S:
            return None
        try:
            return stats.snapshot('start')
        except Exception:
            log_source_error(self.id, 'APRS counters')
            return None

    def _sums(self, start, end):
        """ {ring name: count} for the range: from the ring, or since start (snapshot, translated into ring
        names); None when neither fits the range """
        stats = self._stats()
        if stats is None:
            return None
        ring = self._ring(stats)
        if ring is not None:
            out = {}
            for _hour, counts in ring.hours(start, end):
                for name, n in counts.items():
                    out[name] = out.get(name, 0) + n
            return out
        snap = self._since_start(stats, start, end)
        if snap is None:
            return None
        out = {RING_RX_RF: snap.get('rf', 0), RING_RX_IS: snap.get('is', 0), RING_DUPES: snap.get('dupes', 0)}
        for typ, n in (snap.get('types') or {}).items():
            out[RING_TYPE + str(typ)] = n
        for call, n in snap.get('stations') or ():       # top 10 only (no distinct count since start)
            out[RING_STATION + str(call)] = n
        for call, n in snap.get('digis') or ():
            out[RING_DIGI + str(call)] = n
        for part in ('igate', 'digi'):
            for code, n in (snap.get(part) or {}).items():
                out[RING_DECISION + str(code)] = n
        out['_top_only'] = 1
        return out

    @staticmethod
    def _with_prefix(sums, prefix):
        return {k[len(prefix):]: v for k, v in sums.items() if k.startswith(prefix)}

    # ---------------------------------------------------------------- description
    def available(self):
        if self._stats() is None:
            return False, 'stat_aprs_no_station'
        return True, ''

    def metrics(self):
        out = [MetricDef(mid, f'stat_m_aprs_{mid}', 'count', 'counter', None, ['hour', 'day'], cli_label=CLI[mid])
               for mid in COUNTERS]
        # distinct RF stations per bucket (a station in several hours of a day counts once for the day)
        out.append(MetricDef('stations', 'stat_m_aprs_stations', 'count', 'gauge', None, ['hour', 'day'],
                             cli_label=CLI['stations']))
        return out

    def tables(self):
        return [
            TableDef('types', 'stat_t_aprs_types', [
                ColumnDef('type', 'stat_c_aprs_type', 'text', cli_label='Type'),
                ColumnDef('count', 'stat_c_count', 'count', cli_label='Count'),
                ColumnDef('share', 'stat_c_share', 'percent', cli_label='Share%'),
            ], default_sort='count'),
            TableDef('decisions', 'stat_t_aprs_decisions', [
                ColumnDef('part', 'stat_c_aprs_part', 'key', cli_label='Part'),
                ColumnDef('decision', 'stat_c_aprs_decision', 'key', cli_label='Decision'),
                ColumnDef('count', 'stat_c_count', 'count', cli_label='Count'),
            ], default_sort='count'),
            TableDef('stations', 'stat_t_aprs_stations', [
                ColumnDef('call', 'stat_c_aprs_t_call', 'text', cli_label='Call'),
                ColumnDef('count', 'stat_c_aprs_packets', 'count', cli_label='Packets'),
            ], default_sort='count', public=False),
            TableDef('digis', 'stat_t_aprs_digis', [
                ColumnDef('call', 'stat_c_aprs_t_call', 'text', cli_label='Call'),
                ColumnDef('count', 'stat_c_aprs_packets', 'count', cli_label='Packets'),
            ], default_sort='count', public=False),
        ]

    def views(self):
        return [
            ViewDef('packets', 'stat_v_aprs_packets', [
                PanelDef('kpi', ['rx', 'stations', 'msg']),
                PanelDef('stacked', ['rx_rf', 'rx_is']),
                PanelDef('timeseries', ['stations']),
                PanelDef('pie', ['types']),
                PanelDef('table', ['types']),
            ]),
            ViewDef('gateway', 'stat_v_aprs_gateway', [
                PanelDef('kpi', ['igate_rf_is', 'igate_is_rf', 'digi']),
                PanelDef('bar', ['igate_rf_is', 'igate_is_rf', 'digi']),
                PanelDef('timeseries', ['msg']),
                PanelDef('table', ['decisions']),
            ]),
            ViewDef('messages', 'stat_v_aprs_messages', [
                PanelDef('kpi', ['msg_tx', 'msg_rx', 'msg_open', 'msg_ack_rate']),
                PanelDef('bar', ['msg_tx', 'msg_ack', 'msg_rej', 'msg_timeout', 'msg_resent', 'msg_unsent']),
                PanelDef('timeseries', ['msg_rx']),
                PanelDef('timeseries', ['bcn_tx']),
            ]),
            ViewDef('stations', 'stat_v_aprs_stations', [
                PanelDef('table', ['stations']),
                PanelDef('table', ['digis']),
            ]),
        ]

    def coverage(self) -> dict:
        stats = self._stats()
        ring = self._ring(stats) if stats is not None else None
        hours = ring.hours() if ring is not None else []
        if not hours:
            return {}
        return {'minute': self._clock(), 'hour': hours[0][0], 'day': hours[0][0]}   # no minutes: hours

    # ---------------------------------------------------------------- series
    def series(self, query):
        stats = self._stats()
        ring = self._ring(stats) if stats is not None else None
        if ring is None:
            return None                     # no history without the ring
        res = 'hour' if query.resolution == 'minute' else query.resolution
        buckets = bucket_starts(query.start, query.end, res)
        index = {b: i for i, b in enumerate(buckets)}
        wanted = [m for m in query.metric_ids if m in COUNTERS or m == 'stations']
        values = {m: [None] * len(buckets) for m in wanted}
        calls = [set() for _ in buckets]
        for hour, counts in ring.hours(query.start, query.end):
            idx = index.get(bucket_of(datetime.fromtimestamp(hour), res))
            if idx is None:
                continue
            for m in wanted:
                if m == 'stations':
                    calls[idx].update(k for k in counts if k.startswith(RING_STATION))
                    values[m][idx] = float(len(calls[idx]))
                else:
                    cur = values[m][idx]
                    values[m][idx] = float(counts.get(COUNTERS[m], 0)) + (cur or 0.0)
        return SeriesSet(res, buckets, [Series(m, values[m]) for m in wanted],
                         source='APRS monitor (memory, 48 h)')

    # ---------------------------------------------------------------- tables
    def table(self, table_id, start, end, entity_ids=None, limit=200):
        sums = self._sums(start, end)
        if sums is None:
            return None
        if table_id == 'types':
            types = self._with_prefix(sums, RING_TYPE)
            total = sum(types.values())
            rows = [[typ, n, round(n / total * 100.0, 1) if total else 0.0]
                    for typ, n in sorted(types.items(), key=lambda kv: (-kv[1], kv[0])) if n]
            return Table('types', rows[:limit])     # WEB-76 (user): no total - KPI rx holds the sum, the pie the shares
        if table_id == 'decisions':
            rows = []
            for code, n in self._with_prefix(sums, RING_DECISION).items():
                if not n:
                    continue
                part = 'stat_aprs_part_digi' if code.startswith('digi') else 'stat_aprs_part_igate'
                rows.append([part, f'aprs_dec_{code}', n])
            rows.sort(key=lambda r: (-r[2], r[1]))
            # WEB-76 (user): no total - a sum of different decision codes means nothing; the KPIs show each code
            return Table('decisions', rows[:limit])
        if table_id in ('stations', 'digis'):
            calls = self._with_prefix(sums, RING_STATION if table_id == 'stations' else RING_DIGI)
            rows = [[call, n] for call, n in sorted(calls.items(), key=lambda kv: (-kv[1], kv[0])) if n]
            return Table(table_id, rows[:min(limit, TOP_N)])
        return None

    # ---------------------------------------------------------------- KPIs
    def kpis(self, start, end):
        sums = self._sums(start, end)
        if sums is None:
            return []
        rx = sums.get(RING_RX_RF, 0) + sums.get(RING_RX_IS, 0)
        out = [Kpi('rx', 'stat_k_aprs_rx', float(rx), 'count', cli_label='APRS RX')]
        if not sums.get('_top_only'):       # distinct stations only from the ring
            out.append(Kpi('stations', 'stat_k_aprs_stations',
                           float(len(self._with_prefix(sums, RING_STATION))), 'count', cli_label='APRS calls'))
        for mid in ('msg', 'igate_rf_is', 'igate_is_rf', 'digi', 'msg_tx', 'msg_rx', 'bcn_tx'):
            out.append(Kpi(mid, f'stat_m_aprs_{mid}', float(sums.get(COUNTERS[mid], 0)), 'count',
                           cli_label=CLI[mid]))
        sent = sums.get(COUNTERS['msg_tx'], 0)
        if sent:                            # share of own messages answered with an ack in the range
            rate = min(100.0, sums.get(COUNTERS['msg_ack'], 0) / sent * 100.0)
            out.append(Kpi('msg_ack_rate', 'stat_k_aprs_ack_rate', round(rate, 1), 'percent',
                           severity='warn' if sent >= 5 and rate < 50.0 else 'ok', cli_label='Ack%'))
        if self._get_open_msgs is not None and self._is_now(end):
            try:
                opened = int(self._get_open_msgs())
            except Exception:
                log_source_error(self.id, 'APRS open messages')
            else:
                out.append(Kpi('msg_open', 'stat_k_aprs_msg_open', float(opened), 'count', cli_label='Msg open'))
        return out


    # ---------------------------------------------------------------- events (PRIO 71 A3)
    EVENT_SPEC = (('dec', ('ig_rate',), 'igate_rate', 'stat_e_aprs_ig_rate', 'warn'),
                  ('dec', ('digi_loop',), 'digi_loop', 'stat_e_aprs_digi_loop', 'info'))

    def events(self, start, end, kinds=None):
        """ per hour: I-Gate rate limit hit, digi loops; per hour and port: unreadable packets
        (count only - the packet itself is never shown) """
        stats = self._stats()
        ring = self._ring(stats) if stats is not None else None
        evs = ring_events(ring.hours(), start, end, self.EVENT_SPEC) if ring is not None else []
        getter = getattr(stats, 'parse_errors', None)
        if callable(getter):
            per = {}
            try:
                errors = getter()
            except Exception:
                log_source_error(self.id, 'APRS parse errors')
                errors = []
            for err in errors:
                ts = float(err.get('time', 0) or 0)
                if start <= ts <= end:
                    key = (hour_start(ts), str(err.get('port_id', '')))
                    per[key] = per.get(key, 0) + 1
            for (hour, port), n in per.items():
                evs.append(Event(max(hour, start), 'parse_error', 'stat_e_aprs_parse_error',
                                 {'n': n, 'entity': port}, port or None, 'info'))
        evs.sort(key=lambda ev: ev.ts)
        return [e for e in evs if not kinds or e.kind in kinds]


def make(popt_core):
    if popt_core is None or not hasattr(popt_core, 'get_aprs_ais'):
        return None

    def get_mon_stats():
        ais = popt_core.get_aprs_ais()
        return getattr(ais, 'mon_stats', None)

    def get_open_msgs():
        getter = getattr(popt_core.get_aprs_ais(), 'msg_open_count', None)
        return getter() if callable(getter) else 0      # older APRS station: nothing known
    return APRSTrafficProvider(get_mon_stats=get_mon_stats, get_open_msgs=get_open_msgs)
