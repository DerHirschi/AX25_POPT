"""Routing debug log and debug bundle (core/routing/debug_log.py, debug_bundle.py)."""
import json
import logging
import os
import tempfile
import threading
import time
import unittest
import unittest.mock
import zipfile

from core.routing import debug_log as dl
from core.routing.config import normalize_routing_cfg
from core.routing.debug_bundle import HostMask, collect_hosts, create_bundle, thread_dump
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer
from core.routing.constants import INP


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)


class FakeCfg:
    def __init__(self, routing, ports=None, mcast=None):
        self.routing = routing
        self.ports = ports or {}
        self.mcast = mcast or {}

    def get_routing_cfg(self):
        return self.routing

    def get_port_CFGs(self):
        return self.ports

    def get_MCast_CFG(self):
        return self.mcast


class TestDebugConfig(unittest.TestCase):
    def test_normalize(self):
        cfg = dl.normalize_debug_cfg(dict(categories=['l3', 'bogus', 'l4', 'l3'], log_mb=9999, log_files='x',
                                          frames=1, frame_calls=['md7lnk', '', ' test01 ']))
        self.assertEqual(cfg['categories'], ['l3', 'l4'])
        self.assertEqual(cfg['log_mb'], dl.DEBUG_LIMITS['log_mb'][2])
        self.assertEqual(cfg['log_files'], dl.DEBUG_LIMITS['log_files'][0])
        self.assertTrue(cfg['frames'])
        self.assertEqual(cfg['frame_calls'], ['MD7LNK', 'TEST01'])
        self.assertTrue(cfg['anonymize'])

    def test_routing_cfg_has_debug(self):
        self.assertEqual(normalize_routing_cfg({'version': 2})['debug'], dl.getNew_debug_cfg())

    def test_env(self):
        self.assertEqual(dl.env_categories('all'), set(dl.CATEGORIES) | {dl.FRAME})
        self.assertEqual(dl.env_categories('L3, l4;frame nonsense'), {'l3', 'l4', 'frame'})
        self.assertEqual(dl.env_categories(''), set())


class TestDebugLogFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = dl.RoutingDebugLog(os.path.join(self.tmp.name, 'routing.log'))
        self.log.env = set()
        self.log.configure({})
        self.log.start()

    def tearDown(self):
        self.log.stop()
        dl.LOG.configure({})        # levels are global (logger names)
        self.tmp.cleanup()

    def text(self):
        self.log.flush()
        with open(self.log.path, encoding='utf-8') as f:
            return f.read()

    def test_change_log_levels_and_thread_name(self):
        self.log.change('link', 'MD7LNK port 1 up (out)')
        self.log.change('route+', 'X via Y')          # DEBUG: not written by default
        text = self.text()
        self.assertIn('Routing.link: link: MD7LNK port 1 up (out)', text)
        self.assertIn(f'[{threading.current_thread().name}]', text)
        self.assertNotIn('X via Y', text)
        self.log.configure(dict(categories=['l3']))
        self.log.change('route+', 'X via Y')
        self.assertIn('route+: X via Y', self.text())

    def test_frames_filter_and_lazy_decode(self):
        self.log.configure(dict(frames=True, frame_calls=['TEST01']))
        self.assertTrue(self.log.frames_on)
        self.log.frame('TX', 'TEST01', 0, b'\xff\x01')
        self.log.frame('TX', 'MD7LNK', 1, b'\xff\x02')
        text = self.text()
        self.assertIn('TEST01    p0 len=2 INP RIF', text)
        self.assertIn('ff01', text)
        self.assertNotIn('MD7LNK', text)
        self.log.configure({})
        self.assertFalse(self.log.frames_on)

    def test_exception_traceback_in_file(self):
        try:
            raise ValueError('boom')
        except ValueError:
            dl.get('l4').error('failed', exc_info=True)
        text = self.text()
        self.assertIn('Traceback', text)
        self.assertIn('ValueError: boom', text)

    def test_warnings_reach_main_log(self):
        cap = _Capture()
        main = logging.getLogger('PoPT')
        main.addHandler(cap)
        try:
            dl.get('worker').warning('slow event rx: 0.70 s')
            dl.get('worker').info('only routing.log')
        finally:
            main.removeHandler(cap)
        self.assertEqual([r.getMessage() for r in cap.records], ['slow event rx: 0.70 s'])

    def test_rotation(self):
        self.log.configure(dict(log_mb=1, log_files=2))
        line = 'x' * 1000
        for _ in range(2500):
            dl.get('cfg').info(line)
        self.log.flush()
        files = self.log.files()
        self.assertEqual(len(files), 3)
        self.assertTrue(all(os.path.getsize(f) <= 1024 * 1024 + 2000 for f in files))


