"""
R66 gap list (KOORDINATION 90): the assistants and the setup center point to what came since R60 - texts, buttons
and findings only, nothing is switched on.
  6 route audit button on the done page of the node, NET/ROM and TNN wizard
  2 mailbox and node on the same ports (note) / mailbox call = node call (setup check, a hint)
  4 signatures and 3 mail server (POP3/NNTP, no SMTP): references in the mailbox preview
  1 APRS bulletins (N128): button to the APRS settings page 'Messages'
  5 User DB sync without partners: info in the setup center (only when the list is known)
Calls MD<n>xxx only.
"""
import os
import unittest
from unittest import mock

from cfg.constant import LANG_IND
from cfg.string_tab_wizard import STR_TABLE_WIZARD, _R66
from core.wizard import bbs_wizard, setup_check
from core.wizard.model import WizardRun
from tests.display_ok import display_ok

NODE = {'stat_parm_cli': 'NODE'}
BOX = {'stat_parm_cli': 'BOX'}
USER = {'stat_parm_cli': 'USER'}


def keys(findings):
    return [f.text_key for f in findings]


class TestSetupCheck(unittest.TestCase):
    def base(self, **kw):
        stations = {'MD1ABC': USER, 'MD1ABC-7': NODE, 'MD1ABC-8': BOX}
        ports = {0: {'parm_StationCalls': ['MD1ABC', 'MD1ABC-7', 'MD1ABC-8'], 'parm_PortTyp': 'KISSSER'}}
        return setup_check.check_setup(stations, ports, [], 'JO40', True, **kw)

    def test_box_is_node_is_a_hint(self):
        out = self.base(bbs_cfg={'user': 'MD1ABC-7'})
        hit = [f for f in out if f.text_key == 'wz_ck_box_is_node']
        self.assertEqual(len(hit), 1)
        self.assertEqual((hit[0].level, hit[0].fix, hit[0].args), ('warn', setup_check.FIX_BBS,
                                                                    ('MD1ABC-7', 'MD1ABC-7')))
        self.assertNotIn('error', [f.level for f in hit])

    def test_counter_check_own_box_call(self):
        self.assertNotIn('wz_ck_box_is_node', keys(self.base(bbs_cfg={'user': 'MD1ABC-8'})))
        self.assertNotIn('wz_ck_box_is_node', keys(self.base(bbs_cfg={'user': 'NOCALL'})))
        self.assertNotIn('wz_ck_box_is_node', keys(self.base()))

    def test_uds_info_only_when_known(self):
        hit = [f for f in self.base(uds_partners=[]) if f.text_key == 'wz_ck_uds_none']
        self.assertEqual([(f.level, f.fix) for f in hit], [('info', setup_check.FIX_UDS)])
        self.assertNotIn('wz_ck_uds_none', keys(self.base(uds_partners=None)))       # no admin / no answer
        self.assertNotIn('wz_ck_uds_none', keys(self.base(uds_partners=[{'call': 'MD2XYZ'}])))

    def test_pacsat_reference(self):
        hit = [f for f in self.base(ft_cfg={'rx_enabled': True, 'pb_rx_enabled': False})
               if f.text_key == 'wz_ck_pacsat_off']
        self.assertEqual([(f.level, f.fix) for f in hit], [('info', setup_check.FIX_FILES)])
        # counter-checks: no file transfer used, or PACSAT on already, or unknown -> nothing
        for ft in ({'rx_enabled': False}, {'rx_enabled': True, 'pb_rx_enabled': True}, None):
            self.assertNotIn('wz_ck_pacsat_off', keys(self.base(ft_cfg=ft)), ft)

    def test_popt_cfg_passes_bbs_and_uds(self):
        cfg = mock.Mock()
        cfg.get_stat_CFGs.return_value = {'MD1ABC-7': NODE}
        cfg.get_port_CFGs.return_value = {}
        cfg.get_Beacon_tasks.return_value = []
        cfg.get_guiCFG_locator.return_value = 'JO40'
        cfg.get_BBS_cfg.return_value = {'user': 'MD1ABC-7'}
        cfg.get_ft_cfg.return_value = {'rx_enabled': True}
        out = keys(setup_check.check_popt_cfg(cfg, beacon_switch=True, uds_partners=[]))
        self.assertIn('wz_ck_box_is_node', out)
        self.assertIn('wz_ck_uds_none', out)
        self.assertIn('wz_ck_pacsat_off', out)


