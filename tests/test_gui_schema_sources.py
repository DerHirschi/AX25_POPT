import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""SY3 (GUI-37): real sources of the system schema. Each source may be missing or fail on its own ("no data"),
collect() rows lose their addresses, the path tokens of DEV-CLI become schema boxes."""
import time
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace as NS
from unittest import mock

from gui.schema import model as m
from gui.schema import sources as src



def SYNC(run):                    # noqa: N802 - runs a Background source at once (no thread in tests)
    run()

class Port:
    def __init__(self, pid, typ, running=True, active=0, slave=False):
        self.port_id, self.port_typ, self.portname, self.device_is_running = pid, typ, f'Port {pid}', running
        self._active, self._slave = active, slave

    def digi_snapshot(self):
        routes = [(self.port_id, None, 'TEST02', 'TEST03')] if self._active else []
        return {'active': self._active, 'routes': routes, 'frames': {'rx': 0, 'tx': 0, 'ui': 0}}

    def is_multi_ch_slave(self):
        return self._slave


class Engine:
    node_call = 'MD1TES'

    def __init__(self, published=True):
        self.wanted = ()
        self._published = published

    def want_snapshot(self, *parts):
        self.wanted = parts

    def latest_snapshot(self):
        if not self._published:
            return None
        return {'status': {'enabled': True, 'num_nodes': 12, 'num_circuits': 1},
                'peers': [{'link_state': 'up'}, {'link_state': 'static'}, {'link_state': 'down'}]}

    def local_stations(self):
        return [{'call': 'MD1TES-5', 'enabled': True}, {'call': 'MD1TES-6', 'enabled': False}]


class Core:
    def __init__(self, ports=None, engine=None, stat=True, mcast=None, bbs=None):
        self.port_manager = NS(ax25_ports=ports if ports is not None else {
            0: Port(0, 'KISSSER', active=1), 1: Port(1, 'AXIP'), 2: Port(2, 'KISSSER', slave=True)})
        self.connection_manager = NS(l4_sessions={'LL-1': NS(is_local_link=True, cli_uplink=True),
                                                  'LL-2': NS(is_local_link=True, cli_uplink=False)})
        self._engine = engine if engine is not None else Engine()
        self._stat = stat
        self._mcast, self._bbs = mcast, bbs

    def get_routing_engine(self):
        return self._engine

    def get_statistics(self):
        if not self._stat:
            return None
        snap = NS(ts=500.0, state={'ports': {'0': {'rx_bytes': 100, 'tx_bytes': 300}}})
        return NS(snapshot=lambda pid, max_age=5.0: snap)

    def get_stat_timer(self):
        return datetime.now() - timedelta(hours=26)

    def get_mcast_server(self):
        return self._mcast

    def get_bbs(self):
        return self._bbs


ROWS = [
    {'kind': 'l2', 'up': 'MD2XYZ', 'dst': 'MD1TES', 'port': 1, 'time': 30, 'host': 'ADDRESS', 'state': 'con'},
    {'kind': 'l2', 'up': 'MD1TES', 'dst': 'MD1TES', 'target': 'TEST01', 'port': 0, 'state': 'out',
     'calls': ['TEST01']},
    {'kind': 'l2', 'up': 'TEST02', 'dst': 'TEST03', 'port': 0, 'digi': True, 'calls': ['TEST03'], 'state': 'con',
     'uid': 'D-1', 'path': ['port:0', 'digi']},
    {'kind': 'l4', 'up': 'MD5GHI', 'port': None, 'state': 'con', 'uid': 'NR-7', 'path': ['netrom', 'host'],
     'bbs': True},
]


def collect(core):
    with mock.patch('cli.cli_user_collect.collect', return_value=ROWS):
        return src.SchemaSources(core, clock=lambda: 900.0, start=SYNC).collect()


class TestCollect(unittest.TestCase):
    def test_full_collection(self):
        core = Core()
        inp = collect(core)
        self.assertEqual(inp['ts'], 500.0)                                     # time of the statistics snapshot
        self.assertEqual([p['id'] for p in inp['ports']], [0, 1])             # slave left out
        self.assertEqual(inp['ports'][0]['rx_bytes'], 100)
        self.assertTrue(inp['ports'][0]['digi'])
        self.assertIsNone(inp['ports'][1]['rx_bytes'])
        self.assertEqual(inp['host']['call'], 'MD1TES')
        self.assertGreater(inp['host']['uptime'], 86400)
        self.assertEqual(inp['router'], {'enabled': True, 'links': 3, 'links_up': 2, 'nodes': 12, 'circuits': 1,
                                         'locks': None})                # no part 'locks' in this snapshot
        self.assertEqual(core.get_routing_engine().wanted, src.ROUTING_PARTS)
        self.assertEqual(inp['local'], {'stations': 1, 'open': 1})
        self.assertEqual(inp['digi']['active'], 1)
        for key in ('aprs', 'mcast', 'bbs', 'telnet'):                          # not in this core
            self.assertIsNone(inp[key], key)
        view = m.build_view(inp)                                                # the model takes it as it is
        self.assertEqual(view.nodes['router'].state, m.WARN)

    def test_security_lines(self):
        fake = mock.Mock()
        fake.line_states.return_value = [
            {'service': 'axip', 'port_id': 1, 'proto': 'udp', 'level': 'full', 'alarm': 'alert',
             'sentence': 'AXIP: 1 Sperre.',
             'local': 'ADDRESS:PORT', 'rules': [], 'events_1h': 3}]
        fake.system_state.return_value = ('schützt', 'ok')
        core = Core()
        core.get_security = lambda: NS(snapshot=lambda: {'seq': 1})
        import gui.security as pkg
        with mock.patch.dict('sys.modules', {'gui.security.model': fake}), \
                mock.patch.object(pkg, 'model', fake, create=True):
            inp = collect(core)
        self.assertEqual(inp['security'], [{'service': 'axip', 'port_id': 1, 'proto': 'udp', 'level': 'full',
                                            'alarm': 'alert',
                                            'sentence': 'AXIP: 1 Sperre.'}])            # no 'local' address
        self.assertEqual(fake.line_states.call_args[0][0], {'seq': 1})
        self.assertEqual(inp['security_state'], ('schützt', 'ok'))
        view = m.build_view(inp)
        edge = view.edge('port:1', 'security')
        self.assertEqual((edge.sec_level, edge.sec_service), ('full', 'axip'))
        self.assertEqual(view.nodes['security'].state, m.WARN)                  # alert beats 'ok'
        self.assertEqual(view.nodes['security'].lines, ['schützt', 'sy_sec_lines 1', 'sy_sec_full 1',
                                                        'sy_sec_alerts 1'])

    def test_security_snapshot_given_by_window(self):
        with mock.patch('cli.cli_user_collect.collect', return_value=[]):
            inp = src.SchemaSources(Core(), start=SYNC).collect(sec_snap={})
        # empty snapshot: every line 'empty' (DEV-Security: "not running"), never 'no data'
        self.assertIsNotNone(inp['security'])
        self.assertTrue(all(set(x) == set(src.SEC_FIELDS) for x in inp['security']))
        self.assertTrue(all(x['level'] == 'empty' for x in inp['security']))

    def test_sources_fail_alone(self):
        core = Core(engine=Engine(published=False), stat=False)
        core.get_bbs = lambda: 1 / 0
        inp = collect(core)
        self.assertIsNone(inp['router'])                    # not published yet: "no data", not 0 links
        self.assertIsNone(inp['bbs'])
        self.assertEqual(inp['ts'], 900.0)                  # no statistics: own clock
        self.assertIsNone(inp['ports'][0]['rx_bytes'])
        self.assertEqual(len(inp['conns']), 4)

    def test_collector_error_gives_no_data(self):
        with mock.patch('cli.cli_user_collect.collect', side_effect=RuntimeError):
            inp = src.SchemaSources(Core(), start=SYNC).collect()
        self.assertIsNone(inp['conns'])
        self.assertEqual(m.build_view(inp).nodes['cli'].state, m.NODATA)

    def test_aprs_state(self):
        from types import MappingProxyType
        state = MappingProxyType({'igate': 'up', 'rf_to_is': True, 'is_to_rf': False, 'is_to_rf_locked': True,
                                  'beacon': 'ok', 'digi': False, 'rx_per_min': 4, 'tx_per_min': 2,
                                  'beacons': ['x'], 'extra': 1})
        core = Core()
        core.get_aprs_ais = lambda: NS(aprs_state=lambda: state)
        inp = collect(core)
        self.assertEqual(set(inp['aprs']), set(src.APRS_FIELDS) - {'rf_to_is_pkts', 'is_to_rf_pkts'})
        self.assertNotIn('beacons', inp['aprs'])
        view = m.build_view(inp)
        self.assertEqual(view.edge('aprsis', 'aprs').arrow, 'first')
        core.get_aprs_ais = lambda: NS(aprs_state=lambda: None)
        self.assertIsNone(collect(core)['aprs'])

    def test_contracts_used_when_present(self):
        mcast = NS(mcast_snapshot=lambda: {'active': True, 'members': 2})
        bbs = NS(fwd_state=lambda: {'active': 1, 'queued': 3, 'held': None, 'last_error': None})
        inp = collect(Core(mcast=mcast, bbs=bbs))
        self.assertEqual(inp['mcast']['members'], 2)
        self.assertEqual(inp['bbs']['queued'], 3)


def _with_snapshot(manager):
    """ A14: the schema asks the core's PortManager.rx_echo_snapshot (the real method on the stand-in) """
    from core.port_manager import PortManager
    manager.rx_echo_snapshot = lambda: PortManager.rx_echo_snapshot(manager)


