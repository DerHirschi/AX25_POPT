"""Fern-GUI S2 Auftrag 3, step 1 (main window pilot, SKIZZE_FERN_GUI §3): the main window has a UiClient
(LocalClient) and a CfgMirror; its frames reach the core over gui/guiMain/ui_access. The GUI's own config
(gui_main_parm, gui_channel_vars) is written by the mirror (GUI areas, never sent to the core), the config save is
the command cfg.save. Checked Tk-free with a test config and a recording client; the architecture guard S2 counts
the writes as gone (baseline lowered)."""
import cli  # noqa: F401  (test convention: import cli first)
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
from log_assert import assert_no_logs

from cfg.cfg_mirror import CfgMirror, MirrorWriteError
from cfg.popt_config import Main_CFG
from core.ui_port.client import UiClient
from core.ui_port.commands import CommandRefused
from core.ui_port.queries import QueryTimeout
from gui.guiMain import ui_access


class RecClient(UiClient):
    origin = 'local'
    role = 'admin'
    client_id = 'local1'

    def __init__(self, refuse=False, answer=None, error=None):
        self.calls, self.queries, self.closed = [], [], False
        self.refuse, self.answer, self.error = refuse, answer, error

    def call(self, name, /, **args):
        if self.refuse:
            raise CommandRefused(f'{name}: needs role admin')
        self.calls.append((name, args))
        return len(self.calls)

    def query(self, name, /, **args):
        self.queries.append((name, args))
        if self.error is not None:
            raise self.error
        return self.answer

    def close(self):
        self.closed = True


class TestAccess(unittest.TestCase):
    def test_client_found_on_the_window_and_through_a_frame(self):
        client = RecClient()
        win = SimpleNamespace(ui_client=client)
        for owner in (win, SimpleNamespace(_gui_root=win), SimpleNamespace(_root_class=win),
                      SimpleNamespace(_root_cl=win), SimpleNamespace(_gui=win)):
            self.assertIs(ui_access.client_of(owner), client)
        self.assertIsNone(ui_access.client_of(SimpleNamespace(ui_client=lambda *a: None)))    # no UiClient

    def test_call(self):
        client = RecClient()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(ui_access.core_call(SimpleNamespace(ui_client=client), 'alarm.reset', name='dx'), 1)
        self.assertEqual(client.calls, [('alarm.reset', {'name': 'dx'})])

    def test_refused_or_no_client_logged_not_raised(self):
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(ui_access.core_call(SimpleNamespace(ui_client=RecClient(refuse=True)), 'cfg.save'), 0)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(ui_access.core_call(SimpleNamespace(), 'cfg.save_x'), 0)

    def test_query(self):
        client = RecClient(answer={'ch_id': 3})
        self.assertEqual(ui_access.core_query(SimpleNamespace(ui_client=client), 'channel', ch_id=3), {'ch_id': 3})
        self.assertIsNone(ui_access.core_query(SimpleNamespace(), 'channel', ch_id=3))
        with self.assertLogs('PoPT', 'WARNING'):
            bad = SimpleNamespace(ui_client=RecClient(error=QueryTimeout('busy')))
            self.assertIsNone(ui_access.core_query(bad, 'channel_x', ch_id=3))


