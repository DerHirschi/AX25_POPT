"""
    PoPT - statistics provider 'ports': traffic per AX.25 port.

    History from the PortStatistic table (minute rows, RX; compacted hour/day tables follow in
    S2b), state NOW from ax25PortStatistic (byte counters since start, 10 s load buckets).
    Load % = bytes / (baud / 8 * seconds) per bucket. Until TX is recorded per minute (S2c) the
    history load is based on received frames only (busy_basis 'rx').
"""
import threading
import time
from datetime import date, datetime

from cfg.constant import SQL_TIME_FORMAT
from cfg.popt_config import POPT_CFG
from core.statistics.periods import bucket_of, bucket_seconds, bucket_starts
from core.statistics.provider import StatProvider, log_source_error
from core.statistics.types import (ROW_REST, ColumnDef, Entity, Event, Kpi, MetricDef, PanelDef, Series, SeriesSet,
                                   Snapshot, Table, TableDef, ViewDef)

# a range ending this close to now counts as 'now' (stations heard: last heard time; past ranges: day masks)
NOW_SLACK_S = 120.0
# a run (StatUptime) counts this long past its last heartbeat (PortStatistic UPTIME_BEAT_S 60 s plus slack)
RUN_SLACK_S = 90.0
# radio / IP port: cfg/port_kind.py (PRIO 43, DEV-Config) - the port switch parm_port_kind wins, 'auto' derives it
# from the type. RADIO_PORT_TYPES stays importable here (moved unchanged, KOORDINATION B-0322, Re STATISTIK>AX25-5)
from cfg.port_kind import KIND_IP, KIND_RADIO, RADIO_PORT_TYPES, port_kind as _cfg_port_kind  # noqa: F401
FRAME_TYPES = ('I', 'SABM', 'DM', 'DISC', 'REJ', 'SREJ', 'RR', 'RNR', 'UI', 'UA', 'FRMR')
# PortStatistic row layout (SELECT *), see sql_db/sql_str.py
COL = {'time': 1, 'port_id': 2, 'N_pack': 3, 'DATA_W_HEADER': 26, 'DATA': 27}
COL.update({ft: 4 + i for i, ft in enumerate(('I', 'SABM', 'DM', 'DISC', 'REJ', 'SREJ', 'RR', 'RNR', 'UA', 'UI', 'FRMR'))})
COL.update({f'n_{ft}': 15 + i for i, ft in
            enumerate(('I', 'SABM', 'DM', 'DISC', 'REJ', 'SREJ', 'RR', 'RNR', 'UA', 'UI', 'FRMR'))})

# rolled-up levels (DEV-DB stat_rows) read per resolution; minutes always come from PortStatistic
_LEVELS_FOR = {'hour': ('hour',), 'day': ('hour', 'day')}

# PRIO 162 S4 (sketch DEV-Direwolf/planung/SKIZZE_P162_GUETE_MH_STATISTIK.md 3.2): the receive quality of a Dire
# Wolf port per day, from the day values the MH keeps per station (MyHeard.rxq days: [date ordinal, med, min, max,
# frames, fx25, il2p]) - no table of its own. Days only: at hour / minute the series are empty (the panel says so)
RXQ_METRICS = ('rx_level_med', 'fx_share')
RXQ_RESOLUTIONS = ['day']


def rxq_port_days(rxqs) -> dict:
    """ {date ordinal: (level median, lowest, highest, fx share %)} of a port from the rxq of its stations: the
        median of the station medians weighted by their frames, the band of the station minima / maxima, the FX.25
        share from the counters. A day without frames is left out; damaged values are skipped """
    per = {}
    for rxq in rxqs:
        days = rxq.get('days') if isinstance(rxq, dict) else None
        for day in days or ():
            if not isinstance(day, (list, tuple)) or len(day) < 6 or \
                    not all(type(v) is int for v in day[:6]) or day[4] <= 0:
                continue
            per.setdefault(day[0], []).append(day)
    out = {}
    for ordinal, rows in per.items():
        weighted = sorted((d[1], d[4]) for d in rows)
        total = sum(n for _m, n in weighted)
        half, run, med = total / 2.0, 0, weighted[-1][0]
        for value, n in weighted:
            run += n
            if run >= half:
                med = value
                break
        fx = sum(d[5] for d in rows)
        out[ordinal] = (float(med), float(min(d[2] for d in rows)), float(max(d[3] for d in rows)),
                        round(100.0 * fx / total, 1))
    return out


# metric id -> row column (counters)
_COUNTERS = {'frames': 'N_pack', 'bytes': 'DATA_W_HEADER', 'payload': 'DATA'}
_COUNTERS.update({f'n_{ft}': f'n_{ft}' for ft in FRAME_TYPES})
_COUNTERS.update({f'bytes_{ft}': ft for ft in FRAME_TYPES})