class TestBbsNotes(unittest.TestCase):
    STATIONS = {'MD1ABC': USER, 'MD1ABC-7': NODE, 'MD1ABC-8': BOX}
    PORTS = {0: {'parm_StationCalls': ['MD1ABC-7']}, 1: {'parm_StationCalls': []}}

    def notes(self, ports):
        state = {'kind': bbs_wizard.KIND_PMS, 'box': 'MD1ABC-8', 'ports': ports}
        return {n.text_key: n for n in bbs_wizard.notes(state, {}, None, self.STATIONS, self.PORTS)}

    def test_node_on_the_same_port(self):
        n = self.notes([0])
        self.assertIn('wz_note_bb_node_ports', n)
        self.assertEqual(n['wz_note_bb_node_ports'].args, ('MD1ABC-7', 'MD1ABC-8'))

    def test_counter_check_other_port(self):
        self.assertNotIn('wz_note_bb_node_ports', self.notes([1]))

    def test_references_always_and_smtp(self):
        """ the BBS has an SMTP server since R70: the note names all three """
        n = self.notes([1])
        self.assertIn('wz_note_bb_mailsrv', n)
        self.assertIn('wz_note_bb_signatures', n)
        for row in STR_TABLE_WIZARD['wz_note_bb_mailsrv']:
            self.assertIn('POP3/NNTP/SMTP', row)

    def test_nothing_switched_on(self):
        """ the new notes carry no radio flag and the plan is unchanged by them """
        for key in ('wz_note_bb_node_ports', 'wz_note_bb_mailsrv', 'wz_note_bb_signatures'):
            note = self.notes([0]).get(key)
            self.assertFalse(getattr(note, 'radio', False), key)


class TestTexts(unittest.TestCase):
    def test_eleven_languages_same_placeholders(self):
        for key, row in _R66.items():
            self.assertEqual(len(row), len(LANG_IND), key)
            self.assertEqual(STR_TABLE_WIZARD[key], row, key)
            self.assertEqual({r.count('{}') for r in row}, {row[0].count('{}')}, key)
            self.assertTrue(all(r.strip() for r in row), key)
        self.assertEqual(_R66['wz_ck_box_is_node'][0].count('{}'), 2)


