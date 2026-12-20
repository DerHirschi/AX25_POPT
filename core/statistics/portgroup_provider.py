"""
    PoPT - statistics provider 'portgroup': who is heard on which member port of a port group (D3).

    State NOW only (the group keeps its counters since start / the last reset, its station table 24 h):
    port_manager.get_port_groups() -> {primary port id: PortGroup}, read via
      group.snapshot()      name, primary, tx_mode, members [{port, rx, first, dup, echo, tx, only_here, rx_only}]
      group.station_rows()  [{call, ports {port: frames}, first {port: n}, only_here {port: n}, last_port,
                              tx_port, tx_reason, age_s, last_s {port: age s} (optional, D3 contract)}]
    No history: tables and KPIs answer only for a period that ends now (else None / no KPIs).
    Hub thread only (the group methods take the group lock briefly).
"""
import time

from core.statistics.provider import StatProvider
from core.statistics.types import ColumnDef, Entity, Kpi, PanelDef, Snapshot, Table, TableDef, ViewDef

NOW_SLACK_S = 120.0         # a period ending this close to now counts as "now"
TX_REASONS = ('station', 'held', 'fixed', 'first_rx', 'last_rx', 'best', 'distance', 'distance_fallback',
              'recent', 'primary')     # PortGroup._tx_port reasons; text: string table stat_pg_tx_<reason>


