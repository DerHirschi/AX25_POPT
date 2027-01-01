"""S1 U8 (R51, KOORDINATION; proposal CORE>KOORDINATION-218): the Tk main window collects the core's UI events itself
(gui/guiMain/ui_events_tk.TkUiCollector) instead of the core's Tk adapter. Checked: the same window calls as the
adapter for every event kind, the handler only in the Tk thread, the order across threads, the time budget of one
round (no window jerk), the resync after lost events, APRS rx_time as epoch seconds, the core keeps the window's
subscription, the tasker drains before the core task. Tk-free (fake window)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import datetime
import inspect
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.events import KINDS, UiEvents
from gui.guiMain import ui_events_tk as ue
from log_assert import assert_no_logs


def in_thread(fnc):
    t = threading.Thread(target=fnc, name='worker')
    t.start()
    t.join(5)


class FakeGui:
    def __init__(self):
        self.calls = []
        self.core_state = {'dx_alarm': True}     # the snapshot core_state (CORE-103), None: no answer
        self.saves = []                          # the window has no UI client: the save over core_boot
        self.core_boot = SimpleNamespace(save_without_client=lambda: self.saves.append(1))

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        return lambda *a, **k: self.calls.append((name, a, k))


# one event of every kind (the fields of KINDS and the variants the adapter knows)
SAMPLES = [
    ('alarm', dict(name='dx', on=True)), ('alarm', dict(name='dx', on=False)),
    ('alarm', dict(name='bell', on=True, ch_id=3, text='hi')), ('alarm', dict(name='pms_mail', on=True)),
    ('sysmsg', dict(text='a', target='monitor')), ('sysmsg', dict(text='b', target='qso', ch_id=2)),
    ('channel_changed', dict(what='status')), ('channel_changed', dict(what='buttons')),
    ('channel_changed', dict(what='channel')),
    ('livepath', dict(ch_id=1, node='MD2ABC', port_id=0, path=['MD3DIG'])), ('livepath', dict(ch_id=1, reset=True)),
    ('port_block_hit', dict(port_id=1)),
    ('job_done', dict(name='x', ok=True, error='', id=1, tag='')),
    ('prp', dict(kind='init', uid='u1')), ('prp', dict(kind='remote_mon', uid='u1', data={'a': 1})),
    ('prp', dict(kind='response', uid='u1', data='ok')),
    ('aprs_monitor', dict(pack={'from': 'MD2ABC'})), ('aprs_tree', dict(tree='igate', pack={'from': 'MD2ABC'})),
    ('aprs_tree', dict(tree='digi', pack={})), ('aprs_tab', dict(tab='node', node='MD2ABC', obj=None)),
    ('aprs_tab', dict(tab='igate', call='MD2ABC')), ('aprs_msg', dict(pack={'from': 'MD2ABC'})),
    ('aprs_ais_changed', {}),
]


def _snapshots(test):
    """ ui_access.snapshot of the fake windows: core_state from gui.core_state """
    from gui.guiMain import ui_access
    patcher = mock.patch.object(ui_access, 'snapshot',
                                lambda gui, name: getattr(gui, 'core_state', None) if name == 'core_state' else None)
    patcher.start()
    test.addCleanup(patcher.stop)


class TestMapping(unittest.TestCase):
    def test_every_kind_has_a_handler(self):
        missing = [k for k in KINDS if not callable(getattr(ue.TkUiCollector, '_ev_' + k, None))]
        self.assertEqual(missing, [])
        self.assertEqual({k for k, _f in SAMPLES} | {'resync', 'save_all', 'snapshot_changed', 'cfg_changed',
                                                    'qso_new', 'mon_new', 'bbs_attach_changed',
                                                    'port_cfg_applied', 'bbs_changed', 'bbs_msg_saved',
                                                    'stats_ready', 'station_dump_done', 'boxmail_changed',
                                                    'notify_waiting', 'peer_ansi',
                                                    'cmd_log',                  # PRIO 184 c: test_gui_cmdlog_p184
                                                    'text_variant',             # b1: test_text_variant_p184
                                                    'pre_changed',              # A12: test_gui_pre_share_a12
                                                    'charset_auto'}, set(KINDS))    # GCV-55: test_charset_auto_gcv55

    def test_window_has_every_method(self):
        """ a renamed window method would show nothing without an error: they all exist on the main window """
        from gui.guiMain.guiMain import PoPT_GUI_Main
        missing = [m for m in ue.WINDOW_METHODS if not callable(getattr(PoPT_GUI_Main, m, None))]
        self.assertEqual(missing, [])

    def test_unknown_kind_logged_once(self):
        col = ue.TkUiCollector(FakeGui(), UiEvents())
        with self.assertLogs('PoPT', 'WARNING') as logs:
            col.handle('nope', {})
            col.handle('nope', {})
        self.assertEqual(len(logs.output), 1)


class TestThreadsAndOrder(unittest.TestCase):
    def setUp(self):
        self.events = UiEvents()
        self.gui = FakeGui()
        self.col = ue.TkUiCollector(self.gui, self.events)

    def test_foreign_events_wait_for_the_tk_round(self):
        seen = []
        self.col.handle = lambda k, f, h=self.col.handle: (seen.append(threading.current_thread().name), h(k, f))
        self.col.sub.handler = self.col.handle
        in_thread(lambda: self.events.publish('port_block_hit', port_id=1))
        self.assertEqual(self.gui.calls, [])
        self.assertEqual(self.col.drain(), 1)
        self.assertEqual(seen, [threading.current_thread().name])
        self.assertEqual([c[0] for c in self.gui.calls], ['set_port_block_warning'])

    def test_drain_from_another_thread_refused(self):
        in_thread(lambda: self.events.publish('sysmsg', text='x', target='monitor'))
        got = []
        with self.assertLogs('PoPT', 'ERROR'):
            in_thread(lambda: got.append(self.col.drain()))
        self.assertEqual(got, [0])
        self.assertEqual(self.gui.calls, [])

    def test_order_across_threads(self):
        """ alarm on from a worker, then off in the Tk thread: off wins; texts keep their publish order """
        in_thread(lambda: [self.events.publish('sysmsg', text=f'w{i}', target='monitor') for i in range(50)])
        in_thread(lambda: self.events.publish('alarm', name='pms_mail', on=True))
        self.events.publish('alarm', name='pms_mail', on=False)       # Tk thread, after the worker
        self.events.publish('sysmsg', text='tk', target='monitor')
        while self.col.drain():
            pass
        names = [c[0] for c in self.gui.calls]
        self.assertEqual(names[-3:], ['pmsMail_alarm', 'reset_pmsMail_alarm', 'sysMsg_to_monitor'])
        texts = [c[1][0] for c in self.gui.calls if c[0] == 'sysMsg_to_monitor']
        self.assertEqual(texts, [f'w{i}' for i in range(50)] + ['tk'])

    def test_one_round_keeps_its_budget(self):
        """ no window jerk: a flood is spread over rounds, nothing lost """
        slow = []
        self.gui.sysMsg_to_monitor = lambda text: (slow.append(text), time.sleep(0.002))
        in_thread(lambda: [self.events.publish('sysmsg', text=str(i), target='monitor') for i in range(300)])
        t0 = time.monotonic()
        first = self.col.drain()
        took = time.monotonic() - t0
        self.assertLess(first, 300)
        self.assertLess(took, ue.DRAIN_BUDGET_S + 0.02)
        rounds = 1
        while self.col.drain():
            rounds += 1
        self.assertEqual(slow, [str(i) for i in range(300)])
        self.assertGreater(rounds, 1)

    def test_close_unsubscribes(self):
        self.col.close()
        self.assertEqual(self.events.subscribers(), ())
        self.assertEqual(self.col.drain(), 0)


class TestResync(unittest.TestCase):
    def setUp(self):
        # the resync warning is throttled (log_throttled 'tk_ui_resync', 60 s): a fresh throttle per test, so an
        # earlier test in the same process cannot swallow the warning these tests expect (flake, DEV-GUI 1 of 5)
        from cfg import log_helpers
        patcher = mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())
        patcher.start()
        self.addCleanup(patcher.stop)
        _snapshots(self)

    def test_lost_events_read_the_state_again(self):
        events = UiEvents(maxlen=5)
        gui = FakeGui()
        col = ue.TkUiCollector(gui, events)
        with self.assertLogs('PoPT', 'WARNING'):
            in_thread(lambda: [events.publish('sysmsg', text=str(i), target='monitor') for i in range(20)])
            while col.drain():
                pass
        names = [c[0] for c in gui.calls]
        self.assertEqual(names.count('sysMsg_to_monitor'), 5)
        self.assertEqual(names[-3:], ['ch_status_update', 'conn_btn_update', 'dx_alarm'])    # core_state: True
        self.assertEqual(col.resyncs, 1)

    def test_dx_alarm_off_after_resync(self):
        gui = FakeGui()
        gui.core_state = {'dx_alarm': False}
        col = ue.TkUiCollector(gui, UiEvents())
        with self.assertLogs('PoPT', 'WARNING'):
            col.handle('resync', {'dropped': 3})
        self.assertEqual([c[0] for c in gui.calls], ['ch_status_update', 'conn_btn_update', 'reset_dx_alarm'])

    def test_window_without_core_api(self):
        """ no answer to core_state (or an older core without dx_alarm): the DX alarm stays as it is """
        gui = FakeGui()
        gui.core_state = None
        col = ue.TkUiCollector(gui, UiEvents())
        with self.assertLogs('PoPT', 'WARNING'):
            col.handle('resync', {'dropped': 1})
        self.assertEqual([c[0] for c in gui.calls], ['ch_status_update', 'conn_btn_update'])

    def test_resync_warning_throttled(self):
        """ a second resync within the throttle interval reads the state again, but logs nothing """
        gui = FakeGui()
        gui.core_state = {'state': 'running'}
        col = ue.TkUiCollector(gui, UiEvents())
        with self.assertLogs('PoPT', 'WARNING'):
            col.handle('resync', {'dropped': 1})
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            col.handle('resync', {'dropped': 2})
        self.assertEqual([c[0] for c in gui.calls], ['ch_status_update', 'conn_btn_update'] * 2)

    def test_resync_does_not_ask_the_core_itself(self):
        """ S2 (KOORDINATION>GUI-182): the DX alarm comes from the snapshot, not from api.get_dxAlarm """
        src = inspect.getsource(ue.TkUiCollector._ev_resync)
        self.assertNotIn('get_dxAlarm', src)
        self.assertNotIn('_popt_handler', src)
        self.assertIn("'core_state'", src)


class TestAprsTime(unittest.TestCase):
    def test_epoch_becomes_datetime(self):
        ts = 1798800000
        pack = ue.aprs_pack({'from': 'MD2ABC', 'rx_time': ts})
        self.assertEqual(pack['rx_time'], datetime.datetime.fromtimestamp(ts))
        now = datetime.datetime.now()
        self.assertIs(ue.aprs_pack({'rx_time': now})['rx_time'], now)
        self.assertNotIn('rx_time', ue.aprs_pack({'rx_time': 1e30}))
        self.assertEqual(ue.aprs_pack(None), {})

    def test_monitor_gets_datetime_and_a_copy(self):
        got = []
        mon = SimpleNamespace(pack_to_mon=got.append)
        gui = FakeGui()
        gui.get_ais_mon_gui = lambda: mon
        sent = {'from': 'MD2ABC', 'rx_time': 1798800000.5}
        ue.TkUiCollector(gui, UiEvents()).handle('aprs_monitor', {'pack': sent})
        self.assertIsInstance(got[0]['rx_time'], datetime.datetime)
        self.assertIsInstance(sent['rx_time'], float)       # the published pack stays as it was


class TestCoreKeepsTheWindowsSubscription(unittest.TestCase):
    def core(self):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        core.ui_events = UiEvents()
        core._gui = None
        core._security = SimpleNamespace(load_problems=[])
        return core

    def test_no_tk_adapter_with_an_own_subscription(self):
        core = self.core()
        gui = FakeGui()
        col = ue.TkUiCollector(gui, core.ui_events)
        gui.ui_event_sub = col.sub
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            core.set_gui(gui)
            core.set_gui(gui)
        self.assertEqual(core.ui_events.subscribers(), (col.sub,))
        self.assertIs(core._ui_tk_sub, col.sub)
        self.assertTrue(core._ui_save_all())                # the window handles save_all
        core.ui_events.publish('alarm', name='dx', on=True)
        # published in the Tk thread: delivered at once, in publish order (save_all first)
        self.assertEqual([c[0] for c in gui.calls], ['add_save_all_data_task', 'dx_alarm'])
        self.assertEqual(gui.saves, [1])        # the fake declined it and has no UI client: over core_boot
        core._unsubscribe_tk()
        self.assertEqual(core.ui_events.subscribers(), ())

    def test_window_without_subscription_then_with_one(self):
        core = self.core()
        core.set_gui(FakeGui())                             # no own subscription: no events (U8b: no adapter)
        self.assertIsNone(core._ui_tk_sub)
        gui = FakeGui()
        gui.ui_event_sub = ue.TkUiCollector(gui, core.ui_events).sub
        core.set_gui(gui)
        self.assertEqual(core.ui_events.subscribers(), (gui.ui_event_sub,))


class TestTasker(unittest.TestCase):
    def test_events_before_the_core_task(self):
        from gui.guiMain.guiMain_Tasker import GuiTasker
        order = []
        t = GuiTasker.__new__(GuiTasker)
        from gui.guiMain.core_boot import CoreBoot
        t._core_boot = CoreBoot(SimpleNamespace(popt_core_task=lambda: order.append('core')))
        t._gui_root = SimpleNamespace(ui_collector=SimpleNamespace(drain=lambda: order.append('events') or 1),
                                      toplevel_manager=SimpleNamespace(tasker_prio=lambda: False))
        t._monitor_task = lambda: False
        t._logTag = ''
        t._core_t_delta = 0.0
        t._tasker_prio()
        self.assertEqual(order, ['events', 'core'])

    def test_guimain_subscribes_before_set_gui(self):
        """ architecture probe (U8f): gui/ subscribes itself, before the core gets the window """
        from gui.guiMain import guiMain
        src = inspect.getsource(guiMain.PoPT_GUI_Main)
        self.assertLess(src.index('self.ui_event_sub ='), src.index('self.core_boot.attach(self)'))
        self.assertIn('TkUiCollector', inspect.getsource(guiMain))


if __name__ == '__main__':
    unittest.main()
