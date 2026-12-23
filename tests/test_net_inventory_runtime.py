"""PRIO 63 B2: network inventory in the running PoPT - config, start/stop, end to end on the real store.

End to end: NET/ROM feed batches (shape of core/routing/inventory_feed.py) -> NetInventory -> SQL_Database
(SQLite in memory, part A of DEV-DB). Calls invented (MD<n>xxx), no user data.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from db_fixtures import make_memory_db

from core.net_inventory import catalog as cat
from core.net_inventory import profiles
from core.net_inventory import runtime
from core.net_inventory.inventory import NetInventory, register_netrom

T0 = 1798000000.0


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


def nr_sight(call, ts=T0, port=1, alias='ALI', how='node', software=''):
    hidden = alias.startswith('#')
    return dict(call=call, src='NR', typ='NODE', ts=ts, port=port, alias=alias.lstrip('#'), hidden=hidden,
                software=software, how=how, first_seen=None)


class FakeEngine:
    def __init__(self):
        self.batches = []
        self.own = frozenset()

    def take_inventory(self):
        out, self.batches = self.batches, []
        return out

    def own_calls(self):
        return self.own


class FakeHandler:
    def __init__(self, db=None, engine=None):
        self.db, self.engine = db, engine

    def get_database(self):
        return self.db

    def get_routing_engine(self):
        return self.engine


class FakeCfg:
    def __init__(self, raw=None, getter=True):
        self.raw = raw
        if getter:
            self.get_net_inventory_cfg = lambda: self.raw

    def get_CFG_by_key(self, key):
        return self.raw if key == runtime.CFG_KEY else None

    def get_port_CFGs(self):
        return {1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP'}, 2: {'parm_PortName': '2m', 'parm_PortTyp': 'KISSTCP'}}

    def get_stat_CFG_keys(self):
        return ['MD9OWN']


class ReadCfgTest(unittest.TestCase):
    def read(self, raw, getter=True):
        with mock.patch('cfg.popt_config.POPT_CFG', FakeCfg(raw, getter)):
            return runtime.read_cfg()

    def test_factory_off(self):
        self.assertFalse(self.read(None)['enabled'])
        self.assertEqual(self.read({}), cat.DEFAULTS)

    def test_overrides_and_bad_values(self):
        cfg = self.read({'enabled': True, 'pull_s': 30, 'tx_max_items': 'x', 'buffer_max': -1, 'nope': 1,
                         'src_mh': 1}, getter=False)
        self.assertTrue(cfg['enabled'])
        self.assertEqual(cfg['pull_s'], 30)
        self.assertEqual(cfg['tx_max_items'], cat.DEFAULTS['tx_max_items'])
        self.assertEqual(cfg['buffer_max'], cat.DEFAULTS['buffer_max'])
        self.assertNotIn('nope', cfg)
        self.assertEqual(cfg['src_mh'], cat.DEFAULTS['src_mh'])             # int is no bool

    def test_unreadable_config_is_factory(self):
        broken = FakeCfg()
        broken.get_net_inventory_cfg = mock.Mock(side_effect=RuntimeError('x'))
        with mock.patch('cfg.popt_config.POPT_CFG', broken), mock.patch.object(runtime.logger, 'warning') as warn:
            self.assertFalse(runtime.read_cfg()['enabled'])
        self.assertEqual(warn.call_count, 1)


class StartTest(unittest.TestCase):
    def start(self, raw, handler):
        shutdown = mock.Mock()
        with mock.patch('cfg.popt_config.POPT_CFG', FakeCfg(raw)), \
                mock.patch.object(NetInventory, 'start') as start:
            inv = runtime.start_net_inventory(handler, shutdown)
        return inv, start, shutdown

    def test_off_starts_nothing(self):
        handler = FakeHandler(db=mock.Mock())
        inv, start, shutdown = self.start({'enabled': False}, handler)
        self.assertIsNone(inv)
        start.assert_not_called()
        shutdown.register.assert_not_called()

    def test_without_db_or_methods(self):
        for db in (None, object()):
            inv, start, _ = self.start({'enabled': True}, FakeHandler(db=db))
            self.assertIsNone(inv)
            start.assert_not_called()

    def test_on_registers_netrom_and_shutdown(self):
        db = make_memory_db(False)
        feed = profiles.ProfileFeed()
        with mock.patch.object(profiles, 'FEED', feed):        # never switch the global feed on in a test
            inv, start, shutdown = self.start({'enabled': True}, FakeHandler(db=db, engine=FakeEngine()))
        self.assertIsNotNone(inv)
        start.assert_called_once()
        # T1: profiles only with a DB that has net_node_profile (DEV-DB); then the feed is on
        has_prof = callable(getattr(db, 'net_node_profile_get', None))
        # R46: MH, own connections (CON) and BBS forward as suppliers too (core/net_inventory/feeds.py)
        self.assertEqual(inv.summary()['sources'],
                         ['AIS', 'ARF', 'BBS', 'CON', 'MH', 'NR'] + (['BAN'] if has_prof else []))
        self.assertEqual(feed.active, has_prof)
        step = shutdown.register.call_args[0][0]
        self.assertEqual(step.name, 'net_inventory')
        self.assertGreater(step.deadline, 5)


class EndToEndTest(unittest.TestCase):
    """ Feed -> NetInventory -> SQL_Database (SQLite), through the start path of the core. """

    def setUp(self):
        self.db = make_memory_db(False)
        self.engine = FakeEngine()
        self.clock = Clock()
        with mock.patch('cfg.popt_config.POPT_CFG', FakeCfg({'enabled': True})):
            self.cfg = runtime.read_cfg()
            ports = runtime._port_names(None)
            bases = runtime._own_bases(None)
        self.inv = NetInventory(self.db, self.cfg, clock=self.clock, sleep=mock.Mock(),
                                ports=lambda: ports, own_bases=lambda: bases)
        register_netrom(self.inv, FakeHandler(self.db, self.engine))

    def feed(self, sights=(), links=()):
        self.engine.batches.append(dict(time=self.clock.t, src='NR', sights=list(sights), links=list(links)))

    def test_stations_links_days_in_sql(self):
        self.engine.own = frozenset({'MD9OWN-5'})
        self.feed([nr_sight('MD1ABC', alias='DBABC', software='INP'), nr_sight('MD2ABC-7', alias='#HID', port=2),
                   nr_sight('MD9OWN-3'), nr_sight('MD3ABC', port=7)],
                  [dict(a='MD1ABC', b='MD2ABC-7', kind='nr_route', ts=T0, port=-1, quality=180),
                   dict(a='MD1ABC', b='MD2ABC-7', kind='digi', ts=T0, port=2, quality=None)])
        self.inv.tick()
        rows = self.db.net_station_get(['MD1ABC', 'MD2ABC-7', 'MD9OWN-3', 'MD3ABC'])
        self.assertEqual(sorted(rows), ['MD1ABC', 'MD2ABC-7'])              # own (base call) and bad port out
        self.assertEqual((rows['MD1ABC']['alias'], rows['MD1ABC']['software'], rows['MD1ABC']['typ']),
                         ('DBABC', 'INP', 'NODE'))
        self.assertEqual((rows['MD2ABC-7']['alias'], rows['MD2ABC-7']['alias_hidden']), ('HID', 1))
        kinds = sorted(r['kind'] for r in self.db.net_links(call='MD1ABC'))
        self.assertEqual(kinds, ['digi', 'nr_route'])
        info = self.db.net_station_info('MD1ABC', now=T0)
        self.assertEqual(len(info['days']), 1)
        summary = self.db.net_summary()
        self.assertEqual(summary['stations'], 2)
        self.assertGreaterEqual(summary['rows_net_event'], 2)              # new_station x2

    def test_second_tick_same_window_counts_once(self):
        self.feed([nr_sight('MD1ABC')])
        self.inv.tick()
        self.clock.t += 60
        self.feed([nr_sight('MD1ABC', ts=self.clock.t)])
        self.inv.tick()
        self.clock.t += 600
        self.feed([nr_sight('MD1ABC', ts=self.clock.t)])
        self.inv.tick()
        row = self.db.net_station_get(['MD1ABC'])['MD1ABC']
        self.assertEqual((row['seen_n'], row['last_seen']), (2, self.clock.t))

    def test_sql_failure_retried_once_then_dropped(self):
        self.feed([nr_sight('MD1ABC')])
        with mock.patch.object(self.db, 'net_inventory_write', side_effect=RuntimeError('locked')), \
                mock.patch('core.net_inventory.inventory.logger'):
            self.inv.tick()
        self.inv.tick()                                                      # retry succeeds
        self.assertEqual(self.db.net_station_get(['MD1ABC'])['MD1ABC']['seen_n'], 1)

    def test_port_names_synced_and_last_tick_on_stop(self):
        with mock.patch.object(self.db, 'net_port_sync', wraps=self.db.net_port_sync) as sync:
            self.inv.start()
            self.feed([nr_sight('MD1ABC')])
            self.inv.stop()
        self.assertEqual(sync.call_args[0][0], {1: ('AXIP', 'AXIP'), 2: ('2m', 'KISSTCP')})
        self.assertIn('MD1ABC', self.db.net_station_get(['MD1ABC']))       # written by the last tick


class ShutdownStepTest(unittest.TestCase):
    def test_stop_in_thread_and_port_reinit_ignored(self):
        inv = mock.Mock()
        step = runtime.NetInventoryShutdownStep(inv)
        step.begin(port_id=3)
        inv.stop.assert_not_called()
        step.begin()
        step._thread.join(2)
        inv.stop.assert_called_once()
        self.assertEqual(step.pending(), [])


if __name__ == '__main__':
    unittest.main()
