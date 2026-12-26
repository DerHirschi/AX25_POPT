"""
N128 page 'Bulletins (send)' of the APRS settings (KOORDINATION 26.12., RECHTE-98; aprs_bulletins.md 7.1/7.4):
switch -> config with counter-checks, the confirmation of the master switch (number of active lines and ports),
strict line check, user lines through safe_text and frozen facade answers, without a core greyed out, and the fit
in both rooms of the settings window (all languages, 10 % wider fonts) without a scroll bar.
Calls are free inventions (MD<n>xxx).
"""
import unittest
from types import MappingProxyType
from unittest import mock

from settings_fit_base import THEMES, PageFitTest, all_langs
from test_aprs_silent_errors import _TkCase

MOD = 'gui.aprs.guiAPRS_Settings.guiAPRS_Settings_BlnTx'
TAB_KEYS = ('aprs_server', 'beacon_settings', 'igate_settings', 'aprs_digi_settings', 'aprs_tracer_settings',
            'aprs_msg_settings', 'aprs_bln_tx_settings', 'aprs_store_settings', 'aprs_monitor_settings',
            'aprs_srv_settings')
LINE = {'id': '3', 'group': '', 'text': 'Club meeting friday', 'ports': [1], 'interval_min': 30,
        'duration_min': 240, 'active': True}


