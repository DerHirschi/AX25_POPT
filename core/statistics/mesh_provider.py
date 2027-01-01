"""
    PoPT - statistics provider 'meshtastic': messages and nodes of the mesh ports (Meshtastic, MeshCore).

    Only from counters the mesh ports already keep (ax25/ax25_ports/ax25Port_Mesh.MeshPortBase):
      port.mesh_status()   counters since start (rx_ax25, rx_text, tx_ax25, tx_dropped, tx_refused_*, ...),
                           state, backend, nodes (count)
      port.mesh_nodes()    [{call, node, hops, seen}] newest first (runtime only)
      port.mesh_hourly     optional core.statistics.hourly.HourlyCounters, fed by the port where it counts
                           (add(<counter>), seen('nodes', call)); without it: no history, state now only
    Sysop area (public = False): the node table shows calls and node ids.
    Hub thread only. Spec: doc/specs/statistics_provider.txt
"""
import time
from datetime import datetime

from core.statistics.periods import bucket_of, bucket_starts
from core.statistics.provider import StatProvider
from core.statistics.types import (ColumnDef, Entity, Kpi, MetricDef, PanelDef, Series, SeriesSet, Snapshot, Table,
                                   TableDef, ViewDef)

NOW_SLACK_S = 120.0
COUNTERS = ('rx_text', 'rx_ax25', 'tx_ax25', 'tx_dropped')         # hourly series (counter)
REFUSED = ('tx_refused_conn', 'tx_refused_digi', 'tx_too_long', 'tx_blocked_pid')


