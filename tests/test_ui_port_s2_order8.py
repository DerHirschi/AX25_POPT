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

    SEC_SNAP = {'status': {'running': True, 'enabled': True, 'calls': 0, 'events_1h': 3, 'bans': 1,
                           'per_service': {'lines': {('axip', 3): {'events_1h': 3, 'alerts_1h': 0, 'last': 100.0}},
                                           'bans': {'axip': 1}}},
                'services': [{'service': 'axip', 'port_id': 3, 'proto': 'udp', 'local': ('192.0.2.5', 10093)}],
                'bans': [{'key': '198.51.100.7', 'start': 50.0, 'service': 'axip'}], 'alerts': [], 'events': []}

    def with_security(self, snapshot):
        import core.security.security_ui_port  # noqa: F401  (registers security.lines)
        from core.security.config import getNew_security_cfg
        engine = SimpleNamespace(cfg=getNew_security_cfg())
        self.core.get_security = lambda: SimpleNamespace(snapshot=snapshot, engine=engine)
        return engine.cfg

    def schema_state(self):
        from core import schema_sources
        got = {'ts': 1.0, 'security': None, 'security_state': None, 'ports': []}
        with mock.patch.object(schema_sources.SchemaSources, 'collect', return_value=dict(got)):
            return thaw(self.client.query('schema.state'))

    def test_security_lines_from_the_security_area(self):
        """ CORE-96 2: the lines of security.lines without language next to the window's (None) """
        import json
        self.with_security(lambda: self.SEC_SNAP)
        state = self.schema_state()
        lines = thaw(self.client.query('security.lines'))
        self.assertEqual(state['security_lines'], lines['lines'])
        self.assertEqual(state['security_system'], lines['system'])
        self.assertEqual(state['security_system']['state'], 'ok')
        axip = [r for r in state['security_lines'] if r['service'] == 'axip'][0]
        self.assertEqual((axip['port_id'], axip['proto'], axip['events_1h'], axip['bans']), (3, 'udp', 3, 1))
        self.assertNotIn('local', axip)
        self.assertIsNone(state['security'])            # the sentences are the window's
        text = json.dumps(state)
        for raw in ('192.0.2.5', '10093', '198.51.100.7'):
            self.assertNotIn(raw, text)

    def test_window_sentences_from_the_rows(self):
        """ the window gets the same sentences from the rows as from its own snapshot (one computation) """
        from gui.security import model
        cfg = self.with_security(lambda: self.SEC_SNAP)
        rows = self.schema_state()['security_lines']
        own = model.line_states(self.SEC_SNAP, cfg)
        self.assertEqual([model.line_sentence(r) for r in rows], [x['sentence'] for x in own])

    def test_security_failing_or_missing_gives_none(self):
        def broken():
            raise RuntimeError('snapshot gone')
        self.with_security(broken)
        with mock.patch('core.schema_sources._log_source_error') as log:
            state = self.schema_state()
        self.assertIsNone(state['security_lines'])
        self.assertIsNone(state['security_system'])
        self.assertEqual(state['ts'], 1.0)                 # the rest of the schema stays
        self.assertTrue(log.called)
        del self.core.get_security                          # no security system: every line empty, state down
        state = self.schema_state()
        self.assertEqual(state['security_system']['state'], 'down')
        self.assertTrue(all(r['level'] == 'empty' for r in state['security_lines']))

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


class _FtConn:
    """ a connection as the send dialog sees it """

    def __init__(self):
        self.ft_queue, self.app_bind, self.l3_state_id = [], None, 5
        self.to_call_str, self.port_id, self.parm_PacLen, self.parm_MaxFrame = 'MD2ABC', 1, 128, 3
        self.cli = SimpleNamespace(stat_identifier=SimpleNamespace(didadit=False))


class _FakeFt:
    """ FileTransport stand-in: records its arguments, never reads a file """
    made = []

    def __init__(self, filename='', protocol='', connection=None, tx_wait=0, direction='TX', load_async=False,
                 zip_paths=None):
        self.filename, self.param_protocol, self.tx_wait = filename, protocol, tx_wait
        self.load_async, self.zip_paths, self.e, self.inits = load_async, zip_paths, False, 0
        _FakeFt.made.append(self)

    def ft_init(self):
        self.inits += 1


