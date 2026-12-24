"""
Fern-GUI S2, order 8 (KOORDINATION>CORE-78, GUI-2>CORE-5): the facade parts of DEV-Core -
portgroup.* (i/j/k), station.* (n) and schema.state (o). Fake core as in test_ui_port_s2_facade.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient
from core.ui_port.plain import thaw
from test_ui_port_s2_facade import Conn, Rec, fake_core


class Base(unittest.TestCase):
    def setUp(self):
        self.core = fake_core({3: Conn(3)})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()     # queries run inline (tasker thread)
        self.client = LocalClient(self.core, role='operator')
        self.admin = LocalClient(self.core)
        self.rec = Rec()
        self.client.subscribe(self.rec, kinds={'job_done'})
        self.admin.subscribe(self.rec, kinds={'job_done'})

    def run_job(self, client, name, /, **args):
        client.call(name, **args)
        self.core.ui_jobs.run_fast()
        return [f for k, f in self.rec.got if k == 'job_done'][-1]


class FakeGroup:
    def __init__(self, primary, cfg_primary):
        self.primary, self.cfg_primary = primary, cfg_primary
        self.reset = 0

    def snapshot(self):
        return {'primary': self.primary, 'cfg_primary': self.cfg_primary, 'name': 'Gruppe', 'tx_mode': 'primary',
                'on_air': None, 'stations': 1, 'warn': [],
                'members': [{'port': 1, 'rx_only': False, 'rx': 4}, {'port': 2, 'rx_only': True, 'rx': 2}]}

    def station_rows(self):
        return [{'call': 'MD2ABC', 'ports': {1: 3, 2: 1}, 'first': {1: 2}, 'last_s': {1: 1.5}, 'only_here': {},
                 'first_port': 1, 'last_port': 2, 'tx_port': 1, 'tx_reason': 'primary', 'dist_km': None,
                 'age_s': 1.5}]

    def reset_counters(self):
        self.reset += 1


class TestPortGroup(Base):
    """ i/j/k: portgroup.apply, portgroup.state, portgroup.reset_counters """

    def setUp(self):
        super().setUp()
        self.group = FakeGroup(primary=2, cfg_primary=1)            # port 2 stands in for the configured 1
        self.active = {1: {}}
        self.core.port_manager = mock.Mock(ax25_ports={})
        self.core.port_manager.get_port_groups.return_value = {2: self.group}
        self.core.port_manager.set_portGroup_fm_cfg.side_effect = lambda: dict(self.active)
        self.cfg = {'1': {'primary': 1, 'members': [1, 2]}, '3': {'primary': 3, 'members': [3, 4]}}
        p = mock.patch('cfg.popt_config.POPT_CFG.get_portGroup_CFG', side_effect=lambda: dict(self.cfg))
        p.start()
        self.addCleanup(p.stop)

    def test_names_roles_local(self):
        self.assertEqual(COMMANDS['portgroup.apply'].role, 'admin')
        self.assertEqual(QUERIES['portgroup.state'].role, 'operator')
        self.assertEqual(COMMANDS['portgroup.reset_counters'].role, 'operator')
        for reg, name in ((COMMANDS, 'portgroup.apply'), (QUERIES, 'portgroup.state'),
                          (COMMANDS, 'portgroup.reset_counters')):
            self.assertTrue(reg[name].local_only, name)

    def test_apply_names_the_groups_not_active(self):
        got = self.run_job(self.admin, 'portgroup.apply')
        self.assertFalse(got['ok'])
        self.assertIn('not active: 3', got['error'])
        self.cfg.pop('3')
        self.assertTrue(self.run_job(self.admin, 'portgroup.apply')['ok'])
        self.assertEqual(self.core.port_manager.set_portGroup_fm_cfg.call_count, 2)
        with self.assertRaises(CommandRefused):                             # operator: refused (admin)
            self.client.call('portgroup.apply')
        self.assertEqual(self.core.port_manager.set_portGroup_fm_cfg.call_count, 2)

    def test_state_by_configured_primary(self):
        got = thaw(self.client.query('portgroup.state', port_id=1))
        self.assertEqual(got['snapshot']['cfg_primary'], 1)
        self.assertEqual(got['stations'][0]['ports'], {1: 3, 2: 1})
        self.assertIsNone(self.client.query('portgroup.state', port_id=2))     # the stand-in is no key

    def test_reset_counters(self):
        self.assertTrue(self.run_job(self.client, 'portgroup.reset_counters', port_id=1)['ok'])
        self.assertEqual(self.group.reset, 1)
        self.assertIn('no active port group', self.run_job(self.client, 'portgroup.reset_counters',
                                                           port_id=5)['error'])


class TestStation(Base):
    """ n1-n3: station.snapshot, station.dump, station.debug """

    def setUp(self):
        super().setUp()
        self.debug = mock.Mock()
        self.debug.active.return_value = {'MD2ABC': 90}
        p = mock.patch('core.diag.station_debug.STATION_DEBUG', self.debug)
        p.start()
        self.addCleanup(p.stop)
        self.snap = {'ts': 1.0, 'ver': 'x', 'ports': [], 'conns': [{'to': 'MD2ABC'}], 'queues': {}, 'call': 'MD2ABC'}
        p = mock.patch('core.diag.station_dump.snapshot_all', side_effect=lambda core, call='': dict(self.snap))
        self.snapshot_all = p.start()
        self.addCleanup(p.stop)

    def test_names_roles_local(self):
        self.assertEqual(QUERIES['station.snapshot'].role, 'operator')
        self.assertEqual((COMMANDS['station.dump'].role, COMMANDS['station.dump'].slow), ('admin', True))
        self.assertEqual(COMMANDS['station.debug'].role, 'admin')
        for reg, name in ((QUERIES, 'station.snapshot'), (COMMANDS, 'station.dump'), (COMMANDS, 'station.debug')):
            self.assertTrue(reg[name].local_only, name)

    def test_snapshot(self):
        got = thaw(self.client.query('station.snapshot', call='md2abc'))
        self.assertEqual((got['conns'], got['debug_left_s']), ([{'to': 'MD2ABC'}], 90))
        self.snapshot_all.assert_called_with(self.core, call='MD2ABC')
        self.assertEqual(self.client.query('station.snapshot')['debug_left_s'], 0)   # all stations

    def test_dump_path_only_to_local_windows(self):
        from core.ui_port.roles import LOCAL_KINDS, may_receive
        self.assertIn('station_dump_done', LOCAL_KINDS)
        self.assertFalse(may_receive('admin', 'station_dump_done', origin='net'))
        got = []
        self.admin.subscribe(lambda kind, f: got.append(f), kinds={'station_dump_done'})
        with mock.patch('core.console_files.write_private') as write, \
                mock.patch('cfg.constant.CFG_logging_path', '/nowhere/logs'):
            self.admin.call('station.dump', call='MD2ABC')
            self._wait_done()
        path = write.call_args[0][0]
        self.assertRegex(path, r'^/nowhere/logs/popt_dump_MD2ABC_\d{6}-\d{6}\.json$')
        self.core.ui_events.drain_owned()
        self.assertEqual(got[-1], {'call': 'MD2ABC', 'path': path, 'error': ''})

    def _wait_done(self, timeout=5.0):
        import time
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.core.ui_events.drain_owned()
            if any(k == 'job_done' for k, _f in self.rec.got):
                return
            time.sleep(0.02)
        self.fail('no job_done')

    def test_debug_on_off(self):
        self.debug.on.return_value = (True, 'MD2ABC on for 10 min, 1 link(s)')
        self.assertTrue(self.run_job(self.admin, 'station.debug', call='MD2ABC', on=True, minutes=10)['ok'])
        self.debug.on.assert_called_once_with('MD2ABC', self.core, minutes=10)
        self.debug.on.return_value = (False, 'at most 5 stations')
        self.assertEqual(self.run_job(self.admin, 'station.debug', call='MD2ABC', on=True)['error'],
                         'at most 5 stations')
        self.debug.off.return_value = False
        self.assertIn('was not on', self.run_job(self.admin, 'station.debug', call='MD2ABC', on=False)['error'])
        self.assertIn('call', self.run_job(self.admin, 'station.debug', call='', on=False)['error'])


class TestSchema(Base):
    """ o: schema.state - collect() of core/schema_sources.py as plain data """

    def test_name_role_local(self):
        self.assertEqual(QUERIES['schema.state'].role, 'operator')
        self.assertTrue(QUERIES['schema.state'].local_only)

    def test_plain_and_one_sources_per_core(self):
        from core import schema_sources
        made = []
        real_init = schema_sources.SchemaSources.__init__

        def init(src, *a, **k):
            made.append(src)
            real_init(src, *a, **k)
        got = {'ts': 1.0, 'rx_echo': {'on': True, 'rules': [(1, 2, ('MD2ABC',))]}, 'digi': {'ports': {1: {}}},
               'web': {'areas': {'bbs': {'since': object()}}}, 'security': None}
        with mock.patch.object(schema_sources.SchemaSources, '__init__', init), \
                mock.patch.object(schema_sources.SchemaSources, 'collect', return_value=got):
            first = thaw(self.client.query('schema.state'))
            self.client.query('schema.state')
        self.assertEqual(len(made), 1)
        self.assertEqual(first['rx_echo']['rules'], [[1, 2, ['MD2ABC']]])
        self.assertEqual(first['digi']['ports'], {1: {}})
        self.assertIsInstance(first['web']['areas']['bbs']['since'], str)     # never a live object

    def test_collect_on_a_bare_core(self):
        """ every source behind getattr/try: a core without the parts gives None for them, no exception, and
        no security lines without a security model (the core imports nothing of the GUI) """
        from core.schema_sources import SchemaSources
        core = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={}), get_routing_engine=lambda: None,
                               get_statistics=lambda: None)
        with mock.patch('core.schema_sources._log_source_error'):
            got = SchemaSources(core, start=lambda target: None).collect()
        self.assertIsNone(got['security'])
        self.assertEqual(got['ports'], [])
        self.assertIsNone(got['router'])

    def test_no_gui_import(self):
        import ast
        import inspect
        from core import schema_sources
        from core.ui_port import schema_port
        for mod in (schema_sources, schema_port):
            for node in ast.walk(ast.parse(inspect.getsource(mod))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module or ''] if isinstance(node, ast.ImportFrom) else []
                self.assertFalse([n for n in names if n == 'gui' or n.startswith('gui.')], mod.__name__)


if __name__ == '__main__':
    unittest.main()
