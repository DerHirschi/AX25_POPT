import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Fern-GUI S2 Auftrag 3 (DEV-GUI-2): the connect dialog talks to the core only through the facade - snapshot
'ports', queries 'free_ssids' / 'mh_axip', commands 'userdb.set_axip' / 'chan.connect' and their job_done.
Behaviour for the user unchanged: success closes the dialog and stores the history, a failure shows the core's
message in the QSO and keeps the dialog open. Fake facade (tests/fake_ui_client), calls MD<n>xxx, RFC 5737."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui import guiNewConnWin as nc
from gui.guiMain import guiMain_ToplevelManager as tlm
from tests.fake_ui_client import FakeUiClient, patch_client_of

PORTS = {
    0: {'port_id': 0, 'name': 'KISS0', 'type': 'KISSSER', 'running': True},
    1: {'port_id': 1, 'name': 'TEL1', 'type': 'TELNET', 'running': True},                    # virtual by type
    2: {'port_id': 2, 'name': 'AXIP2', 'type': 'AXIP', 'running': True},
    3: {'port_id': 3, 'name': 'EMU3', 'type': 'KISSTCP', 'running': True, 'virtual': True},  # virtual by flag
}


class TestRadioPorts(unittest.TestCase):
    def test_virtual_ports_left_out_sorted(self):
        self.assertEqual(nc.radio_port_rows(PORTS), [0, 2])
        self.assertEqual(nc.radio_port_rows({}), [])
        self.assertEqual(nc.radio_port_rows(None), [])


class TestFacadeNames(unittest.TestCase):
    """ every query and command the three windows of order 3 use is registered in the real facade (DEV-Core) """
    def test_registered(self):
        from core.ui_port import commands, queries
        import core.ui_port.conn_port      # noqa: F401  registers its queries and commands
        import core.ui_port.dualport       # noqa: F401
        for name in ('ports', 'free_ssids', 'mh_axip', 'chan_priv', 'port_groups', 'dualport_monitor'):
            self.assertIn(name, queries.QUERIES, name)
        for name in ('chan.connect', 'userdb.set_axip', 'chan.priv_login', 'portgroup.monitor_clear'):
            self.assertIn(name, commands.COMMANDS, name)