class TestFileSend(Base):
    """ KOORDINATION>CORE-93 b (GUI>KOORDINATION-309 1): ft_offer, ft.send """

    def setUp(self):
        super().setUp()
        import tempfile
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.files = []
        for name, data in (('a.txt', b'hello'), ('b.bin', b'\x00\x01'), ('empty.txt', b'')):
            path = f'{self.dir.name}/{name}'
            with open(path, 'wb') as f:
                f.write(data)
            self.files.append(path)
        self.conn = self.core.conns[3] = _FtConn()
        _FakeFt.made = []
        p = mock.patch('ax25.ax25_ft.ax25FileTransfer.FileTransport', _FakeFt)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch('core.ui_port.ft_port.port_baud', return_value=1200)
        p.start()
        self.addCleanup(p.stop)

    def test_names_roles_local(self):
        self.assertEqual(QUERIES['ft_offer'].role, 'operator')
        self.assertEqual((COMMANDS['ft.send'].role, COMMANDS['ft.send'].slow), ('admin', False))
        self.assertTrue(QUERIES['ft_offer'].local_only and COMMANDS['ft.send'].local_only)
        with self.assertRaises(CommandRefused):                     # operator: refused (local paths, admin)
            self.client.call('ft.send', ch_id=3, paths=self.files[:1])

    def test_offer(self):
        got = thaw(self.client.query('ft_offer', ch_id=3))
        self.assertEqual({k: got[k] for k in ('peer', 'usable', 'alive', 'auto_protocol', 'why', 'baud')},
                         {'peer': 'MD2ABC', 'usable': True, 'alive': True, 'auto_protocol': 'AutoBin',
                          'why': 'ft_proto_auto_why_bin', 'baud': 1200})
        self.assertIn('DIDADIT', got['protocols'])
        self.assertIsInstance(got['direct'], bool)
        self.conn.cli.stat_identifier.didadit = True
        self.conn.l3_state_id = 4                                       # release: going
        got = thaw(self.client.query('ft_offer', ch_id=3))
        self.assertEqual((got['auto_protocol'], got['why'], got['alive']), ('DIDADIT', 'ft_proto_auto_why_d', False))
        self.conn.app_bind = object()
        self.assertFalse(thaw(self.client.query('ft_offer', ch_id=3))['usable'])
        self.assertIsNone(self.client.query('ft_offer', ch_id=9))

    def test_send_files_auto_and_yapp_batch(self):
        got = self.run_job(self.admin, 'ft.send', ch_id=3, paths=self.files[:2], tx_wait=4)
        self.assertTrue(got['ok'], got)
        self.assertEqual([(f.filename, f.param_protocol, f.tx_wait, f.load_async, f.inits) for f in self.conn.ft_queue],
                         [(self.files[0], 'AutoBin', 4, True, 1), (self.files[1], 'AutoBin', 4, True, 1)])
        self.conn.ft_queue.clear()
        self.assertTrue(self.run_job(self.admin, 'ft.send', ch_id=3, paths=[self.files[0]] * 2)['ok'])
        self.assertEqual([f.filename for f in self.conn.ft_queue], [self.files[0]])      # a path only once
        self.conn.ft_queue.clear()
        self.assertTrue(self.run_job(self.admin, 'ft.send', ch_id=3, paths=self.files[:2], protocol='Yapp')['ok'])
        a, b = self.conn.ft_queue
        self.assertIs(a.yapp_batch, b.yapp_batch)                       # one YAPP transfer for both

    def test_send_zip(self):
        self.assertTrue(self.run_job(self.admin, 'ft.send', ch_id=3, paths=self.files[:2], zip=True)['ok'])
        [ft] = self.conn.ft_queue
        self.assertEqual((ft.zip_paths, ft.filename.endswith('.zip')), (self.files[:2], True))

    def test_send_refused_with_the_dialog_keys(self):
        def err(**args):
            got = self.run_job(self.admin, 'ft.send', **dict({'ch_id': 3, 'paths': self.files[:1]}, **args))
            self.assertFalse(got['ok'])
            return got['error']
        self.assertIn('ft_send_files_bad: empty.txt', err(paths=self.files))
        self.assertIn('ft_send_files_bad: gone.txt', err(paths=[self.dir.name + '/gone.txt']))
        self.assertIn('ft_send_no_conn', err(ch_id=9))
        for bad in ({'paths': []}, {'paths': ['x'] * 51}, {'paths': [1]}, {'protocol': 'Morse'}, {'tx_wait': -1}):
            with self.subTest(bad):
                self.assertTrue(err(**bad))
        self.conn.l3_state_id = 0
        self.assertIn('ft_send_link_gone', err())
        self.conn.app_bind = object()
        self.assertIn('ft_send_app_bind', err())
        self.assertEqual(self.conn.ft_queue, [])
        self.assertEqual(_FakeFt.made, [])                              # nothing built for a refused send

    def test_core_imports_no_gui(self):
        import ast
        import inspect
        from core.ui_port import ft_port
        tree = ast.parse(inspect.getsource(ft_port))
        mods = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)] + \
               [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        self.assertFalse([m for m in mods if m and m.split('.')[0] in ('gui', 'tkinter')], mods)
