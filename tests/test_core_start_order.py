"""Start order of PoPTCore.__init__ (DEV-Core/berichte/STARTREIHENFOLGE_CORE.md):
P0 - every late part reads as None from the first line on (no AttributeError for early askers),
P1 - the routing engine is built before LocalConverse and the ports and started after the ports.
The heavy parts are replaced by recorders; the order of the real __init__ is what is tested."""
import threading
import unittest
from contextlib import ExitStack
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import popt_core
from core.popt_core import PoPTCore, CORE_PART_SLOTS

GETTERS = ('get_routing_engine', 'get_core_tasker', 'get_aprs_ais', 'get_bbs', 'get_GPIO', 'get_sensors',
           'get_automation', 'get_security', 'get_notify', 'get_ext_process', 'get_loConverse',
           'get_mcast_server', 'get_scheduled_tasker', 'get_MH', 'get_database', 'get_statistics',
           'get_db_nightjob', 'get_qso_store', 'get_gui')

# module level names in core.popt_core that build a part (class or factory)
BUILDERS = ('SQL_Database', 'StatisticsHub', 'DbNightJob', 'MH', 'ThreadManager', 'PortManager', 'CoreAPI',
            'ConnectionManager', 'PipeManager', 'PoPTSchedule_Tasker', 'ax25Multicast', 'LocalConverse',
            'CliMonitorManager', 'RoutingEngine', 'create_security', 'install_security', 'create_notify',
            'install_notify', 'create_ext_process', 'start_port_relink', 'poptGPIO_main', 'SensorManager',
            'default_sources', 'AutomationManager', 'PoPTCoreTasker', 'prune_logs_at_start', '_load_sound',
            # starts a thread on the (mock) MH: unmocked it polled the MagicMock every second until the end of
            # the run and let the cyclic GC free Tk objects of GUI tests in its thread (TK-GC1)
            'start_conn_hist_worker',
            # R48: the peer_params writer thread, same reason
            'start_peer_params_writer',
            # P99: the receive quality thread on the (mock) manager, same reason
            'start_rx_quality',
            # P99 B: the GPIO edge input thread, same reason
            'start_edge_inputs',
            # P99 (2) step 2: the timing automatic thread (after the port init), same reason
            'start_timing_auto')


def _read(core, getter):
    """ get_MH and get_core_tasker are properties, the others methods """
    if isinstance(getattr(PoPTCore, getter), property):
        return getattr(core, getter)
    return getattr(core, getter)()


class _Recorder:
    """ Builds a mock per call and notes the order; optional hook(core) runs at build time """

    def __init__(self, order, hooks):
        self.order = order
        self.hooks = hooks

    def make(self, name):
        def build(*args, **kwargs):
            self.order.append(name)
            hook = self.hooks.get(name)
            if hook is not None:
                core = args[0] if args and isinstance(args[0], PoPTCore) else None
                hook(core)
            return mock.MagicMock(name=name)
        return build


def _run_init(hooks=None, gui_app=False):
    order, hooks = [], dict(hooks or {})
    rec = _Recorder(order, hooks)
    core = PoPTCore.__new__(PoPTCore)
    with ExitStack() as stack:
        for name in BUILDERS:
            stack.enter_context(mock.patch.object(popt_core, name, side_effect=rec.make(name)))
        for meth in ('_init_DB', 'init_aprs_ais', '_init_bbs', '_start_web'):
            stack.enter_context(mock.patch.object(PoPTCore, meth,
                                                  lambda self, *a, _m=meth, **k: order.append(_m)))
        stack.enter_context(mock.patch.object(popt_core, 'MAX_PORTS', 2))
        stack.enter_context(mock.patch.object(popt_core.logger, 'info'))
        # USERDB-149: start_peer_params (imported inside PoPTCore._start_peer_params, so not in BUILDERS) starts
        # the C4 PacLen thread; on the mock DB it mostly ended at once, under load it was still alive at the check
        stack.enter_context(mock.patch('UserDB.peer_params.start_peer_params',
                                       side_effect=lambda *a, **k: mock.MagicMock(name='start_peer_params')))
        PoPTCore.__init__(core, gui_app=gui_app)
    return core, order