class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.tk_root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        self.tk_root.withdraw()
        self.addCleanup(self.tk_root.destroy)
        self.ui = FakeUiClient(queries={'ports': PORTS, 'free_ssids': lambda call: [0, 1, 7] if call else [],
                                        'mh_axip': lambda call: ['', 0]})        # a list, as over JSON
        self.qso, self.status = [], []
        self.root = SimpleNamespace(main_win=self.tk_root, style=None, get_ui_client=lambda: self.ui,
                                    get_PH_mainGUI=lambda: None,     # ToplevelManager (DEV-GUI) only
                                    connect_history={}, channel_index=1,
                                    guiChannels=SimpleNamespace(get_free_channel=lambda _i: 2,
                                                                get_all_free_channels=lambda: [2, 3]),
                                    sysMsg_to_qso=lambda text, ch: self.qso.append((text, ch)),
                                    sysMsg_to_monitor=lambda text: self.qso.append((text, None)),
                                    ch_status_update=lambda: self.status.append(1))
        patch_client_of(self)                           # S3.4b: the dialog goes over ui_access
        self.tm = tlm.ToplevelManager(self.root)
        self.root.toplevel_manager = self.tm
        p = mock.patch.object(nc.POPT_CFG, 'get_stationCalls_fm_port',
                              side_effect=lambda pid: {0: ['MD1XYZ', 'MD2XYZ'], 2: ['MD3XYZ']}.get(pid, []))
        p.start()
        self.addCleanup(p.stop)

    def open(self):
        self.tm.open_new_conn_win()
        return self.tm.new_conn_win

    def test_port_buttons_and_own_calls_from_the_facade(self):
        win = self.open()
        self.assertEqual(sorted(win._port_btn), [0, 2])
        self.assertEqual(win._port_btn[2].cget('text'), '2 AXIP2')         # PRIO 142: 'Nr Name' in full
        self.assertEqual(win._own_call_var.get(), 'MD1XYZ')
        self.assertIn(('free_ssids', {'call': 'MD1XYZ'}), self.ui.asked)
        win._set_port_index(2)
        self.assertEqual(win._own_call_var.get(), 'MD3XYZ')
        self.assertEqual(str(win._ax_ip_ip[1].cget('state')), 'normal')
        win.destroy_win()

    def test_connect_success_closes_and_stores_history(self):
        win = self.open()
        win._call_txt_inp_var.set('md5xyz md6dig')
        win._own_ssid_var.set('7')
        win._process_new_conn_win()
        win._process_new_conn_win()                     # second press while waiting: no second connect
        self.assertEqual(self.ui.calls_named('chan.connect'), [
            {'ch_id': 2, 'dest_call': 'MD5XYZ', 'own_call': 'MD1XYZ-7', 'via': ['MD6DIG'], 'port_id': 0,
             'axip_host': '', 'axip_port': 0}])
        self.assertTrue(win.winfo_exists())             # open until job_done
        self.ui.finish(ok=True)
        win._poll_ui()
        self.assertFalse(win.winfo_exists())
        self.assertIsNone(self.tm.new_conn_win)
        self.assertEqual(self.status, [1])
        hist = self.root.connect_history['MD5XYZ MD6DIG']
        self.assertEqual((hist['own_call'], hist['ssid'], hist['dest_call'], hist['port_id']), ('MD1XYZ', 7, 'MD5XYZ', 0))
        self.assertEqual(self.ui.subs, [])

    def test_connect_failure_message_and_dialog_stays(self):
        win = self.open()
        win._call_txt_inp_var.set('MD5XYZ')
        win._process_new_conn_win()
        self.ui.finish(ok=False, error='*** Busy. No free SSID available.')
        win._poll_ui()
        self.assertTrue(win.winfo_exists())
        self.assertEqual(self.qso, [('*** Busy. No free SSID available.', 2)])
        self.assertEqual(self.root.connect_history, {})
        win._process_new_conn_win()                     # may try again
        self.assertEqual(len(self.ui.calls_named('chan.connect')), 2)
        win.destroy_win()

    def test_refused_command_in_the_qso(self):
        self.ui.refuse.add('chan.connect')
        win = self.open()
        win._call_txt_inp_var.set('MD5XYZ')
        win._process_new_conn_win()
        self.assertIsNone(win._pending)
        self.assertEqual(len(self.qso), 1)
        self.assertIn('refused', self.qso[0][0])
        win.destroy_win()

    def test_typed_axip_address_goes_to_the_userdb_after_the_connect(self):
        """ R83 user bug part 2: userdb.set_axip once the core took the connect (its connection made the UserDB
        entry then; before it a new station lost the address) """
        win = self.open()
        win._set_port_index(2)
        win._call_txt_inp_var.set('MD5XYZ')
        win._axip_ip_var.set('192.0.2.20')
        win._axip_port_var.set('10093')
        with mock.patch.object(nc, 'get_ip_by_hostname', return_value='192.0.2.20'):
            win._process_new_conn_win()
        names = [n for n, _a, _id in self.ui.calls]
        self.assertEqual(names, ['chan.connect'])
        args = self.ui.calls_named('chan.connect')[0]
        self.assertEqual((args['port_id'], args['axip_host'], args['axip_port']), (2, '192.0.2.20', 10093))
        self.ui.finish(ok=True)
        win._ui_sub.drain()
        names = [n for n, _a, _id in self.ui.calls]
        self.assertEqual(names, ['chan.connect', 'userdb.set_axip'])
        self.assertEqual(self.ui.calls_named('userdb.set_axip'), [{'call': 'MD5XYZ', 'host': '192.0.2.20',
                                                                    'port': 10093}])
        win.destroy_win()

    def test_without_ui_client_the_dialog_opens_and_says_why(self):
        self.root.get_ui_client = lambda: None          # core without UI port: get_ui_client() gives None
        win = self.open()
        self.assertEqual(win._port_btn, {})
        win._call_txt_inp_var.set('MD5XYZ')
        win._process_new_conn_win()                     # no port: nothing happens, no exception
        win.destroy_win()

    def test_core_unreachable_dialog_still_opens(self):
        self.ui.queries.clear()                         # every query refused
        win = self.open()
        self.assertEqual(win._port_btn, {})
        self.assertEqual(win._own_call_var.get(), 'NOCALL')
        win.destroy_win()


if __name__ == '__main__':
    unittest.main()