class MeshStatProvider(StatProvider):
    id = 'meshtastic'
    title_key = 'stat_area_mesh'
    order = 45
    public = False

    def __init__(self, get_ports, clock=time.time):
        """ get_ports() -> {port_id: port}; mesh ports are those with mesh_status() """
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
            if not callable(getattr(port, 'mesh_status', None)):
                continue
            if entity_ids and str(pid) not in entity_ids:
                continue
            out[pid] = port
        return out

    @staticmethod
    def _ring(port):
        ring = getattr(port, 'mesh_hourly', None)
        return ring if callable(getattr(ring, 'hours', None)) else None

    @staticmethod
    def _status(port) -> dict:
        try:
            return dict(port.mesh_status() or {})
        except Exception:
            return {}

    def _is_now(self, end) -> bool:
        return not end or end >= self._clock() - NOW_SLACK_S

    @staticmethod
    def _label(pid, port) -> str:
        name = str(getattr(port, 'portname', '') or '').strip()
        return f'{pid} {name}' if name else str(pid)

    # ---------------------------------------------------------------- description
    def available(self):
        if not self._ports():
            return False, 'stat_no_mesh'
        return True, ''

    def metrics(self):
        return [
            MetricDef('rx_text', 'stat_m_mesh_rx_text', 'count', 'counter', 'port', ['hour', 'day'],
                      cli_label='Text RX'),
            MetricDef('rx_ax25', 'stat_m_mesh_rx_ax25', 'count', 'counter', 'port', ['hour', 'day'],
                      cli_label='AX.25 RX'),
            MetricDef('tx_ax25', 'stat_m_mesh_tx_ax25', 'count', 'counter', 'port', ['hour', 'day'],
                      cli_label='AX.25 TX'),
            MetricDef('tx_dropped', 'stat_m_mesh_tx_dropped', 'count', 'counter', 'port', ['hour', 'day'],
                      cli_label='TX dropped'),
            # distinct nodes heard in the hour; a day shows its busiest hour (no distinct count over hours)
            MetricDef('nodes', 'stat_m_mesh_nodes', 'count', 'peak', 'port', ['hour', 'day'], cli_label='Nodes'),
        ]

    def tables(self):
        return [
            TableDef('ports', 'stat_t_mesh_ports', [
                ColumnDef('port', 'stat_c_mesh_port', 'text', cli_label='Port'),
                ColumnDef('backend', 'stat_c_mesh_backend', 'text', cli_label='Backend'),
                ColumnDef('state', 'stat_c_mesh_state', 'text', cli_label='State'),
                ColumnDef('nodes', 'stat_c_mesh_nodes', 'count', cli_label='Nodes'),
                ColumnDef('rx_text', 'stat_c_mesh_rx_text', 'count', cli_label='Text RX'),
                ColumnDef('rx_ax25', 'stat_c_mesh_rx_ax25', 'count', cli_label='AX.25 RX'),
                ColumnDef('tx_ax25', 'stat_c_mesh_tx_ax25', 'count', cli_label='AX.25 TX'),
                ColumnDef('tx_dropped', 'stat_c_mesh_tx_dropped', 'count', cli_label='Dropped'),
                ColumnDef('refused', 'stat_c_mesh_refused', 'count', cli_label='Refused'),
            ], default_sort='rx_text', entity_type='port'),
            TableDef('nodes', 'stat_t_mesh_nodes', [
                ColumnDef('call', 'stat_c_mesh_call', 'text', cli_label='Call'),
                ColumnDef('node', 'stat_c_mesh_node', 'text', cli_label='Node'),
                ColumnDef('hops', 'stat_c_mesh_hops', 'count', cli_label='Hops'),
                ColumnDef('last', 'stat_c_mesh_last', 's', cli_label='Last s'),
                ColumnDef('port', 'stat_c_mesh_port', 'text', cli_label='Port'),
            ], default_sort='last', entity_type='port'),
        ]

    def views(self):
        return [
            ViewDef('traffic', 'stat_v_mesh_traffic', [
                PanelDef('kpi', ['ports', 'nodes_now', 'rx_text']),
                PanelDef('bar', ['rx_text'], {'by_entity': True}),
                PanelDef('timeseries', ['nodes'], {'by_entity': True}),
                PanelDef('timeseries', ['rx_ax25', 'tx_ax25', 'tx_dropped']),
                PanelDef('table', ['ports']),
            ]),
            ViewDef('nodes', 'stat_v_mesh_nodes', [
                PanelDef('timeseries', ['nodes'], {'by_entity': True}),
                PanelDef('table', ['nodes']),
            ]),
        ]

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
        wanted = [m for m in query.metric_ids if m in COUNTERS or m == 'nodes']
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
                    if m == 'nodes':
                        values[m][idx] = v if cur is None else max(cur, v)
                    else:
                        values[m][idx] = v if cur is None else cur + v
            out += [Series(m, values[m], str(pid)) for m in wanted]
        if not any_ring:
            return None
        return SeriesSet(res, buckets, out, source='mesh ports (memory, since start)')

    # ---------------------------------------------------------------- tables
    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if not self._is_now(end):
            return None                     # counters since start / node table now: no past periods
        ports = self._ports(entity_ids)
        if table_id == 'ports':
            rows = []
            for pid, port in ports.items():
                st = self._status(port)
                rows.append([self._label(pid, port), str(st.get('backend') or ''), str(st.get('state') or ''),
                             int(st.get('nodes') or 0)] + [int(st.get(k) or 0) for k in COUNTERS] +
                            [sum(int(st.get(k) or 0) for k in REFUSED)])
            # WEB-76 (user): no total row - the KPI boxes of the view show the same sums (nodes_now,
            # rx_text); the node column counts the distinct nodes of one port - added up over ports it double counts
            return Table('ports', rows[:limit])
        if table_id == 'nodes':
            now = self._clock()
            rows = []
            for pid, port in ports.items():
                try:
                    nodes = port.mesh_nodes() or []
                except Exception:
                    nodes = []
                for n in nodes:
                    seen = n.get('seen')
                    rows.append([str(n.get('call') or ''), str(n.get('node') or ''), n.get('hops'),
                                 None if seen is None else round(max(now - float(seen), 0.0), 1),
                                 self._label(pid, port)])
            rows.sort(key=lambda r: float('inf') if r[3] is None else r[3])
            return Table('nodes', rows[:limit], total=[f'Total {len(rows)}', '', None, None, ''] if rows else None)
        return None

    # ---------------------------------------------------------------- KPIs / snapshot
    def kpis(self, start, end):
        ports = self._ports()
        if not ports:
            return []
        out = [Kpi('ports', 'stat_k_mesh_ports', float(len(ports)), 'count', cli_label='Ports')]
        if self._is_now(end):
            out.append(Kpi('nodes_now', 'stat_k_mesh_nodes', float(sum(int(self._status(p).get('nodes') or 0)
                                                                         for p in ports.values())),
                           'count', cli_label='Nodes'))
        rings = [self._ring(p) for p in ports.values()]
        if any(r is not None for r in rings):
            out.append(Kpi('rx_text', 'stat_k_mesh_rx_text',
                           float(sum(r.total('rx_text', start, end) for r in rings if r is not None)), 'count',
                           cli_label='Text RX'))
        elif self._is_now(end):              # no ring: since start
            out.append(Kpi('rx_text', 'stat_k_mesh_rx_text_start',
                           float(sum(int(self._status(p).get('rx_text') or 0) for p in ports.values())), 'count',
                           cli_label='Text RX'))
        return out

    def snapshot(self):
        ports = self._ports()
        if not ports:
            return None
        state = {}
        for pid, port in ports.items():
            st = self._status(port)
            state[str(pid)] = {'backend': str(st.get('backend') or ''), 'state': str(st.get('state') or ''),
                               'nodes': int(st.get('nodes') or 0),
                               **{k: int(st.get(k) or 0) for k in COUNTERS + REFUSED}}
        return Snapshot(ts=self._clock(), kpis=[], state={'meshtastic': state})


def make(popt_core):
    if popt_core is None:
        return None
    pm = getattr(popt_core, 'port_manager', None)
    if pm is None:
        return None
    return MeshStatProvider(get_ports=lambda: dict(getattr(pm, 'ax25_ports', {}) or {}))