def _row_dt(value):
    if isinstance(value, datetime):
        return value
    text = str(value)[:19]
    if len(text) == 19 and text[10] == ' ':
        # the database's own form: fromisoformat is about 20x faster than strptime (a minute view parses every
        # row - x20 ports took seconds on the hub thread, TW-P147-8); anything else goes the strict way
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            pass
    return datetime.strptime(text, SQL_TIME_FORMAT)



def _second_pass(bucket: float, resolution: str) -> bool:
    """ minute/hour bucket in the second pass of the repeated October hour: the database's local time texts put
    its minutes into the first pass, so it is empty without PoPT being idle (no 0 % there) """
    return resolution in ('minute', 'hour') and datetime.fromtimestamp(bucket).fold == 1

# summed columns as (name, row index), once (was set(_COUNTERS.values()) per row)
_SUM_COLS = tuple((name, COL[name]) for name in sorted(set(_COUNTERS.values())))
# a database time text 'YYYY-MM-DD HH:MM:SS' decides its bucket by this prefix: one parse per bucket, not per row
_BUCKET_PREFIX = {'minute': 16, 'hour': 13, 'day': 10}


AGG_MAX_AGE = 30.0          # s: the requests of one view share the sums of a port (one DB read instead of 4-5)
AGG_CACHE_BUCKETS = 20000   # at most this many cached buckets (about 30 days of hours for 25 ports)