class _Page(_TkCase):
    def setUp(self):
        super().setUp()
        self.root_win.cfg = {}                          # an old config: none of the keys
        self.warn = self.patch(f'{MOD}.messagebox.showwarning')
        self.ask = self.patch(f'{MOD}.messagebox.askyesno', return_value=True)
        self.patch(f'{MOD}.radio_cfg_ids', return_value=[1, 2])
        self.core = self.patch(f'{MOD}.APRSblnTxSettings.core_ok', return_value=False)
        self.query = self.patch(f'{MOD}.aprs_ui.query', return_value=None)
        self.call_then = self.patch(f'{MOD}.aprs_ui.call_then', return_value=7)

    def page(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_BlnTx import APRSblnTxSettings
        return APRSblnTxSettings(self.root, self.root_win)


class TestSwitchesToConfig(_Page):
    def test_factory_values_shown_and_not_written(self):
        page = self.page()
        self.assertFalse(page.master_var.get())
        self.assertFalse(page.user_var.get())
        self.assertFalse(page.save_config())
        self.assertEqual(self.root_win.cfg, {})         # counter-check: nothing changed, nothing written
        self.assertEqual(self.warn.call_count, 0)

    def test_every_switch_written(self):
        page = self.page()
        page.master_var.set(True)
        page.user_var.set(True)
        page.port_vars[2].set(True)
        page.allow_var.set('md1abc, MD2XYZ-7')
        page.block_var.set('MD3QWE')
        page.save_config()
        self.assertEqual(self.root_win.cfg, {'aprs_bln_tx_active': True, 'aprs_bln_user_tx': True,
                                             'aprs_bln_user_ports': [2], 'aprs_bln_user_allow': ['MD1ABC', 'MD2XYZ'],
                                             'aprs_bln_user_block': ['MD3QWE']})

    def test_bad_call_keeps_the_old_list(self):
        self.root_win.cfg = {'aprs_bln_user_block': ['MD3QWE']}
        page = self.page()
        page.block_var.set('MD3QWE, TOOLONGCALL1')
        page.save_config()
        self.assertEqual(self.root_win.cfg['aprs_bln_user_block'], ['MD3QWE'])
        self.assertEqual(self.warn.call_count, 1)

    def test_master_switch_asks_with_lines_and_ports(self):
        self.root_win.cfg = {'aprs_bln_tx': [LINE, dict(LINE, id='4', ports=[2], active=False)]}
        page = self.page()
        page.master_var.set(True)
        page._on_master()
        text = self.ask.call_args[0][1]
        self.assertIn('1', text)                        # one active line
        self.assertIn('ports: 1', text.lower())         # its port (EN)
        self.ask.return_value = False                   # counter-check: refused -> stays off, nothing written
        page.master_var.set(False)
        page.master_var.set(True)
        page._on_master()
        self.assertFalse(page.master_var.get())
        page.save_config()
        self.assertNotIn('aprs_bln_tx_active', self.root_win.cfg)

    def test_switching_off_asks_nothing(self):
        self.root_win.cfg = {'aprs_bln_tx_active': True}
        page = self.page()
        page.master_var.set(False)
        page._on_master()
        self.assertEqual(self.ask.call_count, 0)


class TestSysopLines(_Page):
    def fill(self, page, bid='3', text='Club meeting', interval='30', duration='240', ports='1', active=True):
        page.new_line()
        page.id_var.set(bid)
        page.text_var.set(text)
        page.int_var.set(interval)
        page.dur_var.set(duration)
        page.ports_var.set(ports)
        page.active_var.set(active)

    def test_line_taken_and_saved(self):
        page = self.page()
        self.fill(page, bid='2club')
        self.assertTrue(page.apply_line())
        page.save_config()
        self.assertEqual(self.root_win.cfg['aprs_bln_tx'], [{'id': '2', 'group': 'CLUB', 'text': 'Club meeting',
                                                             'ports': [1], 'interval_min': 30, 'duration_min': 240,
                                                             'active': True}])
        self.assertEqual(page.count_var.get(), '12/67')

    def test_refused_lines_never_reach_the_config(self):
        page = self.page()
        for kw in ({'interval': '9'}, {'duration': '1441'}, {'text': 'x' * 68}, {'text': 'a{b'}, {'bid': 'BLN10'},
                   {'ports': '3'}, {'ports': 'I-NET'}, {'interval': '3x'}, {'bid': ''}):
            with self.subTest(**kw):
                self.fill(page, **kw)
                self.assertFalse(page.apply_line())
        self.assertEqual(page.lines, [])
        page.save_config()
        self.assertNotIn('aprs_bln_tx', self.root_win.cfg)
        self.assertEqual(self.warn.call_count, 9)

    def test_announcement_limits(self):
        page = self.page()
        self.fill(page, bid='A', interval='60', duration='5760')
        self.assertTrue(page.apply_line())
        self.fill(page, bid='B', interval='29')
        self.assertFalse(page.apply_line())

    def test_duplicate_full_and_delete(self):
        page = self.page()
        self.fill(page)
        page.apply_line()
        self.fill(page)
        self.assertFalse(page.apply_line())             # same id again
        for nr in range(9):
            self.fill(page, bid=str((nr + 4) % 10) if nr < 6 else 'CDE'[nr - 6])
            self.assertTrue(page.apply_line())
        self.assertEqual(len(page.lines), 10)
        self.assertIn('disabled', page._new_btn.state())
        self.fill(page, bid='Z')
        self.assertFalse(page.apply_line())
        page.tree.selection_set('0')
        self.assertTrue(page.delete_line())
        self.assertEqual(len(page.lines), 9)

    def test_change_of_the_selected_line(self):
        self.root_win.cfg = {'aprs_bln_tx': [LINE]}
        page = self.page()
        page.tree.selection_set('0')
        page._on_select()
        self.assertEqual(page.text_var.get(), LINE['text'])
        page.text_var.set('New text')
        self.assertTrue(page.apply_line())
        page.save_config()
        self.assertEqual(self.root_win.cfg['aprs_bln_tx'][0]['text'], 'New text')


class TestUserLines(_Page):
    ROWS = (MappingProxyType({'kind': 'user', 'call': 'MD2ABC', 'id': '3', 'group': '', 'text': 'evil\x1b[2Jtext',
                              'ports': (1,), 'active': True, 'left_s': 3600}),
            MappingProxyType({'kind': 'sysop', 'call': '', 'id': '4', 'group': '', 'text': 'own', 'ports': (1,),
                              'active': True, 'left_s': 0}))

    def test_without_core_readable_and_greyed(self):
        page = self.page()
        self.assertEqual(self.query.call_count, 0)
        self.assertIn('disabled', page._stop_btn.state())
        self.assertIn('disabled', page._del_btn.state())
        self.assertTrue(page.more_var.get())            # 'core not connected'
        self.assertEqual(page.user_action('stop'), 0)
        self.assertEqual(self.call_then.call_count, 0)

    def test_closed_core_shows_no_core(self):
        """ GUI-2>RECHTE-10: a closed client is not None; no list from the core counts as no core """
        self.core.return_value = True
        self.query.return_value = None
        page = self.page()
        self.assertEqual(page.more_var.get(), page._s('bt_no_core'))
        self.assertIn('disabled', page._stop_btn.state())
        self.assertEqual(page.user_action('stop'), 0)
        self.query.return_value = []                    # counter-check: a live core with no lines
        page.refresh_users()
        self.assertEqual(page.more_var.get(), '')

    def test_frozen_answer_safe_text_and_actions(self):
        self.core.return_value = True
        self.query.return_value = self.ROWS             # frozen like a snapshot: tuple of MappingProxyType
        page = self.page()
        rows = [page.user_tree.item(i)['values'] for i in page.user_tree.get_children()]
        self.assertEqual(len(rows), 1)                  # only the user line
        self.assertNotIn('\x1b', ''.join(str(v) for v in rows[0]))
        self.assertNotIn('disabled', page._stop_btn.state())
        page.user_tree.selection_set('0')
        self.assertEqual(page.user_action('stop'), 7)
        self.assertEqual(self.call_then.call_args[0][1], 'aprs.bln_tx_stop')
        self.assertEqual(self.call_then.call_args[1], {'id': '3', 'call': 'MD2ABC'})
        self.assertEqual(dict(self.ROWS[0])['text'], 'evil\x1b[2Jtext')     # the answer was not changed

    def test_more_than_four(self):
        self.core.return_value = True
        self.query.return_value = [dict(self.ROWS[0], id=str(n)) for n in range(6)]
        page = self.page()
        self.assertEqual(len(page.user_tree.get_children()), 4)
        self.assertIn('2', page.more_var.get())


class TestRealClosedClient(_TkCase):
    """ KOORDINATION 26.12. (GUI-2>RECHTE-10): a real LocalClient of the core port, open and then closed;
    core_ok and the query are not mocked """
    def setUp(self):
        super().setUp()
        import ax25aprs.aprs_ui_port  # noqa: F401  (registers aprs.bln_tx_list)
        from core.ui_port.client import LocalClient
        from test_aprs_ui_port import FakeAis, _core
        self.root_win.cfg = {}
        self.patch(f'{MOD}.messagebox.showwarning')
        self.patch(f'{MOD}.radio_cfg_ids', return_value=[1, 2])
        import threading
        from test_ui_port_s2_facade import tasker_round
        core = _core(FakeAis())
        self.addCleanup(core.ui_jobs.stop, 2.0)
        tasker_round(core)                              # this thread is the core's tasker: queries answer at once
        core.ui_tasker_thread = threading.current_thread()
        self.client = LocalClient(core)
        holder = mock.Mock(spec=['ui_client'], ui_client=self.client)
        self.patch(f'{MOD}.aprs_ui.main_gui', return_value=holder)

    def test_closed_client_shows_no_core(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_BlnTx import APRSblnTxSettings
        page = APRSblnTxSettings(self.root, self.root_win)
        self.assertTrue(page.core_ok())
        self.assertEqual(page.more_var.get(), '')               # counter-check: open client, live core, no lines
        self.client.close()
        page.refresh_users()
        self.assertTrue(page.core_ok())                         # the closed client is still a client ...
        self.assertEqual(page.more_var.get(), page._s('bt_no_core'))     # ... the page says no core
        self.assertIn('disabled', page._stop_btn.state())
        self.assertEqual(page.user_action('stop'), 0)


class TestRegistered(unittest.TestCase):
    def test_in_the_settings_window_and_eleven_languages(self):
        import inspect
        from gui.aprs.guiAPRS_Settings import guiAPRS_Settings_Main as main
        from cfg.string_tab_aprs import _APRS_BLN_TX
        self.assertIn("'aprs_bln_tx_settings': APRSblnTxSettings", inspect.getsource(main))
        self.assertTrue(all(len(v) == 11 and all(v) for v in _APRS_BLN_TX.values()))
        src = inspect.getsource(__import__(MOD, fromlist=['x']))
        for key in sorted(set(__import__('re').findall(r"_s\('(bt_[a-z_]+)'\)", src))):
            self.assertIn(key, _APRS_BLN_TX)


class TestFit(PageFitTest):
    def owner(self):
        win = mock.MagicMock()
        win.get_aprs_cfg.return_value = {'aprs_bln_tx': [dict(LINE, id=str(n), text='W' * 67) for n in range(10)]}
        return win

    def test_fits_both_rooms_all_languages(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_BlnTx import APRSblnTxSettings
        with mock.patch(f'{MOD}.APRSblnTxSettings.core_ok', return_value=False):
            self.assertFits(APRSblnTxSettings, owner=self.owner(), langs=all_langs(), tab_keys=TAB_KEYS)

    def test_fits_wider_fonts(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_BlnTx import APRSblnTxSettings
        with mock.patch(f'{MOD}.APRSblnTxSettings.core_ok', return_value=False):
            self.assertFitsWiderFonts(APRSblnTxSettings, owner=self.owner(), langs=all_langs(), tab_keys=TAB_KEYS,
                                      themes=THEMES)


if __name__ == '__main__':
    unittest.main()