class TestNoThreadLeft(unittest.TestCase):
    """ TK-GC1: the mocked __init__ must not leave a thread of the core running after the test """

    def test_init_starts_no_thread(self):
        before = set(threading.enumerate())
        for gui_app in (False, True):
            _run_init(gui_app=gui_app)
        left = [t.name for t in threading.enumerate() if t not in before and t.is_alive()]
        self.assertEqual(left, [])


class TestSlots(unittest.TestCase):
    """ P0 """

    def test_getters_return_none_before_the_parts_are_built(self):
        seen = {}

        def first_part(core):           # SQL_Database is the very first part that gets the core
            for getter in GETTERS:
                seen[getter] = _read(core, getter)
        _run_init({'SQL_Database': first_part})
        self.assertEqual(seen, {g: None for g in GETTERS})

    def test_slots_cover_all_private_parts_read_by_getters(self):
        for getter in GETTERS:
            core = PoPTCore.__new__(PoPTCore)
            for name in CORE_PART_SLOTS:
                setattr(core, name, None)
            self.assertIsNone(_read(core, getter), getter)


class TestOrder(unittest.TestCase):
    """ P1 """

    def test_engine_built_before_converse_and_ports_started_after_ports(self):
        core, order = _run_init()
        self.assertLess(order.index('RoutingEngine'), order.index('LocalConverse'))
        self.assertLess(order.index('RoutingEngine'), order.index('PoPTSchedule_Tasker'))
        engine = core._routing_engine
        self.assertTrue(engine.start.called)
        # ports: init_port() runs on the PortManager mock, the engine start comes after it
        calls = [c[0] for c in core.port_manager.mock_calls] + [c[0] for c in engine.mock_calls]
        self.assertIn('init_port', calls)

    def test_engine_start_after_port_init(self):
        events = []
        core = PoPTCore.__new__(PoPTCore)

        def pm_build(*a, **k):
            pm = mock.MagicMock(name='PortManager')
            pm.init_port.side_effect = lambda **kw: events.append(('port', kw.get('port_id')))
            return pm

        def eng_build(*a, **k):
            eng = mock.MagicMock(name='RoutingEngine')
            eng.start.side_effect = lambda: events.append(('engine_start', None))
            return eng
        with ExitStack() as stack:
            for name in BUILDERS:
                if name in ('PortManager', 'RoutingEngine'):
                    continue
                stack.enter_context(mock.patch.object(popt_core, name))
            stack.enter_context(mock.patch.object(popt_core, 'PortManager', side_effect=pm_build))
            stack.enter_context(mock.patch.object(popt_core, 'RoutingEngine', side_effect=eng_build))
            for meth in ('_init_DB', 'init_aprs_ais', '_init_bbs', '_start_web'):
                stack.enter_context(mock.patch.object(PoPTCore, meth, lambda self, *a, **k: None))
            stack.enter_context(mock.patch.object(popt_core, 'MAX_PORTS', 2))
            stack.enter_context(mock.patch.object(popt_core.logger, 'info'))
            PoPTCore.__init__(core, gui_app=False)
        self.assertEqual(events, [('port', 0), ('port', 1), ('engine_start', None)])

    def test_aprs_before_ports_bbs_after(self):
        """ P2: the APRS receiver exists before the first port runs; BBS stays after the ports """
        events = []
        core = PoPTCore.__new__(PoPTCore)

        def pm_build(*a, **k):
            pm = mock.MagicMock(name='PortManager')
            pm.init_port.side_effect = lambda **kw: events.append('port%s' % kw.get('port_id'))
            return pm
        with ExitStack() as stack:
            for name in BUILDERS:
                if name != 'PortManager':
                    stack.enter_context(mock.patch.object(popt_core, name))
            stack.enter_context(mock.patch.object(popt_core, 'PortManager', side_effect=pm_build))
            for meth in ('_init_DB', 'init_aprs_ais', '_init_bbs', '_start_web'):
                stack.enter_context(mock.patch.object(PoPTCore, meth,
                                                      lambda self, *a, _m=meth, **k: events.append(_m)))
            stack.enter_context(mock.patch.object(popt_core, 'MAX_PORTS', 2))
            stack.enter_context(mock.patch.object(popt_core.logger, 'info'))
            PoPTCore.__init__(core, gui_app=False)
        self.assertLess(events.index('init_aprs_ais'), events.index('port0'))
        self.assertLess(events.index('port1'), events.index('_init_bbs'))

    def test_converse_sees_the_engine_at_build_time(self):
        seen = []
        _run_init({'LocalConverse': lambda core: seen.append(core.get_routing_engine())})
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])


