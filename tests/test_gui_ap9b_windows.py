import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""AP-9b (KOORDINATION>GUI-20): windows moved onto PoPTToplevel keep their slot, size, position
and close/reopen behaviour."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain_ToplevelManager as tlm
from gui.guiToplevelBase import PoPTToplevel


MAX_FRAME = (8, 48)      # GUI-81: left border, border + title bar of a window manager frame


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class _Case(unittest.TestCase):
    def setUp(self):
        self.tk_root = _tk_root()
        self.gui_root = SimpleNamespace(main_win=self.tk_root, style=None, get_PH_mainGUI=lambda: None)
        self.tm = tlm.ToplevelManager(self.gui_root)
        self.gui_root.toplevel_manager = self.tm

    def tearDown(self):
        self.tk_root.destroy()

    def geometry(self, win):
        win.update_idletasks()
        size, x, y = win.geometry().split('+')[0], *win.geometry().split('+')[1:]
        return size, int(x), int(y)

    def assert_offset(self, x, y, offset):
        """ Position of the window relative to the main window. GUI-81: under labwc/Xwayland (Raspberry Pi OS
        Trixie) the compositor puts the frame at the requested place, but Tk reads back the client area,
        i.e. one border + title bar further (seen: +1, +27). So a shift of at most a frame is allowed;
        the size stays exact. Nothing is stored from it (main window: size only), so it cannot creep. """
        dx, dy = x - self.tk_root.winfo_x() - offset[0], y - self.tk_root.winfo_y() - offset[1]
        self.assertTrue(0 <= dx <= MAX_FRAME[0] and 0 <= dy <= MAX_FRAME[1],
                        f'offset {offset} +({dx}, {dy}) more than a window frame')

    def check_slot(self, key, cls, size, offset):
        self.tm.open_settings_window(key)
        win = self.tm.settings_win
        self.assertIsInstance(win, cls)
        self.assertIsInstance(win, PoPTToplevel)
        self.assertEqual(win.resizable(), (False, False))
        got_size, x, y = self.geometry(win)
        self.assertEqual(got_size, size)
        self.assert_offset(x, y, offset)
        self.tm.open_settings_window(key)                       # second open: same window
        self.assertIs(self.tm.settings_win, win)
        win.destroy_win()
        self.assertIsNone(self.tm.settings_win)
        self.tm.open_settings_window(key)                       # reopen after close
        self.assertIsNot(self.tm.settings_win, win)
        self.tm.settings_win.destroy_win()


class TestGroupA(_Case):
    def test_about(self):
        from gui.guiAbout import About
        self.check_slot('about', About, '680x640', (50, 50))

    def test_keybinds(self):
        from gui.guiHelpKeybinds import KeyBindsHelp
        self.check_slot('keybinds', KeyBindsHelp, '600x280', (0, 0))


class TestGroupB(_Case):
    def test_priv(self):
        from gui.guiPriv import PrivilegWin
        self.gui_root.style_name = 'default'
        self.gui_root.get_conn = lambda: None
        self.check_slot('priv_win', PrivilegWin, '840x350', (0, 0))


