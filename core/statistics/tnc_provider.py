"""
    PoPT - statistics provider 'tnc_emu': clients, channels and frames of the TNC2 emulator ports.

    Only from what the TNC2-EMU port (ax25/ax25_ports/ax25Port_TNC2EMU.TNC2EMUPort, DEV-TNC) already keeps,
    read without calls into the session (attributes only, every one optional):
      port.port_kind == 'TNC2-EMU'
      port.transport   .kind ('tcp'/'pty'/'serial'/'local'), .connected, .rx_bytes, .tx_bytes,
                       .refused / .http_refused (TCP only)
      port.session     .mode ('terminal'/'host'/'kiss'), .channel_count, .table.active_count()
      port.kiss        .frames_in, .frames_out (KISS mode)
      port.bridge_dropped, port.device_is_running
      port.emu_hourly  optional core.statistics.hourly.HourlyCounters fed by the port (patch to DEV-TNC):
                       add('clients'), add('bytes_rx'/'bytes_tx', n), add('frames_in'/'frames_out'),
                       add('dropped'), seen('channels', n); without it: state now only
    Nothing of the client (no address, no call): counts only.
    Hub thread only. Spec: doc/specs/statistics_provider.txt
"""
import time
from datetime import datetime

from core.statistics.periods import bucket_of, bucket_starts
from core.statistics.provider import StatProvider
from core.statistics.types import (ColumnDef, Entity, Kpi, MetricDef, PanelDef, Series, SeriesSet, Snapshot, Table,
                                   TableDef, ViewDef)

NOW_SLACK_S = 120.0
PORT_KIND = 'TNC2-EMU'
COUNTERS = ('clients', 'bytes_rx', 'bytes_tx', 'frames_in', 'frames_out', 'dropped')     # hourly, summed
STATUS_KEYS = ('rx_bytes', 'tx_bytes', 'frames_in', 'frames_out', 'dropped', 'refused')


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def emu_status(port) -> dict:
    """ state and counters since start of one TNC2-EMU port, from its attributes; never raises """
    out = {'running': bool(getattr(port, 'device_is_running', False)), 'transport': '', 'client': False,
           'mode': '', 'channels': 0, 'active': 0}
    tr = getattr(port, 'transport', None)
    if tr is not None:
        out['transport'] = str(getattr(tr, 'kind', '') or '')
        out['client'] = bool(getattr(tr, 'connected', False))
        out['rx_bytes'] = _int(getattr(tr, 'rx_bytes', 0))
        out['tx_bytes'] = _int(getattr(tr, 'tx_bytes', 0))
        out['refused'] = _int(getattr(tr, 'refused', 0)) + _int(getattr(tr, 'http_refused', 0))
    ses = getattr(port, 'session', None)
    if ses is not None:
        out['mode'] = str(getattr(ses, 'mode', '') or '')
        out['channels'] = _int(getattr(ses, 'channel_count', 0))
        try:
            out['active'] = _int(ses.table.active_count())
        except Exception:
            pass
    kiss = getattr(port, 'kiss', None)
    out['frames_in'] = _int(getattr(kiss, 'frames_in', 0))
    out['frames_out'] = _int(getattr(kiss, 'frames_out', 0))
    out['dropped'] = _int(getattr(port, 'bridge_dropped', 0))
    for key in STATUS_KEYS:
        out.setdefault(key, 0)
    return out