class TestBundle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = dl.RoutingDebugLog(os.path.join(self.tmp.name, 'routing.log'))
        self.log.start()

    def tearDown(self):
        self.log.stop()
        self.tmp.cleanup()

    def test_host_mask(self):
        mask = HostMask({'192.0.2.10', 'node.example.net', ''})
        out = mask('axip 192.0.2.10:9093 and node.example.net; 10.192.0.2.100 stays')
        self.assertNotIn('192.0.2.10:', out)
        self.assertNotIn('node.example.net', out)
        self.assertIn('10.192.0.2.100', out)
        self.assertEqual(out.count('host-'), 2)
        self.assertEqual(mask('192.0.2.10'), mask('192.0.2.10'))

    def _cfg(self):
        routing = normalize_routing_cfg(dict(version=2, enabled=True, node_call='MD1TES', links=[
            dict(call='MD7LNK', typ='I', port_id=1, axip_ip='192.0.2.10', axip_port=9093)]))
        ports = {1: dict(parm_PortTyp='AXIP', parm_PortParm=('192.0.2.58', 8293), parm_PortName='AX',
                         parm_password='geheim')}
        return FakeCfg(routing, ports, dict(mcast_axip_list={'MD2SAW': ('mcast.example.org', 9093)}))

    def test_collect_hosts(self):
        self.assertEqual(collect_hosts(self._cfg(), self._cfg().routing),
                         {'192.0.2.10', '192.0.2.58', 'mcast.example.org'})

    def test_bundle_contents_masked(self):
        engine = RoutingEngine(popt_handler=None)
        engine.node_call = 'MD1TES'
        peer = Peer(dict(call='MD7LNK', port_id=1, typ=INP))
        engine.db.set_peers([peer])
        engine.db.log_change('link', 'MD7LNK port 1 up (axip 192.0.2.10)')
        engine.trace('TX', peer, b'\xff\x01')
        dl.get('link').warning('connect MD7LNK 192.0.2.10 refused')
        path = create_bundle(engine, note='test', popt_cfg=self._cfg(), out_dir=self.tmp.name,
                             debug_log=self.log)
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            data = {n: zf.read(n).decode('utf-8') for n in names}
        for name in ('info.txt', 'threads.txt', 'routing_cfg.json', 'ports.json', 'snapshot.json',
                     'changes.txt', 'trace.txt', 'logs/routing.log'):
            self.assertIn(name, names)
        everything = '\n'.join(data.values())
        self.assertNotIn('192.0.2.10', everything)
        self.assertNotIn('192.0.2.58', everything)
        self.assertNotIn('geheim', everything)
        self.assertIn('MD7LNK', data['changes.txt'])
        self.assertIn('INP RIF', data['trace.txt'])
        self.assertIn('connect MD7LNK host-', data['logs/routing.log'])
        self.assertEqual(json.loads(data['snapshot.json'])['status']['node_call'], 'MD1TES')
        self.assertEqual(self.log.last_bundle, path)

    def test_bundle_without_anonymize(self):
        path = create_bundle(None, popt_cfg=self._cfg(), out_dir=self.tmp.name, debug_log=self.log,
                             anonymize=False)
        with zipfile.ZipFile(path) as zf:
            self.assertIn('192.0.2.10', zf.read('routing_cfg.json').decode())

    def test_bundle_with_locked_db(self):
        engine = RoutingEngine(popt_handler=None)
        held = threading.Event()
        release = threading.Event()

        def holder():
            with engine.db.lock:
                held.set()
                release.wait(10)
        thread = threading.Thread(target=holder, daemon=True)
        thread.start()
        held.wait(2)
        import core.routing.debug_bundle as db_mod
        old, db_mod.LOCK_WAIT = db_mod.LOCK_WAIT, 0.2
        try:
            path = create_bundle(engine, popt_cfg=self._cfg(), out_dir=self.tmp.name, debug_log=self.log)
        finally:
            db_mod.LOCK_WAIT = old
            release.set()
        with zipfile.ZipFile(path) as zf:
            self.assertIn('lock not free', zf.read('snapshot.json').decode())
            self.assertIn('holder', zf.read('threads.txt').decode())

    def test_thread_dump(self):
        self.assertIn(threading.current_thread().name, thread_dump())