class TestGroupC(_Case):
    def open_dp(self):
        from tests.fake_ui_client import FakeUiClient          # Fern-GUI S2: groups from the facade
        self.ui = FakeUiClient(queries={'port_groups': {}})
        self.gui_root.get_ui_client = lambda: self.ui
        self.gui_root.text_size = 10
        self.tm.open_window('dualPort_monitor')
        return self.tm.dualPortMon_win

    def test_slot_size_and_reopen(self):
        from gui.guiDualPortMon import DualPort_Monitor
        win = self.open_dp()
        self.assertIsInstance(win, DualPort_Monitor)
        self.assertIsInstance(win, PoPTToplevel)
        size, x, y = self.geometry(win)
        self.assertEqual(size, '1250x700')
        self.assert_offset(x, y, (0, 0))
        self.tm.open_window('dualPort_monitor')                   # second open: same window
        self.assertIs(self.tm.dualPortMon_win, win)
        win._close()                                              # old close name still works
        self.assertIsNone(self.tm.dualPortMon_win)
        self.assertFalse(win.winfo_exists())
        self.assertIsNot(self.open_dp(), win)

    def test_close_hands_buffers_back(self):
        from gui.guiToplevelBase import close_toplevel
        win = self.open_dp()
        closed = []
        win.tab_list = {0: SimpleNamespace(close_tab=lambda: closed.append(0)),
                        1: SimpleNamespace(close_tab=lambda: closed.append(1))}
        close_toplevel(win)                                       # shutdown path
        self.assertEqual(closed, [0, 1])
        self.assertIsNone(self.tm.dualPortMon_win)


class TestGroupE(_Case):
    """Connect mask: only the window class changed - open, close (button/Escape/WM/shutdown) and reopen
    behave as before, and none of it starts a connection."""
    def setUp(self):
        super().setUp()
        from tests.fake_ui_client import FakeUiClient, patch_client_of     # Fern-GUI S2: the dialog uses the facade
        self.ui = FakeUiClient(queries={'ports': {}, 'free_ssids': lambda call: [], 'mh_axip': ('', 0)})
        self.gui_root.get_ui_client = lambda: self.ui
        patch_client_of(self)                                   # S3.4b: over ui_access
        self.gui_root.connect_history = {}
        self.gui_root.channel_index = 1
        self.gui_root.guiChannels = SimpleNamespace(get_free_channel=lambda _i: 2,
                                                    get_all_free_channels=lambda: [2, 3])

    def open(self):
        self.tm.open_new_conn_win()
        return self.tm.new_conn_win

    def test_open_close_reopen(self):
        from gui.guiNewConnWin import NewConnWin
        win = self.open()
        self.assertIsInstance(win, NewConnWin)
        self.assertIsInstance(win, PoPTToplevel)
        size, x, y = self.geometry(win)
        self.assertEqual(size, '660x230')         # N191 ec9499c9b: 640x220 cut at 10 % wider fonts
        self.assert_offset(x, y, (0, 0))
        self.assertEqual(win.resizable(), (True, True))
        self.assertIs(self.open(), win)                            # second open: same window
        for close in (lambda w: w._destroy_new_conn_win(),          # cancel button / Escape
                      lambda w: w.tk.call(w.protocol('WM_DELETE_WINDOW'))):  # window close button
            close(win)
            self.assertIsNone(self.tm.new_conn_win)
            self.assertFalse(win.winfo_exists())
            new = self.open()
            self.assertIsNot(new, win)
            win = new
        self.tm.destroy_win()                                       # shutdown path of the manager
        self.assertFalse(win.winfo_exists())
        self.assertEqual(self.ui.calls_named('chan.connect'), [])
        self.assertEqual(self.ui.subs, [])                          # every closed dialog unsubscribed