class TestGuiConfig(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda: True
        self.client = RecClient()
        self.win = SimpleNamespace(ui_client=self.client, cfg_mirror=CfgMirror(client=self.client, cfg=self.cfg))

    def test_set_gui_area_locally_never_to_the_core(self):
        value = dict(self.cfg.load_guiPARM_main(), gui_parm_text_size=17)
        ui_access.gui_cfg_set(SimpleNamespace(_gui_root=self.win), 'gui_main_parm', value)
        self.assertEqual(self.cfg.load_guiPARM_main()['gui_parm_text_size'], 17)
        self.assertEqual(self.client.calls, [])
        value['gui_parm_text_size'] = 3                     # the config holds its own copy
        self.assertEqual(self.cfg.load_guiPARM_main()['gui_parm_text_size'], 17)
        with self.assertRaises(MirrorWriteError):
            ui_access.gui_cfg_set(self.win, 'aprs_ais', {})  # a core area: only cfg.set

    def test_merge_keeps_the_other_keys_and_ignores_unknown(self):
        before = self.cfg.load_guiPARM_main()
        self.assertTrue(ui_access.gui_cfg_merge(self.win, 'gui_main_parm',
                                                {'gui_cfg_beacon': not before['gui_cfg_beacon'], 'no_such': 1}))
        after = self.cfg.load_guiPARM_main()
        self.assertEqual(after['gui_cfg_beacon'], not before['gui_cfg_beacon'])
        self.assertNotIn('no_such', after)
        self.assertEqual({k: v for k, v in after.items() if k != 'gui_cfg_beacon'},
                         {k: v for k, v in before.items() if k != 'gui_cfg_beacon'})
        self.assertFalse(ui_access.gui_cfg_merge(self.win, 'gui_main_parm', {}))
        self.assertEqual(self.win.cfg_mirror.tampered(), [])            # the mirror's copy stayed untouched

    def test_channel_vars_area(self):
        ui_access.gui_cfg_set(self.win, 'gui_channel_vars', {1: {'qso': 'x'}})
        self.assertEqual(self.cfg.get_CFG_by_key('gui_channel_vars'), {1: {'qso': 'x'}})

    def test_beacon_switch_of_the_side_frame(self):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        icons = []
        root = SimpleNamespace(setting_bake=SimpleNamespace(get=lambda: True), set_Beacon_icon=icons.append,
                               ui_client=self.client, cfg_mirror=self.win.cfg_mirror)
        ui_access.gui_cfg_merge(self.win, 'gui_main_parm', {'gui_cfg_beacon': False})
        SideTabbedFrame._chk_beacon(SimpleNamespace(_root_class=root))
        self.assertIs(self.cfg.load_guiPARM_main()['gui_cfg_beacon'], True)
        self.assertEqual(icons, [True])
        self.assertEqual(self.client.calls, [])


class TestMainWindow(unittest.TestCase):
    def win(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        win = PoPT_GUI_Main.__new__(PoPT_GUI_Main)
        win._logTag = 'GUI-Main: '
        return win

    def test_save_all_sends_cfg_save(self):
        win = self.win()
        win.ui_client = RecClient()
        win.monFrame = SimpleNamespace(sysMsg_to_monitor_task=lambda text: None)
        win.guiChannels = SimpleNamespace(save_Channel_Vars=lambda: None)
        with mock.patch.object(type(win), '_save_GUIvars'), mock.patch.object(type(win), '_save_pw_pos'):
            win.save_all_data()
            self.assertEqual(win.ui_client.calls, [('cfg.save', {})])
            win.save_all_data(save_cfg=False)                     # at shutdown close_popt saves once
            self.assertEqual(len(win.ui_client.calls), 1)

    def test_local_client_from_the_core(self):
        win = self.win()
        win._popt_handler = SimpleNamespace()
        client, mirror = win._make_ui_client()
        self.assertEqual(client.origin, 'local')
        self.assertTrue(client.client_id)
        self.assertIs(mirror._client, client)
        win.ui_client = client
        win.close_ui_client()
        self.assertIsNone(win.ui_client)
        win.close_ui_client()                                     # twice: nothing

    def test_window_without_ui_port(self):
        win = self.win()
        win._popt_handler = SimpleNamespace()
        with mock.patch('core.ui_port.client.LocalClient', side_effect=AttributeError('no registry')), \
                self.assertLogs('PoPT', 'WARNING'):
            client, mirror = win._make_ui_client()
        self.assertIsNone(client)
        self.assertIsInstance(mirror, CfgMirror)

    def test_save_all_event_without_window_task(self):
        """ the U8 collector: if the window does not plan the save, the command cfg.save does it """
        from core.ui_port.events import UiEvents
        from gui.guiMain.ui_events_tk import TkUiCollector
        client = RecClient()
        gui = SimpleNamespace(ui_client=client, add_save_all_data_task=lambda: False)
        TkUiCollector(gui, UiEvents()).handle('save_all', {})
        self.assertEqual(client.calls, [('cfg.save', {})])
        client.calls.clear()
        gui.add_save_all_data_task = lambda: True
        TkUiCollector(gui, UiEvents()).handle('save_all', {})
        self.assertEqual(client.calls, [])


class TestGuard(unittest.TestCase):
    def test_no_config_write_left_in_the_main_window(self):
        import tests.test_ui_port_arch_s2 as guard
        found = guard.scan()
        writes = {f: c['POPT_CFG_write'] for f, c in found.items()
                  if f.startswith('gui/guiMain/') and c.get('POPT_CFG_write')}
        self.assertEqual(writes, {})


if __name__ == '__main__':
    unittest.main()