class TestWatchdog(unittest.TestCase):
    def test_stall_reported_once_with_stack(self):
        engine = RoutingEngine(popt_handler=None)
        stop = threading.Event()
        engine._thread = threading.Thread(target=lambda: stop.wait(10), name='RoutingWorker', daemon=True)
        engine._thread.start()
        engine._running = True
        cap = _Capture()
        main = logging.getLogger('PoPT')
        main.addHandler(cap)
        try:
            engine._beat = time.monotonic() - 30
            engine._watchdog()
            engine._watchdog()
            engine._beat = time.monotonic()
            engine._watchdog()
        finally:
            main.removeHandler(cap)
            stop.set()
            engine._running = False
        texts = [r.getMessage() for r in cap.records]
        self.assertEqual(len(texts), 2)
        self.assertIn('stalled for 30 s', texts[0])
        self.assertIn('stop.wait', texts[0])
        self.assertIn('db.lock: free', texts[0])
        self.assertIn('--- MainThread', texts[0])          # all threads, not only the worker
        self.assertEqual(cap.records[0].levelname, 'ERROR')
        self.assertIn('runs again', texts[1])

    def test_watchdog_runs_in_its_own_thread(self):
        """NETROM-50: the core thread itself was blocked, so the core_task watchdog never ran."""
        engine = RoutingEngine(popt_handler=None)
        calls = []
        engine._running = True
        engine._watchdog = lambda: (calls.append(threading.current_thread().name),
                                    setattr(engine, '_running', False))
        with unittest.mock.patch('core.routing.engine.WATCHDOG_EVERY', 0.01):
            engine._watchdog_loop()
        self.assertEqual(len(calls), 1)

    def test_lock_owner_names_the_thread(self):
        from core.routing.engine import lock_owner
        engine = RoutingEngine(popt_handler=None)
        self.assertEqual(lock_owner(engine.db.lock), 'free')
        with engine.db.lock:
            self.assertIn(f'held by {threading.current_thread().name}', lock_owner(engine.db.lock))

    def test_slow_event(self):
        engine = RoutingEngine(popt_handler=None)
        engine._handle = lambda event: time.sleep(0.6)
        cap = _Capture()
        main = logging.getLogger('PoPT')
        main.addHandler(cap)
        try:
            engine._handle_timed(('rx', None))
        finally:
            main.removeHandler(cap)
        self.assertTrue(any('slow event rx' in r.getMessage() for r in cap.records))


if __name__ == '__main__':
    unittest.main()