class TestRxEcho(unittest.TestCase):
    """PRIO 31: the rules as they run, copied (rx_echo[dst].rx_ports[src] = calls)."""
    def test_rules_copied(self):
        core = Core()
        _with_snapshot(core.port_manager)
        calls = ['MD2XYZ']
        core.port_manager.rx_echo = {1: NS(rx_ports={0: calls}), 0: NS(rx_ports={1: []}), 2: NS(rx_ports={})}
        core.port_manager.rx_echo_on = True
        inp = collect(core)
        self.assertEqual(inp['rx_echo'], {'on': True, 'rules': [(0, 1, ('MD2XYZ',)), (1, 0, ())]})
        calls.append('TEST01')                                               # no live list in the snapshot
        self.assertEqual(inp['rx_echo']['rules'][0][2], ('MD2XYZ',))

    def test_no_rx_echo_in_core(self):
        self.assertIsNone(collect(Core())['rx_echo'])


class TestRows(unittest.TestCase):
    def test_rows(self):
        rows = [src.conn_input(r) for r in ROWS]
        self.assertTrue(all('host' not in r for r in rows))                    # no addresses
        self.assertNotIn('ADDRESS', repr(rows))
        self.assertEqual(rows[0]['dst'], 'MD2XYZ')                              # remote call = 'up'
        self.assertEqual(rows[1]['dst'], 'TEST01')                              # outgoing: 'target'
        self.assertFalse(rows[1]['link'])
        self.assertEqual(rows[2]['path'], ['port:0', 'digi'])
        self.assertEqual(rows[3]['path'], ['router', 'host', 'bbs'])
        self.assertEqual(rows[3]['uid'], 'NR-7')

    def test_map_path(self):
        self.assertEqual(src.map_path(['port:3', 'axip']), ['port:3', 'security', 'host', 'cli'])
        self.assertEqual(src.map_path(['local']), ['local'])
        self.assertEqual(src.map_path(['port:1', 'unknown', 'host']), ['port:1', 'host'])     # served by the host
        self.assertEqual(src.map_path([]), [])


