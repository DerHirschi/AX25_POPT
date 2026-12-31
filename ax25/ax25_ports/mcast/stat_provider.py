"""
    PoPT - statistics provider 'mcast': state of the AXIP MCast server (M4).

    Read only, from memory: the server keeps counters since start and its member/channel lists, no
    history is stored (series/coverage stay empty). Sysop area (public = False): the member table shows calls
    and the host plain (R83 point 6); a remote client without standing gets '***' (core/statistics/stats_ui_port).
    The system schema (DEV-GUI) reads ax25Multicast.mcast_snapshot() directly; snapshot() here carries the
    same dict in state['mcast'].

    Spec: doc/specs/statistics_provider.txt
"""
import time

from core.statistics.provider import StatProvider
from core.statistics.types import ColumnDef, Kpi, PanelDef, Snapshot, Table, TableDef, ViewDef

# the server only knows NOW: a period that ended longer ago than this gets no data (not current values),
# a comparison period therefore shows 'no data' instead of a false '= 0 %' (STATISTIK>MULTICAST-2 b)
NOW_SLACK = 120.0


class McastStatProvider(StatProvider):
    id = 'mcast'
    title_key = 'stat_area_mcast'
    order = 60
    public = False

    def __init__(self, get_server, clock=time.time):
        """ get_server() -> ax25Multicast or None """
        self._get_server = get_server
        self._clock = clock

    def _covers_now(self, end) -> bool:
        return end is None or float(end) >= self._clock() - NOW_SLACK

    def _server(self):
        server = self._get_server()
        return server if hasattr(server, 'mcast_snapshot') else None

    # ---------------------------------------------------------------- description
    def available(self):
        server = self._server()
        if server is None:
            return False, 'stat_mcast_no_server'
        if server.is_active() is not True:
            return False, 'stat_mcast_inactive'
        return True, ''

    def tables(self):
        return [
            TableDef('channels', 'stat_t_mcast_channels', [
                ColumnDef('ch_id', 'stat_c_mcast_ch', 'count', cli_label='CH'),
                ColumnDef('name', 'stat_c_mcast_name', 'text', cli_label='Name'),
                ColumnDef('members', 'stat_c_mcast_members', 'count', cli_label='Members'),
                ColumnDef('active', 'stat_c_mcast_active', 'count', cli_label='Active'),
                ColumnDef('private', 'stat_c_mcast_private', 'text', cli_label='Private'),
                ColumnDef('rx_feed', 'stat_c_mcast_rx_feed', 'text', cli_label='Own TX'),
            ], default_sort='ch_id', public=False),
            TableDef('members', 'stat_t_mcast_members', [
                ColumnDef('call', 'stat_c_mcast_call', 'text', cli_label='Call'),
                ColumnDef('ch_id', 'stat_c_mcast_ch', 'count', cli_label='CH'),
                ColumnDef('idle_s', 'stat_c_mcast_idle', 's', cli_label='Idle'),
                ColumnDef('active', 'stat_c_mcast_active', 'text', cli_label='Active'),
                ColumnDef('fixed', 'stat_c_mcast_fixed', 'text', cli_label='Fixed'),
                ColumnDef('host', 'stat_c_mcast_host', 'text', cli_label='Host'),
            ], default_sort='call', public=False),
        ]

    def views(self):
        return [
            ViewDef('overview', 'stat_v_mcast_overview', [
                PanelDef('kpi', ['members_active', 'members', 'learned']),
                PanelDef('table', ['channels']),
            ]),
            ViewDef('members', 'stat_v_mcast_members', [
                PanelDef('table', ['members']),
            ]),
        ]

    # ---------------------------------------------------------------- data (state NOW, no history)
    @staticmethod
    def _rows(method) -> list:
        rows = method()
        return rows if isinstance(rows, list) else []

    def _channel_table(self, server) -> Table:
        rows = [[r['ch_id'], r['name'], r['members'], r['active'], r['private'], r['rx_feed']]
                for r in sorted(self._rows(server.mcast_channel_rows), key=lambda r: r['ch_id'])]
        # R83 (user): no total row - the boxes above (members, active members) show the same sums
        return Table('channels', rows=rows)

    def _member_table(self, server, limit: int) -> Table:
        rows = [[r['call'], r['ch_id'], (round(r['idle_s'], 1) if r['idle_s'] is not None else None),
                 r['active'], r['fixed'], r['host']]
                for r in sorted(self._rows(server.mcast_member_rows), key=lambda r: r['call'])]
        return Table('members', rows=rows[:max(0, int(limit))])

    def table(self, table_id, start=None, end=None, entity_ids=None, limit=200):
        server = self._server()
        if server is None or not self._covers_now(end):
            return None
        if table_id == 'channels':
            return self._channel_table(server)
        if table_id == 'members':
            return self._member_table(server, limit)
        return None

    @staticmethod
    def _kpis(snap: dict) -> list:
        members = snap.get('members', 0)
        active = snap.get('members_active', 0)
        return [
            Kpi('members_active', 'stat_k_mcast_members_active', float(active), 'count',
                severity='ok' if active or not members else 'warn', cli_label='Active'),
            Kpi('members', 'stat_k_mcast_members', float(members), 'count', cli_label='Members'),
            Kpi('learned', 'stat_k_mcast_learned', float(snap.get('learned', 0)), 'count', cli_label='Learned'),
        ]

    def kpis(self, start=None, end=None):
        """ state NOW (the server keeps no history): only for a period that reaches up to now """
        server = self._server()
        if server is None or not self._covers_now(end):
            return []
        snap = server.mcast_snapshot()
        return self._kpis(snap) if isinstance(snap, dict) else []

    def snapshot(self):
        server = self._server()
        if server is None:
            return None
        snap = server.mcast_snapshot()
        if not isinstance(snap, dict):
            return None
        return Snapshot(ts=snap.get('ts', self._clock()), kpis=self._kpis(snap),
                        tables=[self._channel_table(server)], state={'mcast': snap})


def make(popt_core):
    if popt_core is None or not hasattr(popt_core, 'get_mcast_server'):
        return None
    return McastStatProvider(get_server=popt_core.get_mcast_server)