class TestOpeners(unittest.TestCase):
    def main_gui(self):
        return mock.MagicMock()

    def test_route_audit(self):
        from gui.wizard.core_link import open_route_audit
        gui = self.main_gui()
        open_route_audit(gui)
        gui.toplevel_manager.open_window.assert_called_once_with('route_audit')

    def manager_gui(self, windows):
        gui = self.main_gui()
        gui.toplevel_manager.open_settings_window.return_value = None     # as the real one: no window back
        gui.toplevel_manager.get_settings_windows.return_value = windows
        return gui

    def test_aprs_bulletins(self):
        """ open_settings_window gives no window back: the page is shown in the open settings windows """
        from gui.wizard import aprs_app
        aprs = mock.Mock()
        aprs.show_tab.return_value = True
        other = mock.Mock()
        other.show_tab.return_value = False
        gui = self.manager_gui([other, aprs])
        self.assertIs(aprs_app.open_aprs_bulletins(gui), aprs)
        gui.toplevel_manager.open_settings_window.assert_called_once_with('aprs_sett')
        aprs.show_tab.assert_called_once_with('aprs_bln_tx_settings')

    def test_bln_page_exists(self):
        """ the page key is one of the APRS settings window (guards a rename) """
        import ast
        from gui.wizard import aprs_app
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'gui/aprs/guiAPRS_Settings/guiAPRS_Settings_Main.py'), encoding='utf-8').read()
        keys = {n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        self.assertIn(aprs_app.APRS_BLN_TAB, keys)

    def test_counter_check_no_window(self):
        from gui.wizard import aprs_app
        self.assertIsNone(aprs_app.open_aprs_bulletins(self.manager_gui([])))

    def test_files_fix_pacsat(self):
        """ R66 gap 7: the fix opens Settings on the file transfer page; switches nothing """
        from gui.wizard import center_app
        win = mock.Mock()
        win.show_tab.return_value = True
        gui = self.manager_gui([win])
        self.assertIs(center_app._open_assistant(gui, setup_check.FIX_FILES), win)
        gui.toplevel_manager.open_settings_window.assert_called_once_with('all_sett')
        win.show_tab.assert_called_once_with('ft_settings')

    def test_setup_center_fixes(self):
        from gui.wizard import center_app
        gui = self.main_gui()
        center_app._open_assistant(gui, setup_check.FIX_BBS)
        gui.toplevel_manager.open_settings_window.assert_called_once_with('pms_all_sett')
        with mock.patch('gui.UserDB.guiUserDBsync.open_sync_window') as sync:
            center_app._open_assistant(gui, setup_check.FIX_UDS)
        sync.assert_called_once_with(gui)

    def test_uds_partners_none_on_refusal(self):
        from gui.wizard import center_app
        with mock.patch('gui.guiMain.ui_access.core_query', side_effect=RuntimeError('refused')):
            self.assertIsNone(center_app.uds_partners(object()))
        with mock.patch('gui.guiMain.ui_access.core_query', return_value=None):
            self.assertIsNone(center_app.uds_partners(object()))
        with mock.patch('gui.guiMain.ui_access.core_query', return_value=[]):
            self.assertEqual(center_app.uds_partners(object()), [])

    def test_fix_button_texts(self):
        for fix in (setup_check.FIX_BBS, setup_check.FIX_UDS):
            self.assertEqual(len(STR_TABLE_WIZARD['wz_sc_fix_' + fix]), len(LANG_IND))


class TestDonePageFit(unittest.TestCase):
    """ the done page with two follow-up buttons fits the wizard window (820x580) in all 11 languages, +10 % """

    def setUp(self):
        import tkinter as tk
        if not display_ok():
            self.skipTest('no display (use xvfb-run)')
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_fit(self):
        import tkinter.font as tkfont
        from core.wizard.model import ApplyResult
        from gui.gui_classes.guiCL_fit import overflow
        from gui.wizard.tk_wizard import WIN_H, WIN_W, WizardWindow
        from core.wizard import node_wizard
        for scale in (1.0, 1.1):
            for name in tkfont.names(self.root):
                f = tkfont.Font(root=self.root, name=name, exists=True)    # nametofont(root=) needs 3.10
                f.configure(size=int(round(abs(int(f.cget('size')) or 10) * scale)) * (1 if int(f.cget('size')) > 0
                                                                                      else -1))
            for lang in range(len(LANG_IND)):
                run = WizardRun(node_wizard.build({}, {}, {}))
                win = WizardWindow(run, master=self.root, lang_key='', lang=lang,
                                   followups=[('wz_rn_next_link', lambda: None),
                                              ('wz_next_route_audit', lambda: None)])
                run.finished = True
                run.results = [ApplyResult(True, 'wz_done_ok')]
                win.win.geometry(f'{WIN_W}x{WIN_H}+0+0')
                for child in win._body.winfo_children():
                    child.destroy()
                win._render_done()
                win.win.update()
                self.assertEqual(overflow(win.win), [], (scale, lang))
                win.win.destroy()


if __name__ == '__main__':
    unittest.main()