class PortStatProvider(StatProvider):
    id = 'ports'
    title_key = 'stat_area_ports'
    order = 10
    public = True

    def __init__(self, get_mh, get_ports, get_port_cfgs=POPT_CFG.get_port_CFGs, clock=time.time):
        """ get_mh() -> MH (or None), get_ports() -> {port_id: port with .portname},
        get_port_cfgs() -> {port_id: cfg dict with parm_baud} """
        self._get_mh = get_mh
        self._get_ports = get_ports
        self._get_port_cfgs = get_port_cfgs
        self._clock = clock
        self._agg_lock = threading.Lock()
        self._agg_cache = {}        # (port, start, end, resolution) -> (monotonic, {bucket: sums})
        self._tot_cache = {}        # (port, start, end, resolution) -> (monotonic, totals)

    # ---------------------------------------------------------------- description
    def available(self):
        mh = self._get_mh()
        if mh is None:
            return False, 'stat_no_mh'
        if getattr(getattr(mh, 'port_statistic', None), '_db', None) is None:
            return False, 'stat_no_db'
        return True, ''

    def metrics(self):
        out = [
            MetricDef('frames', 'stat_m_frames', 'count', 'counter', 'port', cli_label='Frames'),
            MetricDef('bytes', 'stat_m_bytes', 'bytes', 'counter', 'port', cli_label='Bytes'),
            MetricDef('payload', 'stat_m_payload', 'bytes', 'counter', 'port', cli_label='Payload'),
            MetricDef('busy_pct', 'stat_m_busy', 'percent', 'gauge', 'port', cli_label='Load%'),
            MetricDef('rej_ratio', 'stat_m_rej_ratio', 'percent', 'ratio', 'port',
                      ratio_of=['n_REJ', 'n_I'], cli_label='REJ/I%'),
            # PRIO 162 S4: Dire Wolf receive quality, days only (rxq_port_days)
            MetricDef('rx_level_med', 'stat_m_rx_level_med', 'count', 'gauge', 'port',
                      resolutions=list(RXQ_RESOLUTIONS), cli_label='RX level'),
            MetricDef('fx_share', 'stat_m_fx_share', 'percent', 'gauge', 'port',
                      resolutions=list(RXQ_RESOLUTIONS), cli_label='FX.25%'),
        ]
        for ft in FRAME_TYPES:
            out.append(MetricDef(f'n_{ft}', f'stat_m_n_{ft}', 'count', 'counter', 'port', cli_label=ft))
            out.append(MetricDef(f'bytes_{ft}', f'stat_m_bytes_{ft}', 'bytes', 'counter', 'port',
                                 cli_label=f'{ft} B'))
        return out

    def tables(self):
        return [
            TableDef('types', 'stat_t_types', [
                ColumnDef('type', 'stat_c_type', 'text', cli_label='Type'),
                ColumnDef('count', 'stat_c_count', 'count', cli_label='Count'),
                ColumnDef('bytes', 'stat_c_bytes', 'bytes', cli_label='Bytes'),
                ColumnDef('share', 'stat_c_share', 'percent', cli_label='Share%'),
                ColumnDef('avg_size', 'stat_c_avg_size', 'bytes', cli_label='Avg B'),
            ], default_sort='count', entity_type='port'),
            TableDef('ports', 'stat_t_ports', [
                ColumnDef('port', 'stat_c_port', 'text', cli_label='Port'),
                ColumnDef('frames', 'stat_c_frames', 'count', cli_label='Frames'),
                ColumnDef('n_I', 'stat_c_n_i', 'count', cli_label='I'),
                ColumnDef('n_UI', 'stat_c_n_ui', 'count', cli_label='UI'),
                ColumnDef('payload', 'stat_c_payload', 'bytes', cli_label='Payload'),
                ColumnDef('header', 'stat_c_header', 'bytes', cli_label='Header'),
                ColumnDef('n_REJ', 'stat_c_n_rej', 'count', cli_label='REJ'),
                ColumnDef('busy_pct', 'stat_c_busy', 'percent', cli_label='Load%'),
            ], default_sort='port', entity_type='port'),
            # own TX per radio port (S2c, month report H2); a table of its own: CLI and the month report read the
            # 'ports' rows by position. tx_pct None without full TX data for the range
            TableDef('port_tx', 'stat_t_port_tx', [
                ColumnDef('port', 'stat_c_port', 'text', cli_label='Port'),
                ColumnDef('tx_frames', 'stat_c_tx_frames', 'count', cli_label='TX frames'),
                ColumnDef('tx_bytes', 'stat_c_tx_bytes', 'bytes', cli_label='TX bytes'),
                ColumnDef('tx_pct', 'stat_c_tx_pct', 'percent', cli_label='TX%'),
            ], default_sort='port', entity_type='port'),
            # sums split into radio and IP ports, total in the total row (monthly report §3, B-0322)
            TableDef('port_kinds', 'stat_t_port_kinds', [
                ColumnDef('kind', 'stat_c_port_kind', 'key', cli_label='Kind'),
                ColumnDef('ports', 'stat_c_ports_n', 'count', cli_label='Ports'),
                ColumnDef('frames', 'stat_c_frames', 'count', cli_label='Frames'),
                ColumnDef('connects_in', 'stat_k_connects_in', 'count', cli_label='Conn in'),
                ColumnDef('connects_out', 'stat_k_connects_out', 'count', cli_label='Conn out'),
                ColumnDef('stations_heard', 'stat_k_stations_heard', 'count', cli_label='Heard'),
            ], default_sort='kind'),
        ]

    def views(self):
        types = [f'n_{ft}' for ft in FRAME_TYPES]
        return [
            ViewDef('traffic', 'stat_v_port_traffic', [
                PanelDef('stacked', types, {'stack_by': 'type'}, 'stat_p_frames_by_type'),
                PanelDef('pie', ['types']),
                PanelDef('table', ['types']),
            ]),
            ViewDef('ports', 'stat_v_port_compare', [            # ports side by side (selection bar)
                PanelDef('timeseries', ['frames'], {'by_entity': True}),
                PanelDef('timeseries', ['busy_pct'], {'by_entity': True}),
                PanelDef('table', ['ports']),
                PanelDef('table', ['port_kinds']),
            ]),
            ViewDef('load', 'stat_v_port_load', [
                PanelDef('timeseries', ['busy_pct'], {'by_entity': True}),
                PanelDef('timeseries', ['bytes', 'payload']),
                # 'port_tx' (own TX) not shown yet: empty without radio ports and before PortStatTx (R43)
            ]),
            ViewDef('quality', 'stat_v_port_quality', [
                PanelDef('timeseries', ['rej_ratio'], {'by_entity': True}),
                PanelDef('bar', ['n_REJ', 'n_SREJ', 'n_RNR', 'n_FRMR']),
                # PRIO 162 S4: only Dire Wolf ports with day values have a line (no empty entries)
                PanelDef('timeseries', ['rx_level_med'], {'by_entity': True}),
                PanelDef('timeseries', ['fx_share'], {'by_entity': True}),
            ]),
            ViewDef('profile', 'stat_v_port_profile', [
                PanelDef('heatmap', ['frames'], {'x': 'hour', 'y': 'weekday'}),
            ]),
        ]

    def entities(self, entity_type='port', start=0.0, end=0.0):
        if entity_type != 'port':
            return []
        out = []
        for port_id, port in sorted((self._get_ports() or {}).items()):
            name = getattr(port, 'portname', '') or ''
            out.append(Entity(str(port_id), f'{port_id} {name}'.strip()))
        return out

    # ---------------------------------------------------------------- events (B28, PRIO 71 A3)
    EVENT_SEVERITY = {'port_down': 'warn', 'port_up': 'info', 'port_failed': 'alarm', 'dama_violation': 'warn',
                      'dama_drop': 'warn', 'dama_master': 'info',
                      # A4 (KOORDINATION>CORE-437): mesh link, MCast server; '<area>_more' = lines held back
                      'mesh_lost': 'warn', 'mesh_back': 'info', 'mesh_more': 'warn',
                      'mcast_new': 'info', 'mcast_gone': 'info', 'mcast_loop': 'warn', 'mcast_more': 'warn',
                      # R83 N3: carrier protection
                      'carrier_trip': 'warn', 'carrier_end': 'info', 'carrier_failed': 'alarm',
                      'carrier_locked': 'alarm', 'carrier_release': 'info'}

    def events(self, start, end, kinds=None):
        """ port failures and returns, DAMA violations, drops and master changes since the start (ring
            ax25/ax25_ports/port_events, memory only) """
        from ax25.ax25_ports import port_events
        wanted = set(kinds or port_events.KINDS)
        names = {}
        try:
            names = {pid: getattr(port, 'portname', '') or '' for pid, port in (self._get_ports() or {}).items()}
        except Exception as ex:     # noqa: BLE001  no names: the port numbers alone
            log_source_error('ports', 'port names for events')
        out = []
        for ts, port_id, kind, text, down_s in port_events.entries(start, end):
            if kind not in wanted:
                continue
            entity = f'{port_id} {names.get(port_id, "")}'.strip()
            args = {'entity': entity, 'text': text or '–', 'down_s': '' if down_s is None else f'{down_s:g}'}
            out.append(Event(ts, kind, 'stat_e_' + kind, args, entity_id=str(port_id),
                             severity=self.EVENT_SEVERITY.get(kind, 'info')))
        return out

    # ---------------------------------------------------------------- data
    def _baud(self, port_id) -> int:
        cfg = (self._get_port_cfgs() or {}).get(int(port_id), {}) or {}
        try:
            return max(1, int(cfg.get('parm_baud', 1200) or 1200))
        except (TypeError, ValueError):
            return 1200

    def _rows(self, port_id: int, start: float, end: float) -> list:
        mh = self._get_mh()
        if mh is None:
            return []
        return mh.PortStat_get_data_by_port_range(int(port_id), datetime.fromtimestamp(start),
                                                  datetime.fromtimestamp(end)) or []

    def _rolled_rows(self, port_id: int, start: float, end: float, levels) -> list:
        """ rows already rolled up (S2b): stat_rows('hour'/'day') of DEV-DB as dicts. stat_roll_up MOVES the rows,
        so a time is in exactly one level - minutes, hours and days add up without counting anything twice.
        [] without that DB support (older DB, MH test doubles). """
        mh = self._get_mh()
        db = getattr(getattr(mh, 'port_statistic', None), '_db', None)
        stat_rows = getattr(db, 'stat_rows', None)
        if not levels or not callable(stat_rows):
            return []
        out = []
        for level in levels:
            try:
                out += stat_rows(level, port_id=int(port_id), since=datetime.fromtimestamp(start),
                                 until=datetime.fromtimestamp(end)) or []
            except Exception:
                log_source_error(self.id, f'{level} rows')
        return out

    def _port_ids(self, entity_ids):
        if entity_ids:
            return [int(e) for e in entity_ids]
        return sorted(int(p) for p in (self._get_ports() or {}).keys())

    def _bucket_rows(self, port_id, start, end, res):
        """ {bucket: sums} from the minute rows plus the rolled-up levels that fit the resolution: an hour row
        cannot be split into minutes, a day row not into hours (those buckets stay empty = not covered) """
        agg = self._aggregate(self._rows(port_id, start, end), res)
        self._add_rolled(agg, self._rolled_rows(port_id, start, end, _LEVELS_FOR.get(res, ())), res)
        return agg

    @staticmethod
    def _add_rolled(out, rows, resolution):
        for row in rows:
            try:
                bucket = bucket_of(_row_dt(row['time']), resolution)
            except (KeyError, TypeError, ValueError):
                continue
            acc = out.get(bucket)
            if acc is None:
                acc = out[bucket] = {'_minutes': 0}
            acc['_minutes'] += int(row.get('minutes') or 0)
            for col_name in set(_COUNTERS.values()):
                acc[col_name] = acc.get(col_name, 0) + (row.get(col_name) or 0)

    @staticmethod
    def _aggregate(rows, resolution):
        """ {bucket start: {column: sum, '_minutes': rows}}. A year of minutes of one port is 525 600 rows: the
        bucket of a time text is computed once per prefix (hour/day), not parsed per row (strptime was half of
        the time; a year view did not finish on a Pi) """
        out = {}
        by_prefix = {}
        names = tuple(name for name, _idx in _SUM_COLS)
        idxs = tuple(idx for _name, idx in _SUM_COLS)
        cut = _BUCKET_PREFIX.get(resolution)
        time_idx = COL['time']
        for row in rows:
            value = row[time_idx]
            key = value[:cut] if cut and isinstance(value, str) and len(value) >= 19 else None
            acc = by_prefix.get(key) if key is not None else None
            if acc is None:
                try:
                    bucket = bucket_of(_row_dt(value), resolution)
                except (TypeError, ValueError):
                    continue
                acc = out.get(bucket)
                if acc is None:
                    # a bucket's first row fills it at once (minute buckets mostly have one row: the per column
                    # loop below was the larger half of a minute view)
                    acc = out[bucket] = dict(zip(names, [row[idx] or 0 for idx in idxs]))
                    acc['_minutes'] = 1
                    if key is not None:
                        by_prefix[key] = acc
                    continue
                if key is not None:
                    by_prefix[key] = acc
            acc['_minutes'] += 1
            for name, idx in _SUM_COLS:
                val = row[idx]
                if val:
                    acc[name] += val
        return out

    def series(self, query):
        res = query.resolution if query.resolution in ('minute', 'hour', 'day') else 'hour'
        buckets = bucket_starts(query.start, query.end, res)
        result = SeriesSet(resolution=res, buckets=buckets, source='PortStatistic')
        cover_sum = [0.0] * len(buckets)
        minutes_in = [bucket_seconds(bucket, res) / 60.0 for bucket in buckets]
        port_ids = self._port_ids(query.entity_ids)
        ran = self._ran_check(query.start, query.end) if 'busy_pct' in query.metric_ids else None
        rxq_ids = [m for m in query.metric_ids if m in RXQ_METRICS]
        metric_ids = [m for m in query.metric_ids if m not in RXQ_METRICS]
        if rxq_ids:
            self._rxq_series(result, port_ids, rxq_ids, buckets, res)
            if not metric_ids:
                return result           # no PortStatistic rows needed (and no coverage of them)
        for port_id in port_ids:
            agg = self._agg(port_id, query.start, query.end, res)
            baud = self._baud(port_id)
            accs = [agg.get(bucket) for bucket in buckets]
            for metric_id in metric_ids:
                col = _COUNTERS.get(metric_id)
                if col is not None:
                    # counters (most metrics, e.g. 11 frame types x 60 ports x 1440 minutes): one pass without
                    # _value per bucket - the traffic view's first picture at x20 took ~4 s on the hub thread
                    # (TW-P147-8)
                    result.series.append(Series(metric_id, [float(acc.get(col, 0)) if acc else None for acc in accs],
                                                entity_id=str(port_id)))
                    continue
                values = []
                for bucket in buckets:
                    acc = agg.get(bucket)
                    val = self._value(metric_id, acc, bucket, res, baud)
                    if val is None and metric_id == 'busy_pct' and agg and not _second_pass(bucket, res):
                        # port active in the period: a bucket without frames is idle - unless PoPT was off then
                        off = ran is not None and ran(bucket, bucket + bucket_seconds(bucket, res)) is False
                        val = None if off else 0.0
                    values.append(val)
                result.series.append(Series(metric_id, values, entity_id=str(port_id)))
            for idx, acc in enumerate(accs):
                if acc:
                    cover_sum[idx] += min(1.0, acc['_minutes'] / minutes_in[idx])
        if port_ids:
            result.coverage = [round(c / len(port_ids), 4) for c in cover_sum]
        return result

    def _rxq_series(self, result, port_ids, metric_ids, buckets, res):
        """ PRIO 162 S4: rx_level_med (with the band of the station minima / maxima) and fx_share of the ports with
            day values; nothing at hour / minute and for ports without values (not a Dire Wolf port) """
        if res != 'day':
            return
        mh = self._get_mh()
        by_port = getattr(mh, 'get_mh_db_by_port', None)
        if not callable(by_port):
            return
        days = [date.fromtimestamp(b).toordinal() for b in buckets]
        for port_id in port_ids:
            try:
                rxqs = [getattr(ent, 'rxq', None) for ent in list((by_port(int(port_id)) or {}).values())]
                per = rxq_port_days(r for r in rxqs if isinstance(r, dict))
            except Exception:
                log_source_error(self.id, 'MH receive quality')
                continue
            if not any(d in per for d in days):
                continue
            rows = [per.get(d) for d in days]
            for metric_id in metric_ids:
                if metric_id == 'rx_level_med':
                    result.series.append(Series(metric_id, [r[0] if r else None for r in rows],
                                                entity_id=str(port_id), vmin=[r[1] if r else None for r in rows],
                                                vmax=[r[2] if r else None for r in rows]))
                else:
                    result.series.append(Series(metric_id, [r[3] if r else None for r in rows],
                                                entity_id=str(port_id)))

    def _ran_check(self, start, end):
        """ fnc(bucket start, bucket end) -> True (PoPT ran in it), False (it was off), None (unknown: before the
        run time was recorded) from StatUptime (written by the PortStat-Writer); None without that support """
        mh = self._get_mh()
        db = getattr(getattr(mh, 'port_statistic', None), '_db', None)
        runs_of = getattr(db, 'stat_uptime_list', None)
        if not callable(runs_of):
            return None
        try:
            earlier = runs_of(until=datetime.fromtimestamp(start))
            runs = [(_row_dt(a).timestamp(), _row_dt(b).timestamp() + RUN_SLACK_S)
                    for a, b in (runs_of(since=datetime.fromtimestamp(start), until=datetime.fromtimestamp(end))
                                 or ())]
        except Exception:
            log_source_error(self.id, 'run time')
            return None
        known_from = start if earlier else (min(a for a, _ in runs) if runs else None)
        if known_from is None:
            return None

        def ran(b_start, b_end):
            if b_end <= known_from:
                return None
            return any(a < b_end and b > b_start for a, b in runs)
        return ran

    @staticmethod
    def _value(metric_id, acc, bucket, res, baud):
        if not acc:
            return None
        if metric_id in _COUNTERS:
            return float(acc.get(_COUNTERS[metric_id], 0))
        if metric_id == 'busy_pct':
            # the repeated October hour: both passes share the first bucket (local time texts) -> its minutes count
            capacity = baud / 8.0 * max(bucket_seconds(bucket, res), acc.get('_minutes', 0) * 60.0)
            return min(100.0, round(acc.get('DATA_W_HEADER', 0) / capacity * 100.0, 3)) if capacity else None
        if metric_id == 'rej_ratio':
            n_i = acc.get('n_I', 0)
            return round(acc.get('n_REJ', 0) / n_i * 100.0, 3) if n_i else None
        return None

    def _agg(self, port_id, start, end, resolution) -> dict:
        """ _bucket_rows of a port and period, kept AGG_MAX_AGE s: a view sends 4-5 requests over the same
        period (series, tables, totals) and each read every minute row again - 20 ports x 30 days did not finish
        within 10 minutes on a Pi. The totals are kept per resolution: rolled-up day rows only count at 'day'.
        Callers only read the result. """
        key = (int(port_id), start, end, resolution)
        now = time.monotonic()
        with self._agg_lock:
            for cache in (self._agg_cache, self._tot_cache):
                for old in [k for k, (ts, _v) in cache.items() if now - ts > AGG_MAX_AGE]:
                    del cache[old]
            hit = self._agg_cache.get(key)
            if hit is not None:
                return hit[1]
        agg = self._bucket_rows(port_id, start, end, resolution)
        tot = None
        if resolution == 'day':         # only _totals reads them (the minute/hour sums cost the hub thread ~1 s at x20)
            tot = {'_minutes': 0}
            for acc in agg.values():
                for name, val in acc.items():
                    tot[name] = tot.get(name, 0) + val
        with self._agg_lock:
            if tot is not None:
                self._tot_cache[key] = (now, tot)
            cached = sum(len(v) for _ts, v in self._agg_cache.values())
            if cached + len(agg) <= AGG_CACHE_BUCKETS:
                self._agg_cache[key] = (now, agg)
        return agg

    def _totals(self, port_id, start, end):
        key = (int(port_id), start, end, 'day')
        with self._agg_lock:
            hit = self._tot_cache.get(key)
            if hit is not None and time.monotonic() - hit[0] <= AGG_MAX_AGE:
                return dict(hit[1])
        agg = self._agg(port_id, start, end, 'day')
        with self._agg_lock:
            hit = self._tot_cache.get(key)
        if hit is not None:
            return dict(hit[1])
        tot = {'_minutes': 0}           # dropped meanwhile: sum the sums again
        for acc in agg.values():
            for name, val in acc.items():
                tot[name] = tot.get(name, 0) + val
        return tot

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id == 'types':
            tot = {}
            for port_id in self._port_ids(entity_ids):
                for key, val in self._totals(port_id, start, end).items():
                    tot[key] = tot.get(key, 0) + val
            all_frames = tot.get('N_pack', 0)
            rows = []
            for ft in FRAME_TYPES:
                cnt, byt = tot.get(f'n_{ft}', 0), tot.get(ft, 0)
                rows.append([ft, cnt, byt, round(cnt / all_frames * 100.0, 2) if all_frames else 0.0,
                             round(byt / cnt, 1) if cnt else 0.0])
            other = all_frames - sum(r[1] for r in rows)
            if other > 0:               # WEB-76: frames of no known type - a labelled row, not '?'
                rows.append([ROW_REST, other, None, round(other / all_frames * 100.0, 2), None])
            rows.sort(key=lambda r: -r[1])
            if not all_frames:
                return Table('types', rows[:limit])
            # WEB-76: labelled; counts and bytes only as the real sums of the columns (a rest row has no bytes:
            # empty) - the frame counter N_pack of the database may differ from the sum of the type counters
            byt = None if other > 0 else sum(r[2] for r in rows)
            count = sum(r[1] for r in rows)
            share = 100.0 if count == all_frames else None         # counters that disagree: no false 100 %
            return Table('types', rows[:limit], total=['Total', count, byt, share, None])
        if table_id == 'ports':
            rows = []
            total = ['Total', 0, 0, 0, 0, 0, 0, None]
            names = {e.id: e.label for e in self.entities('port')}
            seconds = max(1.0, end - start)
            for port_id in self._port_ids(entity_ids):
                tot = self._totals(port_id, start, end)
                if not tot.get('N_pack'):
                    continue
                header = tot.get('DATA_W_HEADER', 0) - tot.get('DATA', 0)
                busy = round(tot.get('DATA_W_HEADER', 0) / (self._baud(port_id) / 8.0 * seconds) * 100.0, 3)
                row = [names.get(str(port_id), str(port_id)), tot.get('N_pack', 0), tot.get('n_I', 0),
                       tot.get('n_UI', 0), tot.get('DATA', 0), header, tot.get('n_REJ', 0), min(100.0, busy)]
                rows.append(row)
                for idx in range(1, 7):
                    total[idx] += row[idx]
            return Table('ports', rows[:limit], total=total if rows else None)     # WEB-76: none on no data
        if table_id == 'port_kinds':
            return self._port_kinds(start, end)
        if table_id == 'port_tx':
            return self._port_tx(start, end, entity_ids, limit)
        return None

    def _port_tx(self, start, end, entity_ids, limit) -> Table:
        """ one row per configured radio port: TX frames, bytes and % of the channel; all None without TX support
        in the database, tx_pct None when TX of the port was not recorded before the range """
        tx = self._tx_sums(start, end)
        names = {e.id: e.label for e in self.entities('port')}
        seconds = max(1.0, end - start)
        rows = []
        for port_id in self._port_ids(entity_ids):
            if self.port_kind(port_id) != KIND_RADIO:
                continue
            frames = byt = None
            if tx is not None:
                byt, frames = tx[0].get(port_id, (0, 0))
            rows.append([names.get(str(port_id), str(port_id)), frames, byt, self._tx_pct(tx, port_id, seconds)])
        return Table('port_tx', rows[:limit])

    def _tx_sums(self, start, end):
        """ ({port_id: (tx_bytes, tx_frames)} in the range, {port_id: True if TX was recorded before start})
        from the database (PortStatTx and the hour/day tables, DEV-DB S2c); None without that support """
        mh = self._get_mh()
        db = getattr(getattr(mh, 'port_statistic', None), '_db', None)
        sums = getattr(db, 'stat_tx_sums', None)
        if not callable(sums):
            return None
        try:
            inside = sums(datetime.fromtimestamp(start), datetime.fromtimestamp(end)) or {}
            before = sums(datetime(2000, 1, 1), datetime.fromtimestamp(start)) or {}
        except Exception:
            log_source_error(self.id, 'TX sums')
            return None
        return ({int(p): (int((v or {}).get('tx_bytes', 0) or 0), int((v or {}).get('tx_frames', 0) or 0))
                 for p, v in inside.items()},
                {int(p): True for p in before})

    def _tx_pct(self, tx, port_id, seconds):
        """ TX % of the channel for a radio port; None for IP ports, without TX support, or when no TX of the
        port was recorded before the range (recording started later: 'no data', not 0) """
        if tx is None or self.port_kind(port_id) != KIND_RADIO:
            return None
        inside, before = tx
        if not before.get(int(port_id)):
            return None
        pct = inside.get(int(port_id), (0, 0))[0] / (self._baud(port_id) / 8.0 * seconds) * 100.0
        return min(100.0, round(pct, 3))

    def port_kind(self, port_id) -> str:
        """ 'radio' or 'ip': the port switch parm_port_kind, 'auto' by the port type (cfg/port_kind.py, PRIO 43);
        'ip' also for unknown types and ports """
        cfg = (self._get_port_cfgs() or {}).get(int(port_id), {}) or {}
        return _cfg_port_kind(cfg)

    def _port_kinds(self, start, end) -> Table:
        """ rows radio / ip: configured ports, frames, connects in/out, stations heard (None when the MH cannot
        answer for the range, see _conn_kpis); total row = all ports """
        kinds = (KIND_RADIO, KIND_IP)
        sums = {k: [0, 0, None, None, None] for k in kinds}       # ports, frames, in, out, heard
        port_ids = {int(p) for p in (self._get_ports() or {})}
        for port_id in port_ids:
            row = sums[self.port_kind(port_id)]
            row[0] += 1
            row[1] += self._totals(port_id, start, end).get('N_pack', 0)
        mh = self._get_mh()
        entries = self._conn_entries(mh, start, end)
        if entries is not None:
            for k in kinds:
                sums[k][2] = sums[k][3] = 0
            for ent in entries:
                kind = KIND_IP if ent.get('port_id') is None else self.port_kind(ent['port_id'])
                sums[kind][2 if ent.get('conn_incoming') else 3] += 1
        heard = self._heard_by_port(mh, start, end)
        if heard is not None:
            calls = {k: set() for k in kinds}
            for port_id, port_calls in heard.items():
                calls[self.port_kind(port_id)].update(port_calls)
            for k in kinds:
                sums[k][4] = len(calls[k])
        rows = [['stat_kind_' + k] + sums[k] for k in kinds]
        total = ['Total']                           # WEB-76: labelled (was an empty first cell)
        for idx in range(5):
            vals = [sums[k][idx] for k in kinds]
            total.append(None if any(v is None for v in vals) else sum(vals))
        if heard is not None:                       # one station on a radio and an IP port counts once
            total[5] = len(set().union(*heard.values())) if heard else 0
        return Table('port_kinds', rows, total=total)

    def _conn_entries(self, mh, start, end):
        """ connect entries (no disconnect, no converse link) of the range, None without the MH method """
        if not hasattr(mh, 'get_conn_hist_range'):
            return None
        try:
            entries = mh.get_conn_hist_range(datetime.fromtimestamp(start), datetime.fromtimestamp(end))
        except Exception:
            log_source_error(self.id, 'connect history')
            return None
        if entries is None:
            return None
        return [e for e in entries if not e.get('disco') and not e.get('inter_connect')]

    def _heard_past_days(self, mh, start, end):
        """ {port_id: calls} of a range of whole local days that has ended (also asked just after midnight,
        within NOW_SLACK_S), None if not such a range or the MH cannot answer """
        if end > self._clock() or not hasattr(mh, 'heard_calls_in_days'):
            return None
        return mh.heard_calls_in_days(datetime.fromtimestamp(start), datetime.fromtimestamp(end))

    def _heard_by_port(self, mh, start, end):
        """ {port_id: calls heard in the range}: up to now from the last heard time; a past range of whole local
        days (e.g. last calendar month) from the MH day masks (H2). None when the MH cannot answer. """
        try:
            past = self._heard_past_days(mh, start, end)
            if past is not None or end < self._clock() - NOW_SLACK_S:
                return past
            if not hasattr(mh, 'heard_calls_by_port'):
                return None
            return mh.heard_calls_by_port(datetime.fromtimestamp(start))
        except Exception:
            log_source_error(self.id, 'MH heard calls')
            return None

    def kpis(self, start, end):
        frames = byt = 0
        active = 0
        for port_id in self._port_ids(None):
            tot = self._totals(port_id, start, end)
            frames += tot.get('N_pack', 0)
            byt += tot.get('DATA_W_HEADER', 0)
            active += 1 if tot.get('N_pack') else 0
        return [
            Kpi('frames', 'stat_k_frames', float(frames), 'count', cli_label='Frames'),
            Kpi('bytes', 'stat_k_bytes', float(byt), 'bytes', cli_label='Bytes'),
            Kpi('active_ports', 'stat_k_active_ports', float(active), 'count', cli_label='Ports'),
        ] + self._conn_kpis(start, end)

    def _conn_kpis(self, start, end) -> list:
        """ Public counts only (PLAN-HEADLESS-11, KOORDINATION 21.12.): connects in/out from the connection
        history (exact for any range); stations heard from the MH list: up to now (NOW_SLACK_S) from the last
        heard time, for a past range of whole local days (calendar month, H2) from the MH day masks; left out
        when the MH cannot answer (other past ranges, before the day masks started). """
        mh = self._get_mh()
        out = []
        conns = self._conn_entries(mh, start, end)
        if conns is not None:
            n_in = sum(1 for e in conns if e.get('conn_incoming'))
            out += [Kpi('connects_in', 'stat_k_connects_in', float(n_in), 'count', cli_label='Conn in'),
                    Kpi('connects_out', 'stat_k_connects_out', float(len(conns) - n_in), 'count',
                        cli_label='Conn out')]
        heard = None
        try:
            by_port = self._heard_past_days(mh, start, end)     # past whole days (H2), None if not such
        except Exception:
            log_source_error(self.id, 'MH heard calls')
            by_port = None
        if by_port is not None:
            heard = len(set().union(*by_port.values())) if by_port else 0
        elif end >= self._clock() - NOW_SLACK_S and hasattr(mh, 'heard_calls_since'):
            try:
                heard = len(mh.heard_calls_since(datetime.fromtimestamp(start)))
            except Exception:
                log_source_error(self.id, 'MH heard calls')
        if heard is not None:
            out.append(Kpi('stations_heard', 'stat_k_stations_heard', float(heard), 'count', cli_label='Heard'))
        return out

    def snapshot(self):
        mh = self._get_mh()
        if mh is None:
            return None
        counters = mh.get_port_byte_counters() or {}
        ports = {}
        kpis = []
        for port_id in self._port_ids(None):
            baud = self._baud(port_id)
            load = mh.get_bandwidth(port_id, baud) or []
            rx_b, tx_b, rx_f, tx_f = counters.get(port_id, (0, 0, 0, 0))
            ports[str(port_id)] = {
                'rx_bytes': rx_b, 'tx_bytes': tx_b, 'rx_frames': rx_f, 'tx_frames': tx_f,
                'busy_pct_10min': round(sum(load) / len(load), 2) if load else 0.0,
                'busy_pct_peak_10s': round(max(load), 2) if load else 0.0,
                'busy_basis': 'rx',
                'baud': baud,
            }
        if ports:
            kpis.append(Kpi('busy_max', 'stat_k_busy_max',
                            max(p['busy_pct_10min'] for p in ports.values()), 'percent', cli_label='Load%'))
        return Snapshot(ts=self._clock(), kpis=kpis, state={'ports': ports})


def make(popt_core):
    if popt_core is None:
        return None
    return PortStatProvider(get_mh=lambda: popt_core.get_MH,
                            get_ports=lambda: dict(popt_core.port_manager.ax25_ports))