class TestSameSnapshot(unittest.TestCase):
    def test_rate_kept_when_snapshot_repeats(self):
        base = {'ports': [{'id': 0, 'typ': 'KISSSER', 'running': True, 'rx_bytes': 0, 'tx_bytes': 0}]}
        v1 = m.build_view(dict(base, ts=10.0))
        base['ports'][0].update(rx_bytes=2000, tx_bytes=0)
        v2 = m.build_view(dict(base, ts=12.0), v1)
        v3 = m.build_view(dict(base, ts=12.0), v2)              # same statistics snapshot again (dt = 0)
        self.assertEqual(v2.rates['port:0'], (1000.0, 0.0))
        self.assertEqual(v3.rates['port:0'], (1000.0, 0.0))


if __name__ == '__main__':
    unittest.main()


class TestNeverBlocks(unittest.TestCase):
    """GUI-54: a source holding a core lock must never stop the Tk thread."""
    def test_background_returns_without_waiting(self):
        started, clock = [], [0.0]
        bg = src.Background('conns', lambda: ['row'], mono=lambda: clock[0], start=started.append)
        self.assertIsNone(bg.get())                 # run started, nothing finished yet
        self.assertEqual(len(started), 1)
        self.assertIsNone(bg.get())                 # still busy: no second run
        self.assertEqual(len(started), 1)
        started[0]()                                 # the thread finishes
        self.assertEqual(bg.get(), ['row'])
        self.assertEqual(len(started), 2)

    def test_hanging_run_gives_no_data_after_a_while(self):
        started, clock = [], [0.0]
        bg = src.Background('conns', lambda: ['row'], mono=lambda: clock[0], start=started.append)
        bg.get()
        started[0]()
        bg.get()                                     # second run hangs (never finishes)
        clock[0] = src.STALE_S - 1
        self.assertEqual(bg.get(), ['row'])
        clock[0] = src.STALE_S + 1
        with mock.patch.object(src._core_sources, '_log_warning') as warn:
            self.assertIsNone(bg.get())
            bg.get()
        self.assertEqual(warn.call_count, 1)         # warned once, not every tick

    def test_real_thread_does_not_block(self):
        import threading
        gate = threading.Event()
        bg = src.Background('conns', lambda: gate.wait(5) and ['row'])
        t0 = time.perf_counter()
        self.assertIsNone(bg.get())
        self.assertLess(time.perf_counter() - t0, 0.5)
        gate.set()
        for _ in range(100):
            if bg.get() == ['row'] or time.sleep(0.01):
                break
        self.assertEqual(bg.get(), ['row'])

    def test_slow_source_is_skipped(self):
        t = [0.0]
        sources = src.SchemaSources(None, mono=lambda: t[0], start=SYNC)
        calls = []

        def slow():
            calls.append(1)
            t[0] += 0.2
            return {'x': len(calls)}
        with mock.patch.object(src._core_sources, '_log_warning') as warn:
            first = sources._timed('mcast', slow)
            again = [sources._timed('mcast', slow) for _ in range(src.SKIP_TICKS)]
        self.assertEqual(warn.call_count, 1)
        self.assertEqual(len(calls), 1)              # skipped, last value shown
        self.assertEqual(again, [first] * src.SKIP_TICKS)
        sources._timed('mcast', slow)
        self.assertEqual(len(calls), 2)              # tried again afterwards