class TestDebugCli(unittest.TestCase):
    def setUp(self):
        try:
            from test_routing_cli import make_node_cli, tnn_like_engine, FakeCfg as CliCfg
        except ImportError:
            from tests.test_routing_cli import make_node_cli, tnn_like_engine, FakeCfg as CliCfg
        self.make_cli, self.engine, self.CliCfg = make_node_cli, tnn_like_engine, CliCfg

    def tearDown(self):
        dl.LOG.configure({})

    def _run(self, cli, args=''):
        cli.set_parameter([a.encode() for a in args.split()] if args else [])
        return cli._command_set['ROUTING'][1]()

    def test_changes_need_sysop(self):
        from unittest.mock import MagicMock
        eng = self.engine()
        eng.admin = MagicMock()
        cli = self.make_cli(sysop=False, engine=eng)
        self.assertNotIn('Sysop login', self._run(cli, 'DEBUG'))      # display: everyone
        self.assertIn('Sysop login', self._run(cli, 'DEBUG L4 ON'))
        self.assertIn('Sysop login', self._run(cli, 'DEBUG BUNDLE'))
        eng.admin.debug_set.assert_not_called()

    def test_commands_call_admin(self):
        from unittest.mock import MagicMock, patch
        eng = self.engine()
        eng.admin = MagicMock()
        cli = self.make_cli(sysop=True, engine=eng)
        self.assertIn('Categories: link l3', self._run(cli, 'DEBUG'))
        self._run(cli, 'DEBUG L4 ON')
        eng.admin.debug_set.assert_called_with(categories=['l4'])
        self._run(cli, 'DEBUG ALL OFF')
        eng.admin.debug_set.assert_called_with(categories=[])
        self._run(cli, 'DEBUG FRAMES ON md7lnk test01')
        eng.admin.debug_set.assert_called_with(frames=True, frame_calls=['MD7LNK', 'TEST01'])
        self._run(cli, 'DEBUG FRAMES OFF')
        eng.admin.debug_set.assert_called_with(frames=False, frame_calls=[])
        self._run(cli, 'DEBUG ANON OFF')
        eng.admin.debug_set.assert_called_with(anonymize=False)
        self.assertIn('Syntax: ROUTING DEBUG', self._run(cli, 'DEBUG NOPE ON'))
        self.assertIn('Syntax: ROUTING DEBUG', self._run(cli, 'DEBUG L3'))
        with patch('core.routing.debug_bundle.create_bundle_async') as make:
            self.assertIn('popt_debug_', self._run(cli, 'DEBUG BUNDLE link drops at night'))
        make.assert_called_once()
        self.assertIn('link drops at night', make.call_args.kwargs['note'])

    def test_admin_debug_set_applies(self):
        from unittest.mock import MagicMock
        from core.routing.admin import RoutingAdmin
        cfg = self.CliCfg()
        admin = RoutingAdmin(MagicMock())
        admin._cfg = lambda: cfg
        admin.debug_set(categories=['l3', 'xx'], frames=True, frame_calls=['test01'])
        self.assertEqual(cfg.routing['debug']['categories'], ['l3'])
        self.assertEqual(cfg.routing['debug']['frame_calls'], ['TEST01'])
        self.assertEqual(cfg.saved, 1)
        self.assertTrue(dl.LOG.frames_on)
        self.assertTrue(dl.get('l3').isEnabledFor(logging.DEBUG))
        self.assertFalse(dl.get('l4').isEnabledFor(logging.DEBUG))


# flush() returns as soon as the saver thread is idle (event); the bound only matters on a loaded test host. With a
# bound of 2 s the saver thread could still be on its way after the mock of cfg_notices ended (notice lost).
FLUSH_WAIT = 30.0