class TestConverseWithoutGuard(unittest.TestCase):
    """ The real LocalConverse with its efece144 guard switched off: built after the engine (P1),
    it gets the node call without an AttributeError """

    def test_node_call_from_engine(self):
        from cli.LocalConverse import LocalConverse
        engine = mock.MagicMock(node_call='MD1ABC-5')
        core = PoPTCore.__new__(PoPTCore)
        for name in CORE_PART_SLOTS:
            setattr(core, name, None)
        core._routing_engine = engine
        with mock.patch.object(LocalConverse, '_routing_ready', lambda self: True):
            conv = LocalConverse(core)
            self.assertEqual(conv._node_call(), 'MD1ABC-5')

    def test_without_p1_the_guard_was_needed(self):
        """ Counter-check: with the engine slot missing (old order) the unguarded call raises """
        core = PoPTCore.__new__(PoPTCore)
        with self.assertRaises(AttributeError):
            core.get_routing_engine()
        for name in CORE_PART_SLOTS:            # P0: same moment, now None instead of an error
            setattr(core, name, None)
        self.assertIsNone(core.get_routing_engine())


if __name__ == '__main__':
    unittest.main()


class TestNetInventoryStart(unittest.TestCase):
    """ PRIO 63 B2 (DEV-UserDB): the net inventory starts right after the routing engine; it never stops the
    core start (module missing, switched off, error) """

    def test_started_after_routing_engine(self):
        events = []
        core = PoPTCore.__new__(PoPTCore)

        def engine_build(*a, **k):
            eng = mock.MagicMock(name='RoutingEngine')
            eng.start.side_effect = lambda: events.append('routing_start')
            return eng
        with ExitStack() as stack:
            for name in BUILDERS:
                if name != 'RoutingEngine':
                    stack.enter_context(mock.patch.object(popt_core, name))
            stack.enter_context(mock.patch.object(popt_core, 'RoutingEngine', side_effect=engine_build))
            for meth in ('_init_DB', 'init_aprs_ais', '_init_bbs', '_start_web'):
                stack.enter_context(mock.patch.object(PoPTCore, meth, lambda self, *a, **k: None))
            stack.enter_context(mock.patch.object(
                PoPTCore, '_start_net_inventory', lambda self: events.append('net_inventory') or 'INV'))
            stack.enter_context(mock.patch.object(popt_core, 'MAX_PORTS', 1))
            stack.enter_context(mock.patch.object(popt_core.logger, 'info'))
            PoPTCore.__init__(core, gui_app=False)
        self.assertEqual(events.index('net_inventory'), events.index('routing_start') + 1)
        self.assertEqual(core._net_inventory, 'INV')
        self.assertIn('_net_inventory', CORE_PART_SLOTS)

    def _core(self):
        core = PoPTCore.__new__(PoPTCore)
        core._shutdown = object()
        return core

    def test_module_missing_gives_none(self):
        with mock.patch.dict('sys.modules', {'core.net_inventory.runtime': None}):
            self.assertIsNone(self._core()._start_net_inventory())

    def test_start_args_and_error(self):
        core = self._core()
        mod = mock.MagicMock()
        mod.start_net_inventory.return_value = 'INV'
        with mock.patch.dict('sys.modules', {'core.net_inventory': mock.MagicMock(runtime=mod),
                                             'core.net_inventory.runtime': mod}):
            self.assertEqual(core._start_net_inventory(), 'INV')
            mod.start_net_inventory.assert_called_once_with(core, core._shutdown)
            mod.start_net_inventory.side_effect = RuntimeError('db')
            with mock.patch.object(popt_core.logger, 'error') as err:
                self.assertIsNone(core._start_net_inventory())
            err.assert_called_once()