class PortGroupStatProvider(StatProvider):
    id = 'portgroup'
    title_key = 'stat_area_portgroup'
    order = 15
    public = True

    def __init__(self, get_groups, get_ports=dict, clock=time.time):
        """ get_groups() -> {primary port id: PortGroup}, get_ports() -> {port_id: port with .portname} """
        self._get_groups = get_groups
        self._get_ports = get_ports
        self._clock = clock

    # ---------------------------------------------------------------- description
    def available(self):
        try:
            groups = self._get_groups() or {}
        except Exception:
            groups = {}
        if not groups:
            return False, 'stat_no_portgroup'
        return True, ''

    def metrics(self):
        return []

    def tables(self):
        return [
            TableDef('members', 'stat_t_pg_members', [
                ColumnDef('member', 'stat_c_pg_member', 'text', cli_label='Port'),
                ColumnDef('rx', 'stat_c_pg_rx', 'count', cli_label='RX'),
                ColumnDef('first', 'stat_c_pg_first', 'count', cli_label='First'),
                ColumnDef('dup', 'stat_c_pg_dup', 'count', cli_label='Dup'),
                ColumnDef('echo', 'stat_c_pg_echo', 'count', cli_label='Echo'),
                ColumnDef('only_here', 'stat_c_pg_only_here', 'count', cli_label='Only here'),
                ColumnDef('tx', 'stat_c_pg_tx', 'count', cli_label='TX'),
            ], default_sort='rx', entity_type='group'),
            TableDef('stations', 'stat_t_pg_stations', [
                ColumnDef('call', 'stat_c_pg_call', 'text', cli_label='Call'),
                ColumnDef('member', 'stat_c_pg_member', 'text', cli_label='Port'),
                ColumnDef('frames', 'stat_c_pg_frames', 'count', cli_label='Frames'),
                ColumnDef('first', 'stat_c_pg_first', 'count', cli_label='First'),
                ColumnDef('only_here', 'stat_c_pg_only_here', 'count', cli_label='Only here'),
                ColumnDef('last', 'stat_c_pg_last', 's', cli_label='Last s'),
                ColumnDef('tx', 'stat_c_pg_tx_via', 'key', cli_label='TX via'),
            ], default_sort='last', entity_type='station'),
            # histogram: one row per (station, member), classes = frames, first copies, only here
            TableDef('station_ports', 'stat_t_pg_station_ports', [
                ColumnDef('row', 'stat_c_pg_call', 'text', cli_label='Call/Port'),
                ColumnDef('frames', 'stat_c_pg_frames', 'count', cli_label='Frames'),
                ColumnDef('first', 'stat_c_pg_first', 'count', cli_label='First'),
                ColumnDef('only_here', 'stat_c_pg_only_here', 'count', cli_label='Only here'),
            ], default_sort='frames', entity_type='station'),
            TableDef('member_hist', 'stat_t_pg_member_hist', [
                ColumnDef('member', 'stat_c_pg_member', 'text', cli_label='Port'),
                ColumnDef('first', 'stat_c_pg_first', 'count', cli_label='First'),
                ColumnDef('dup', 'stat_c_pg_dup', 'count', cli_label='Dup'),
                ColumnDef('only_here', 'stat_c_pg_only_here', 'count', cli_label='Only here'),
            ], default_sort='first', entity_type='group'),
        ]

    def views(self):
        return [
            ViewDef('members', 'stat_v_pg_members', [
                PanelDef('kpi', ['groups', 'stations', 'only_here_pct']),
                PanelDef('histogram', ['member_hist']),
                PanelDef('table', ['members']),
            ]),
            ViewDef('stations', 'stat_v_pg_stations', [
                PanelDef('histogram', ['station_ports']),
                PanelDef('table', ['stations']),
            ]),
        ]

    # ---------------------------------------------------------------- data access
    def _groups(self) -> dict:
        try:
            return dict(self._get_groups() or {})
        except Exception:
            return {}

    def _is_now(self, end) -> bool:
        return not end or end >= self._clock() - NOW_SLACK_S

    def _port_name(self, port_id) -> str:
        try:
            port = (self._get_ports() or {}).get(port_id)
        except Exception:
            port = None
        name = str(getattr(port, 'portname', '') or '').strip()
        return f'{port_id} {name}' if name else str(port_id)

    def _group_label(self, primary, snap) -> str:
        name = str(snap.get('name') or '').strip()
        return name or self._port_name(primary)

    def _snapshots(self, entity_ids=None) -> list:
        """ [(group id, snapshot, group)] of the wanted groups, primary order """
        out = []
        for primary, group in sorted(self._groups().items()):
            gid = str(primary)
            if entity_ids and gid not in entity_ids:
                continue
            try:
                out.append((gid, group.snapshot() or {}, group))
            except Exception:
                continue
        return out

    def _station_rows(self) -> list:
        """ [(group id, row)] of all groups; a station heard by two groups appears twice """
        out = []
        for primary, group in sorted(self._groups().items()):
            try:
                rows = group.station_rows() or []
            except Exception:
                continue
            out += [(str(primary), row) for row in rows]
        return out

    def entities(self, entity_type='group', start=0.0, end=0.0):
        if entity_type == 'group':
            return [Entity(gid, self._group_label(int(gid), snap)) for gid, snap, _g in self._snapshots()]
        if entity_type == 'station':
            seen, out = set(), []
            for _gid, row in self._station_rows():          # newest first per group
                call = row.get('call') or ''
                if call and call not in seen:
                    seen.add(call)
                    out.append(Entity(call, call))
            return out
        return []

    # ---------------------------------------------------------------- tables
    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if not self._is_now(end):
            return None                     # no history: the group knows only its state now
        if table_id in ('members', 'member_hist'):
            return self._members(table_id, entity_ids, limit)
        if table_id in ('stations', 'station_ports'):
            return self._stations(table_id, entity_ids, limit)
        return None

    def _members(self, table_id, entity_ids, limit):
        rows = []
        for _gid, snap, _group in self._snapshots(entity_ids):
            for mem in snap.get('members') or []:
                port = mem.get('port')
                label = self._port_name(port) + (' (RX)' if mem.get('rx_only') else '')
                if port == snap.get('primary'):
                    label += ' *'
                if table_id == 'member_hist':
                    rows.append([label, int(mem.get('first', 0)), int(mem.get('dup', 0)),
                                 int(mem.get('only_here', 0))])
                else:
                    rows.append([label] + [int(mem.get(k, 0)) for k in ('rx', 'first', 'dup', 'echo', 'only_here',
                                                                         'tx')])
        rows = rows[:limit]
        total = ['Total'] + [sum(r[i] for r in rows) for i in range(1, len(rows[0]))] if rows else None
        return Table(table_id, rows, total=total if table_id == 'members' else None)

    def _stations(self, table_id, entity_ids, limit):
        rows = []
        for _gid, row in self._station_rows():
            call = row.get('call') or ''
            if entity_ids and call not in entity_ids:
                continue
            ports = row.get('ports') or {}
            first = row.get('first') or {}
            only = row.get('only_here') or {}
            last_s = row.get('last_s') or {}
            for port in sorted(ports, key=lambda p: -int(ports.get(p) or 0)):
                last = last_s.get(port)
                if last is None and port == row.get('last_port'):
                    last = row.get('age_s')         # without last_s: only the member heard last has a time
                member = self._port_name(port) + (' ◀' if port == row.get('last_port') else '')
                if table_id == 'station_ports':
                    rows.append([f'{call} / {port}', int(ports.get(port) or 0), int(first.get(port) or 0),
                                 int(only.get(port) or 0)])
                else:
                    tx = ''
                    if port == row.get('tx_port'):
                        reason = str(row.get('tx_reason') or '')
                        tx = f'stat_pg_tx_{reason}' if reason in TX_REASONS else reason
                    rows.append([call, member, int(ports.get(port) or 0), int(first.get(port) or 0),
                                 int(only.get(port) or 0), None if last is None else round(float(last), 1), tx])
        return Table(table_id, rows[:limit])

    # ---------------------------------------------------------------- KPIs / snapshot
    def kpis(self, start, end):
        if not self._is_now(end):
            return []
        snaps = self._snapshots()
        first = sum(int(m.get('first', 0)) for _g, s, _x in snaps for m in s.get('members') or [])
        only = sum(int(m.get('only_here', 0)) for _g, s, _x in snaps for m in s.get('members') or [])
        stations = len({row.get('call') for _g, row in self._station_rows() if row.get('call')})
        return [
            Kpi('groups', 'stat_k_pg_groups', float(len(snaps)), 'count', cli_label='Groups'),
            Kpi('stations', 'stat_k_pg_stations', float(stations), 'count', cli_label='Stations'),
            Kpi('only_here_pct', 'stat_k_pg_only_here', round(100.0 * only / first, 1) if first else 0.0,
                'percent', cli_label='Only here%'),
        ]

    def snapshot(self):
        groups = {}
        for gid, snap, _group in self._snapshots():
            groups[gid] = {
                'name': snap.get('name') or '',
                'tx_mode': snap.get('tx_mode') or '',
                'stations': int(snap.get('stations') or 0),
                'members': {str(m.get('port')): {k: int(m.get(k, 0)) for k in ('rx', 'first', 'dup', 'echo',
                                                                                 'only_here', 'tx')}
                            for m in snap.get('members') or []},
            }
        if not groups:
            return None
        return Snapshot(ts=self._clock(), kpis=self.kpis(0.0, 0.0), state={'portgroup': groups})


def make(popt_core):
    if popt_core is None:
        return None
    pm = getattr(popt_core, 'port_manager', None)
    if pm is None or not hasattr(pm, 'get_port_groups'):
        return None
    return PortGroupStatProvider(get_groups=pm.get_port_groups,
                                 get_ports=lambda: dict(getattr(pm, 'ax25_ports', {}) or {}))