class TestConfigSaver(unittest.TestCase):
    def setUp(self):
        try:
            from test_routing_cli import FakeCfg as CliCfg
        except ImportError:
            from tests.test_routing_cli import FakeCfg as CliCfg
        self.CliCfg = CliCfg

    def test_coalesces_and_flushes(self):
        from core.routing.config_saver import ConfigSaver
        gate = threading.Event()

        class SlowCfg:
            saved = 0

            def save_MAIN_CFG_to_file(self):
                gate.wait(FLUSH_WAIT)
                SlowCfg.saved += 1
        saver = ConfigSaver()
        cfg = SlowCfg()
        for _ in range(5):
            saver.request(cfg)
        self.assertFalse(saver.flush(0.05))
        gate.set()
        self.assertTrue(saver.flush(FLUSH_WAIT))
        self.assertLessEqual(SlowCfg.saved, 2)
        self.assertGreaterEqual(SlowCfg.saved, 1)

    def test_error_is_logged_not_raised(self):
        from core.routing.config_saver import ConfigSaver

        class BadCfg:
            def save_MAIN_CFG_to_file(self):
                raise OSError('disk full')
        cap = _Capture()
        logging.getLogger('PoPT').addHandler(cap)
        try:
            saver = ConfigSaver()
            saver.request(BadCfg())
            self.assertTrue(saver.flush(FLUSH_WAIT))
        finally:
            logging.getLogger('PoPT').removeHandler(cap)
        self.assertEqual(saver.failed, 1)
        self.assertTrue(any('disk full' in r.getMessage() for r in cap.records))

    def test_error_gives_a_system_notice(self):
        """CONFIG>NETROM-7: a failed save also goes to cfg_notices (stand-in module: works with and without
        cfg/cfg_notices in the tree)."""
        import sys
        import types
        from unittest import mock
        from core.routing.config_saver import ConfigSaver
        calls = []
        fake = types.ModuleType('cfg.cfg_notices')
        fake.add = lambda key, *args, throttle=None: calls.append((key, args, throttle)) or True

        class BadCfg:
            def save_MAIN_CFG_to_file(self):
                raise OSError('disk full')
        import cfg
        with mock.patch.dict(sys.modules, {'cfg.cfg_notices': fake}), mock.patch.object(cfg, 'cfg_notices', fake,
                                                                                         create=True):
            cap = _Capture()
            logging.getLogger('PoPT').addHandler(cap)
            try:
                saver = ConfigSaver()
                saver.request(BadCfg())
                self.assertTrue(saver.flush(FLUSH_WAIT))
            finally:
                logging.getLogger('PoPT').removeHandler(cap)
        self.assertEqual(calls, [('cfg_note_not_written', ('popt_cfg.popt (routing)', 'OSError'),
                                  ('write', 'routing'))])

    def test_admin_saves_async_only_in_worker(self):
        from unittest.mock import MagicMock
        from core.routing.admin import RoutingAdmin
        cfg = self.CliCfg()
        eng = MagicMock()
        admin = RoutingAdmin(eng)
        admin._cfg = lambda: cfg
        admin.set_alias('ABC')                 # caller thread: saved at once
        self.assertEqual(cfg.saved, 1)
        result = {}

        def worker():
            gate_cfg = cfg
            orig = gate_cfg.save_MAIN_CFG_to_file
            gate_cfg.save_MAIN_CFG_to_file = lambda: (time.sleep(0.3), orig())
            t0 = time.monotonic()
            admin.set_alias('XYZ')
            result['took'] = time.monotonic() - t0
            result['saved_now'] = cfg.saved
        eng._thread = threading.Thread(target=worker, name='RoutingWorker')
        eng._thread.start()
        eng._thread.join(5)
        self.assertLess(result['took'], 0.2)
        self.assertEqual(result['saved_now'], 1)
        self.assertEqual(cfg.routing['alias'], 'XYZ')       # in memory at once
        self.assertTrue(admin.saver.flush(2))
        self.assertEqual(cfg.saved, 2)