class TestNewConnWinFixes(TestGroupE):
    """PRIO 28 (DURCHSICHT_NEWCONN): AXIP address from the MH when the typed host is unknown - the fields are
    ttk.Entry, the old Text-style delete('1.0') raised a TclError and no connection was made; SSID from an old
    history entry ('MD1XYZ-5') is an int."""
    def test_axip_fallback_from_mh(self):
        from gui import guiNewConnWin as nc
        self.ui.queries['ports'] = {0: {'port_id': 0, 'name': 'AXIP', 'type': 'AXIP', 'running': True}}
        self.ui.queries['mh_axip'] = lambda call: ('192.0.2.10', 10093)              # documentation address
        msgs = []
        self.gui_root.sysMsg_to_qso = lambda msg, ch: msgs.append(msg)
        with mock.patch.object(nc.POPT_CFG, 'get_stationCalls_fm_port', return_value=['MD1XYZ']):
            win = self.open()
        win._axip_ip_var.set('unknown-host')
        win._axip_port_var.set('')
        win._call_txt_inp_var.set('MD2XYZ')
        with mock.patch.object(nc, 'get_ip_by_hostname', return_value=''):
            win._process_new_conn_win()
        self.assertEqual((win._axip_ip_var.get(), win._axip_port_var.get()), ('192.0.2.10', '10093'))
        args = self.ui.calls_named('chan.connect')[0]
        self.assertEqual((args['axip_host'], args['axip_port']), ('192.0.2.10', 10093))
        self.ui.finish(ok=False, error='no link')
        win._poll_ui()
        self.assertEqual(msgs, ['no link'])
        win.destroy_win()

    def test_history_ssid_is_int(self):
        from gui.guiNewConnWin import NewConnWin
        self.assertEqual(NewConnWin.hist_own_call({'own_call': 'MD1XYZ-5'}), ('MD1XYZ', 5))
        self.assertEqual(NewConnWin.hist_own_call({'own_call': 'MD1XYZ', 'ssid': 3}), ('MD1XYZ', 3))
        self.assertEqual(NewConnWin.hist_own_call({'own_call': 'MD1XYZ-x-1'}), ('MD1XYZ', 0))
        self.assertEqual(NewConnWin.hist_own_call({}), ('', 0))


class TestGroupF(_Case):
    """Rights level editor (USERDB>GUI-2): only the window class changed - open, close (window close button,
    shutdown) and reopen behave as before; closing by the window button stores nothing (as before)."""
    def setUp(self):
        super().setUp()
        self.gui_root.style_name = 'default'

    def open(self):
        self.tm.open_window('right_level_editor')
        return self.tm.right_level_win

    def test_open_close_reopen(self):
        from gui.guiRightLevelEditor import RightLevelEditor
        from cfg.popt_config import POPT_CFG
        with mock.patch.object(POPT_CFG, 'set_right_level_tab') as set_levels:
            win = self.open()
            self.assertIsInstance(win, RightLevelEditor)
            self.assertIsInstance(win, PoPTToplevel)
            size, x, y = self.geometry(win)
            self.assertEqual((size, x - self.tk_root.winfo_x(), y - self.tk_root.winfo_y()), ('1000x650', 0, 0))
            self.assertEqual(win.resizable(), (True, True))
            self.assertIs(self.open(), win)                             # second open: same window
            win.tk.call(win.protocol('WM_DELETE_WINDOW'))               # window close button
            self.assertIsNone(self.tm.right_level_win)
            self.assertFalse(win.winfo_exists())
            new = self.open()
            self.assertIsNot(new, win)
            self.tm.destroy_win()                                       # shutdown path of the manager
            self.assertFalse(new.winfo_exists())
            set_levels.assert_not_called()


if __name__ == '__main__':
    unittest.main()


class TestConnHistoryLimit(unittest.TestCase):
    """ Cleanup 13g: the address list of the connect dialog keeps the newest 100 entries. """

    def test_trim_keeps_the_newest(self):
        from gui.guiNewConnWin import trim_conn_history, CONN_HISTORY_MAX
        hist = {f'MD1XYZ-{n}': n for n in range(CONN_HISTORY_MAX + 5)}
        self.assertIs(trim_conn_history(hist), hist)
        self.assertEqual(len(hist), CONN_HISTORY_MAX)
        self.assertEqual(list(hist)[0], 'MD1XYZ-5')
        self.assertEqual(list(hist)[-1], f'MD1XYZ-{CONN_HISTORY_MAX + 4}')

    def test_short_list_unchanged(self):
        from gui.guiNewConnWin import trim_conn_history
        hist = {'TEST01': 1, 'MD2XYZ': 2}
        self.assertEqual(trim_conn_history(hist), {'TEST01': 1, 'MD2XYZ': 2})
        self.assertEqual(trim_conn_history({}, 0), {})
