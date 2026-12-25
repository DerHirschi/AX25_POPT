"""
S1 U1-U3 (R51): core_api, connection_manager and popt_core publish UI events instead of calling the Tk window.

Each probe runs the real bus with the Tk window's collector (U8) on a fake window, so it shows the window still gets the same calls
(subscribed in the test thread: delivered at once, like the direct call before). From another thread the calls wait
for the owner's drain. Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from core.connection_manager import ConnectionManager
from core.core_api import CoreAPI
from core.popt_core import PoPTCore
from core.ui_port import UiEvents
from gui.guiMain.core_boot import CoreBoot
from ui_tk_fakes import attach_window, tk_subscribe


class _Window:
    """ records every call by method name """
    ALARMS = ('dx_alarm', 'reset_dx_alarm', 'set_aprsMail_alarm', 'reset_aprsMail_alarm', 'pmsMail_alarm',
              'reset_pmsMail_alarm', 'pmsFwd_alarm', 'reset_pmsFwd_alarm', 'tracer_alarm', 'reset_tracer_alarm',
              'set_diesel', 'reset_diesel', 'reset_noty_bell_alarm', 'ch_status_update', 'conn_btn_update')

    def __init__(self):
        self.calls = []
        # like PoPT_GUI_Main: without UI client a declined save_all goes over core_boot (KOORDINATION>GUI-181)
        self.core_boot = CoreBoot(None)
        for name in self.ALARMS:
            setattr(self, name, (lambda n: (lambda *a, **kw: self.calls.append((n, a, kw))))(name))

    def set_noty_bell(self, ch_id, msg=''):
        self.calls.append(('set_noty_bell', (ch_id, msg), {}))

    def sysMsg_to_monitor(self, var):
        self.calls.append(('sysMsg_to_monitor', (var,), {}))

    def sysMsg_to_qso(self, data, ch_index):
        self.calls.append(('sysMsg_to_qso', (), dict(data=data, ch_index=ch_index)))

    def add_LivePath_plot(self, node, ch_id, port_id, path=None):
        self.calls.append(('add_LivePath_plot', (), dict(node=node, ch_id=ch_id, port_id=port_id, path=path)))

    def resetHome_LivePath_plot(self, ch_id):
        self.calls.append(('resetHome_LivePath_plot', (), dict(ch_id=ch_id)))

    def remote_monitor_update_gui(self, ax25pack, remote_uid):
        self.calls.append(('remote_monitor_update_gui', (ax25pack, remote_uid), {}))

    def prp_response_update(self, resp, remote_uid):
        self.calls.append(('prp_response_update', (resp, remote_uid), {}))

    def add_save_all_data_task(self):
        self.calls.append(('add_save_all_data_task', (), {}))
        return True

    def names(self):
        return [c[0] for c in self.calls]


def _bus(win):
    events = UiEvents()
    sub = tk_subscribe(events, win)
    return events, sub


def _api(events):
    api = CoreAPI.__new__(CoreAPI)
    handler = SimpleNamespace(ui_events=events, get_dx_mode=lambda: None, get_automation=lambda: None,
                              get_all_connections=lambda: {})
    api._popt_handler = handler
    api._gui = lambda: None         # the window is reached only through the bus
    api._mh = lambda: None
    api._aprs = lambda: None
    api._no_automation_logged = True
    return api


class TestU1CoreApi(unittest.TestCase):
    def setUp(self):
        self.win = _Window()
        self.events, self.sub = _bus(self.win)
        self.api = _api(self.events)
        p = mock.patch('core.core_api.notify')
        self.notify = p.start()
        self.addCleanup(p.stop)
        self.notify.station_alarm_subscribed.return_value = True
        self.notify.get_notify.return_value = None

    def test_every_alarm_on_and_off(self):
        cases = (
            (self.api.set_dxAlarm, 'dx_alarm', 'reset_dx_alarm'),
            (self.api.set_aprsMailAlarm_PH, 'set_aprsMail_alarm', 'reset_aprsMail_alarm'),
            (self.api.set_pmsMailAlarm, 'pmsMail_alarm', 'reset_pmsMail_alarm'),
            (self.api.set_pmsFwdAlarm, 'pmsFwd_alarm', 'reset_pmsFwd_alarm'),
            (self.api.set_tracerAlarm, 'tracer_alarm', 'reset_tracer_alarm'),
            (self.api.set_diesel, 'set_diesel', 'reset_diesel'),
        )
        for fnc, on, off in cases:
            with self.subTest(on):
                self.win.calls.clear()
                fnc(True)
                fnc(False)
                self.assertEqual(self.win.names(), [on, off])

    def test_bell_with_channel_and_text(self):
        self.api.set_noty_bell_PH(3, 'MD2ABC rings')
        self.api.reset_noty_bell_PH()
        self.assertEqual(self.win.calls[0], ('set_noty_bell', (3, 'MD2ABC rings'), {}))
        self.assertEqual(self.win.names()[1], 'reset_noty_bell_alarm')

    def test_bell_reset_waits_while_a_channel_still_rings(self):
        self.api._popt_handler.get_all_connections = lambda: {2: SimpleNamespace(noty_bell=True)}
        self.api.reset_noty_bell_PH()
        self.assertEqual(self.win.calls, [])

    def test_sysmsg_to_monitor(self):
        self.api.sysmsg_to_gui('Closing BBS')
        self.assertEqual(self.win.calls, [('sysMsg_to_monitor', ('Closing BBS',), {})])

    def test_from_another_thread_waits_for_the_owner(self):
        th = threading.Thread(target=self.api.set_tracerAlarm, args=(True,))
        th.start()
        th.join(5)
        self.assertEqual(self.win.calls, [])
        self.events.drain_owned()
        self.assertEqual(self.win.names(), ['tracer_alarm'])

    def test_no_bus_no_error(self):
        self.api._popt_handler.ui_events = None
        self.api.set_diesel(True)
        self.api.sysmsg_to_gui('x')


class _Sound:
    def __init__(self):
        self.conn = self.disco = 0

    def new_conn_sound(self):
        self.conn += 1

    def disco_sound(self):
        self.disco += 1

    def sprech(self, text, wait=True):
        return True


def _manager(events, gui):
    cm = ConnectionManager.__new__(ConnectionManager)
    cm._gui = lambda: gui
    cm._sound = lambda: cm.sound
    cm.sound = _Sound()
    cm.l4_sessions = {}
    cm._popt_handler = SimpleNamespace(ui_events=events, port_manager=SimpleNamespace(ax25_ports={}),
                                       api=SimpleNamespace(reset_noty_bell_PH=mock.Mock()),
                                       handle_prp_response=mock.Mock())
    cm.update_conn_history = lambda conn, disco=False: None
    return cm


def _conn(ch=2, **kw):
    attrs = dict(to_call_str='MD3ABC', ch_index=ch, via_calls=['MD4DIG'], is_incoming_connection=True, port_id=1,
                 my_call_str='MD1XYZ', uid='MD1XYZ:MD3ABC', noty_bell=False, LINK_Connection=None, is_link=False,
                 is_digi=False, bbs_connection=None, l3_link=None, cli_type='USER',
                 send_sys_Msg_to_gui=mock.Mock())
    attrs.update(kw)
    return SimpleNamespace(**attrs)


class TestU2ConnectionManager(unittest.TestCase):
    def setUp(self):
        self.win = _Window()
        self.events, self.sub = _bus(self.win)
        self.cm = _manager(self.events, self.win)

    def test_accept_new_connection(self):
        self.cm.accept_new_connection(_conn())
        self.assertEqual(self.win.calls[0], ('add_LivePath_plot', (),
                                             dict(node='MD3ABC', ch_id=2, port_id=1, path=['MD4DIG'])))
        self.assertEqual(self.win.names()[1:], ['ch_status_update', 'conn_btn_update'])
        self.assertEqual(self.cm.sound.conn, 1)

    def test_end_connection(self):
        with mock.patch('core.connection_manager.LOG_BOOK'):
            self.cm.end_connection(_conn(noty_bell=True))
        self.assertEqual(self.win.calls[0], ('sysMsg_to_qso', (),
                                             dict(data='*** Disconnected fm MD3ABC', ch_index=2)))
        self.assertEqual(self.win.names()[1:], ['resetHome_LivePath_plot', 'ch_status_update', 'conn_btn_update'])
        self.assertEqual(self.cm.sound.disco, 1)
        self.cm._popt_handler.api.reset_noty_bell_PH.assert_called_once_with()
        self.cm._popt_handler.handle_prp_response.assert_called_once_with('', 'MD1XYZ:MD3ABC')

    def test_end_on_channel_0_shows_nothing(self):
        with mock.patch('core.connection_manager.LOG_BOOK'):
            self.cm.end_connection(_conn(ch=0))
        self.assertEqual(self.win.calls, [])

    def test_without_window_no_sound_and_no_error(self):
        cm = _manager(UiEvents(), None)
        cm.accept_new_connection(_conn())
        with mock.patch('core.connection_manager.LOG_BOOK'):
            cm.end_connection(_conn())
        self.assertEqual((cm.sound.conn, cm.sound.disco), (0, 0))

    def test_button_refresh_after_a_twin_repair(self):
        self.cm._gui_conn_btn_update()
        self.assertEqual(self.win.names(), ['conn_btn_update'])


def _core(win):
    core = PoPTCore.__new__(PoPTCore)
    core.ui_events = UiEvents()
    core._gui = win
    attach_window(core, win)
    return core


class TestU3PoptCore(unittest.TestCase):
    def setUp(self):
        self.win = _Window()
        self.core = _core(self.win)

    def test_prp_response_and_remote_monitor(self):
        self.core.handle_prp_response('LOGIN', 'MD5ABC:MD1XYZ')
        self.core.handle_remote_monitor_rx({'port': 1}, 'MD5ABC:MD1XYZ')
        self.assertEqual(self.win.calls, [('prp_response_update', ('LOGIN', 'MD5ABC:MD1XYZ'), {}),
                                          ('remote_monitor_update_gui', ({'port': 1}, 'MD5ABC:MD1XYZ'), {})])

    def test_prp_without_window_dropped_quietly(self):
        core = PoPTCore.__new__(PoPTCore)
        core.ui_events = UiEvents()
        core._gui = None
        core.handle_prp_response('LOGIN', 'MD5ABC:MD1XYZ')     # no error, nothing to deliver

    def test_save_all_while_the_window_collects(self):
        self.assertTrue(self.core._ui_save_all())
        self.assertEqual(self.win.names(), ['add_save_all_data_task'])

    def test_save_all_window_declines_collector_requests_the_config_once(self):
        self.win.add_save_all_data_task = lambda: False         # quitting window
        with mock.patch('cfg.popt_config.POPT_CFG.request_save') as req:
            self.assertTrue(self.core._ui_save_all())
            self.core._ui_save_all()
        self.assertEqual(req.call_count, 2)                      # one per autosave, as before

    def test_save_all_window_saves_no_request_from_the_collector(self):
        with mock.patch('cfg.popt_config.POPT_CFG.request_save') as req:
            self.core._ui_save_all()
        req.assert_not_called()

    def test_save_all_after_unsubscribe_saves_the_config_here(self):
        self.core._unsubscribe_tk()
        self.assertFalse(self.core._ui_save_all())
        self.assertEqual(self.win.calls, [])

    def test_save_all_without_bus(self):
        core = PoPTCore.__new__(PoPTCore)
        self.assertFalse(core._ui_save_all())


if __name__ == '__main__':
    unittest.main()