class TestLiveLogging(unittest.TestCase):
    """Status block, routing errors from the main log and sysop marks in routing.log."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = dl.RoutingDebugLog(os.path.join(self.tmp.name, 'routing.log'))
        self.log.env = set()
        self.log.configure({})
        self.log.start()

    def tearDown(self):
        self.log.stop()
        dl.LOG.configure({})
        self.tmp.cleanup()

    def text(self):
        self.log.flush()
        with open(self.log.path, encoding='utf-8') as f:
            return f.read()

    def test_status_min_limits(self):
        self.assertEqual(dl.normalize_debug_cfg({})['status_min'], 15)
        self.assertEqual(dl.normalize_debug_cfg({'status_min': 0})['status_min'], 0)
        self.assertEqual(dl.normalize_debug_cfg({'status_min': 99999})['status_min'], 1440)

    def test_routing_error_copied_with_traceback(self):
        main = logging.getLogger('PoPT')
        record = main.makeRecord('PoPT', logging.ERROR, os.path.join('core', 'routing', 'engine.py'), 42,
                                 'Routing worker error in event %s', ('rx',), None)
        main.handle(record)
        try:
            raise ValueError('boom')
        except ValueError:
            main.error('Uncaught exception in thread', exc_info=True)   # this test file: not routing
        text = self.text()
        self.assertIn('Routing.error: [PoPT engine.py:42] Routing worker error in event rx', text)
        self.assertNotIn('boom', text)

    def test_error_from_traceback_through_routing_code(self):
        from core.routing import route_check
        main = logging.getLogger('PoPT')
        try:
            route_check.RouteCheck.tick(None)       # fails inside core/routing/route_check.py
        except Exception:
            main.critical('Uncaught exception in thread RoutingWorker', exc_info=True)
        text = self.text()
        self.assertIn('Routing.error', text)
        self.assertIn('route_check.py', text)

    def test_routing_warning_not_doubled(self):
        dl.get('worker').error('worker problem')        # also forwarded to the main log
        self.assertEqual(self.text().count('worker problem'), 1)

    def test_mark(self):
        line = self.log.mark('  link   to TEST01 lost  ', by='MD1TES')
        self.assertEqual(line, '===== MARK MD1TES: link to TEST01 lost =====')
        self.assertIn('Routing.mark: ===== MARK MD1TES', self.text())

    def test_stop_removes_mirror(self):
        self.log.stop()
        self.assertNotIn(self.log._mirror, logging.getLogger('PoPT').handlers)
        self.log.start()


class TestStatusBlock(unittest.TestCase):
    def _engine(self):
        try:
            from test_routing_cli import tnn_like_engine
        except ImportError:
            from tests.test_routing_cli import tnn_like_engine
        return tnn_like_engine()

    def test_status_block(self):
        eng = self._engine()
        peer = eng.db.peers[0]
        peer.auto, peer.lock_export_all, peer.last_error = True, True, 'connect refused'
        with eng.db.lock:
            text = eng.status_block()
        lines = text.split('\n')
        self.assertTrue(lines[0].startswith('STATUS up 0h00m  links '))
        self.assertIn('budget ', lines[1])
        self.assertIn(peer.call, text)
        self.assertIn('auto lockexp "connect refused"', text)
        self.assertEqual(len(lines), 3 + len(eng.db.peers))

    def test_status_tick_interval(self):
        eng = self._engine()
        cap = _Capture()
        log = dl.get('status')
        log.addHandler(cap)
        try:
            dl.LOG.configure({'status_min': 15})
            eng._status_next = 0
            with eng.db.lock:
                eng._status_tick()
                eng._status_tick()                  # not due again for 15 min
            self.assertEqual(len(cap.records), 1)
            dl.LOG.configure({'status_min': 0})
            eng._status_next = 0
            with eng.db.lock:
                eng._status_tick()
            self.assertEqual(len(cap.records), 1)
        finally:
            log.removeHandler(cap)
            dl.LOG.configure({})


class TestDebugCliLive(TestDebugCli):
    def test_live_commands(self):
        from unittest.mock import MagicMock, patch
        eng = self.engine()
        eng.admin = MagicMock()
        cli = self.make_cli(sysop=False, engine=eng)
        for args in ('DEBUG MARK hallo', 'DEBUG STATUS 5', 'DEBUG SIZE 50 20', 'DEBUG STATUS NOW'):
            self.assertIn('Sysop login', self._run(cli, args))
        eng.admin.debug_set.assert_not_called()
        cli = self.make_cli(sysop=True, engine=eng)
        with patch.object(dl.LOG, 'mark', return_value='===== MARK X: hallo welt =====') as mark:
            self.assertIn('MARK X: hallo welt', self._run(cli, 'DEBUG MARK hallo welt'))
        self.assertEqual(mark.call_args.args[0], 'hallo welt')
        self._run(cli, 'DEBUG STATUS 5')
        eng.admin.debug_set.assert_called_with(status_min=5)
        self._run(cli, 'DEBUG SIZE 50 20')
        eng.admin.debug_set.assert_called_with(log_mb=50, log_files=20)
        self.assertIn('STATUS up', self._run(cli, 'DEBUG STATUS NOW'))
        self.assertIn('Syntax: ROUTING DEBUG', self._run(cli, 'DEBUG MARK'))
        self.assertIn('Status    : every', self._run(cli, 'DEBUG'))


class TestBundleRoutingLogsWhole(unittest.TestCase):
    def test_routing_log_not_cut(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = dl.RoutingDebugLog(os.path.join(tmp, 'routing.log'))
            with open(log.path, 'w') as f:
                f.write('FIRST LINE\n' + ('x' * 1000 + '\n') * 6000)     # ~6 MB, more than LOG_TAIL
            path = create_bundle(None, popt_cfg=FakeCfg(normalize_routing_cfg({})),
                                 out_dir=os.path.join(tmp, 'out'), debug_log=log, anonymize=False)
            with zipfile.ZipFile(path) as zf:
                data = zf.read('logs/routing.log').decode()
        self.assertTrue(data.startswith('FIRST LINE'))