class TncEmuStatProvider(StatProvider):
    id = 'tnc_emu'
    title_key = 'stat_area_tnc'
    order = 48
    public = True                   # counts only, no client address

    def __init__(self, get_ports, clock=time.time):
        """ get_ports() -> {port_id: port}; TNC2-EMU ports are those with port_kind 'TNC2-EMU' """
        self._get_ports = get_ports
        self._clock = clock

    # ---------------------------------------------------------------- sources
    def _ports(self, entity_ids=None) -> dict:
        try:
            ports = dict(self._get_ports() or {})
        except Exception:
            return {}
        out = {}
        for pid, port in sorted(ports.items()):
            if getattr(port, 'port_kind', '') != PORT_KIND:
                continue
            if entity_ids and str(pid) not in entity_ids:
                continue
            out[pid] = port
        return out

    @staticmethod
    def _ring(port):
        ring = getattr(port, 'emu_hourly', None)
        return ring if callable(getattr(ring, 'hours', None)) else None

    def _is_now(self, end) -> bool:
        return not end or end >= self._clock() - NOW_SLACK_S

    @staticmethod
    def _label(pid, port) -> str:
        name = str(getattr(port, 'portname', '') or '').strip()
        return f'{pid} {name}' if name else str(pid)

    # ---------------------------------------------------------------- description
    def available(self):
        if not self._ports():
            return False, 'stat_no_tnc'
        return True, ''

    def metrics(self):
        res = ['hour', 'day']
        return [
            MetricDef('clients', 'stat_m_tnc_clients', 'count', 'counter', 'port', res, cli_label='Clients'),
            # channels in use within the hour (distinct); a day shows its busiest hour
            MetricDef('channels', 'stat_m_tnc_channels', 'count', 'peak', 'port', res, cli_label='Channels'),
            MetricDef('frames_in', 'stat_m_tnc_frames_in', 'count', 'counter', 'port', res, cli_label='Frames in'),
            MetricDef('frames_out', 'stat_m_tnc_frames_out', 'count', 'counter', 'port', res,
                      cli_label='Frames out'),
            MetricDef('dropped', 'stat_m_tnc_dropped', 'count', 'counter', 'port', res, cli_label='Dropped'),
            MetricDef('bytes_rx', 'stat_m_tnc_bytes_rx', 'bytes', 'counter', 'port', res, cli_label='Bytes in'),
            MetricDef('bytes_tx', 'stat_m_tnc_bytes_tx', 'bytes', 'counter', 'port', res, cli_label='Bytes out'),
        ]

    def tables(self):
        return [
            TableDef('ports', 'stat_t_tnc_ports', [
                ColumnDef('port', 'stat_c_tnc_port', 'text', cli_label='Port'),
                ColumnDef('transport', 'stat_c_tnc_transport', 'text', cli_label='Via'),
                ColumnDef('client', 'stat_c_tnc_client', 'key', cli_label='Client'),
                ColumnDef('mode', 'stat_c_tnc_mode', 'text', cli_label='Mode'),
                ColumnDef('channels', 'stat_c_tnc_channels', 'text', cli_label='Ch'),
                ColumnDef('frames_in', 'stat_c_tnc_frames_in', 'count', cli_label='Fr in'),
                ColumnDef('frames_out', 'stat_c_tnc_frames_out', 'count', cli_label='Fr out'),
                ColumnDef('dropped', 'stat_c_tnc_dropped', 'count', cli_label='Dropped'),
                ColumnDef('rx_bytes', 'stat_c_tnc_bytes_rx', 'bytes', cli_label='Bytes in'),
                ColumnDef('tx_bytes', 'stat_c_tnc_bytes_tx', 'bytes', cli_label='Bytes out'),
                ColumnDef('refused', 'stat_c_tnc_refused', 'count', cli_label='Refused'),
            ], default_sort='frames_in', entity_type='port'),
        ]

    def views(self):
        panels = [
            PanelDef('kpi', ['ports', 'clients_now', 'channels_now', 'frames']),
            PanelDef('bar', ['clients'], {'by_entity': True}),
            PanelDef('timeseries', ['channels'], {'by_entity': True}),
            PanelDef('timeseries', ['frames_in', 'frames_out', 'dropped']),
            PanelDef('timeseries', ['bytes_rx', 'bytes_tx']),
            PanelDef('table', ['ports']),
        ]
        if not any(self._ring(port) is not None for port in self._ports().values()):
            # no port feeds emu_hourly yet (CLEANUP>STATISTIK-11): no history charts that stay empty
            panels = [p for p in panels if p.type != 'timeseries']
        return [ViewDef('overview', 'stat_v_tnc_overview', panels)]

    def entities(self, entity_type='port', start=0.0, end=0.0):
        if entity_type != 'port':
            return []
        return [Entity(str(pid), self._label(pid, port)) for pid, port in self._ports().items()]

    def coverage(self) -> dict:
        oldest = None
        for port in self._ports().values():
            ring = self._ring(port)
            hours = ring.hours() if ring is not None else []
            if hours and (oldest is None or hours[0][0] < oldest):
                oldest = hours[0][0]
        if oldest is None:
            return {}
        return {'minute': self._clock(), 'hour': oldest, 'day': oldest}     # no minutes: 'auto' takes hours

    # ---------------------------------------------------------------- series
    def series(self, query):
        res = 'hour' if query.resolution == 'minute' else query.resolution
        buckets = bucket_starts(query.start, query.end, res)
        index = {b: i for i, b in enumerate(buckets)}
        wanted = [m for m in query.metric_ids if m in COUNTERS or m == 'channels']
        out = []
        any_ring = False
        for pid, port in self._ports(query.entity_ids).items():
            ring = self._ring(port)
            if ring is None:
                continue
            any_ring = True
            values = {m: [None] * len(buckets) for m in wanted}
            for hour, counts in ring.hours(query.start, query.end):
                idx = index.get(bucket_of(datetime.fromtimestamp(hour), res))
                if idx is None:
                    continue
                for m in wanted:
                    v = float(counts.get(m, 0))
                    cur = values[m][idx]
                    if m == 'channels':
                        values[m][idx] = v if cur is None else max(cur, v)
                    else:
                        values[m][idx] = v if cur is None else cur + v
            out += [Series(m, values[m], str(pid)) for m in wanted]
        if not any_ring:
            return None
        return SeriesSet(res, buckets, out, source='TNC2-EMU ports (memory, since start)')

    # ---------------------------------------------------------------- tables / KPIs
    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id != 'ports' or not self._is_now(end):
            return None                     # counters since start: no past periods
        rows = []
        for pid, port in self._ports(entity_ids).items():
            st = emu_status(port)
            client = 'stat_tnc_client_yes' if st['client'] else 'stat_tnc_client_no'
            if not st['running']:
                client = 'stat_tnc_not_running'
            rows.append([self._label(pid, port), st['transport'], client, st['mode'],
                         f"{st['active']}/{st['channels']}"] + [st[k] for k in STATUS_KEYS[2:5]] +
                        [st['rx_bytes'], st['tx_bytes'], st['refused']])
        total = (['Total', '', '', '', ''] + [sum(r[i] for r in rows) for i in range(5, 11)]
                 if len(rows) > 1 else None)
        return Table('ports', rows[:limit], total=total)

    def kpis(self, start, end):
        ports = self._ports()
        if not ports:
            return []
        out = [Kpi('ports', 'stat_k_tnc_ports', float(len(ports)), 'count', cli_label='Ports')]
        states = [emu_status(p) for p in ports.values()]
        if self._is_now(end):
            out.append(Kpi('clients_now', 'stat_k_tnc_clients', float(sum(1 for s in states if s['client'])),
                           'count', cli_label='Clients'))
            out.append(Kpi('channels_now', 'stat_k_tnc_channels', float(sum(s['active'] for s in states)),
                           'count', cli_label='Channels'))
        rings = [self._ring(p) for p in ports.values()]
        if any(r is not None for r in rings):
            n = sum(r.total('frames_in', start, end) + r.total('frames_out', start, end) for r in rings
                    if r is not None)
            out.append(Kpi('frames', 'stat_k_tnc_frames', float(n), 'count', cli_label='Frames'))
        elif self._is_now(end):              # no ring: since start
            out.append(Kpi('frames', 'stat_k_tnc_frames_start',
                           float(sum(s['frames_in'] + s['frames_out'] for s in states)), 'count',
                           cli_label='Frames'))
        return out

    def snapshot(self):
        ports = self._ports()
        if not ports:
            return None
        return Snapshot(ts=self._clock(), kpis=[],
                        state={'tnc_emu': {str(pid): emu_status(p) for pid, p in ports.items()}})


def make(popt_core):
    if popt_core is None:
        return None
    pm = getattr(popt_core, 'port_manager', None)
    if pm is None:
        return None
    return TncEmuStatProvider(get_ports=lambda: dict(getattr(pm, 'ax25_ports', {}) or {}))
