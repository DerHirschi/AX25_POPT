"""
R73 gap audit R1/R2/R6: in a remote GUI three places stayed empty or grey without a reason.
R1  Converse window: converse.win_state refused (needs role 'admin' / only local) showed "Converse is not running".
R2  PRP-Admin > Console, mode Linux shell: prp.shell_client is CORE_ONLY, rows() never answers - the state line
    stayed empty; the quick switch "allow console" on Settings > PRP went grey with its normal tooltip.
R6  Settings > GPIO, frame Remote GPIO: without the answer of gpio.remote_sensors only the released sensors are
    listed - the info line says so (rg_s_sens_partial; the frame test covers it on the real facade).
"""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from cfg.string_tab_automation import STR_TABLE_AUTOMATION
from cfg.string_tab_converse import STR_TABLE_CONVERSE
from gui.converse_win import model


class TestEmptyReason(unittest.TestCase):
    def test_refusals_named(self):
        self.assertEqual(model.empty_reason("converse.win_state: needs role 'admin'"), 'cw_need_admin')
        self.assertEqual(model.empty_reason('converse.win_state: only from the local user interface'),
                         'cw_local_only')
        for other in ('', None, 'timeout', 'no connection to the core'):
            self.assertEqual(model.empty_reason(other), 'cw_no_converse', other)

    def test_texts_in_eleven_languages(self):
        for key in ('cw_need_admin', 'cw_local_only'):
            self.assertEqual(len(STR_TABLE_CONVERSE[key]), 11, key)
            self.assertTrue(all(t.strip() for t in STR_TABLE_CONVERSE[key]), key)
        self.assertEqual(len(STR_TABLE_AUTOMATION['rg_s_sens_partial']), 11)
        self.assertTrue(all(t.strip() for t in STR_TABLE_AUTOMATION['rg_s_sens_partial']))
        tips = STR_TABLE_AUTOMATION['rg_s_sens_partial_tip']
        self.assertEqual(len(tips), 11)
        for short, tip in zip(STR_TABLE_AUTOMATION['rg_s_sens_partial'], tips):    # the line: the tip's first part
            self.assertTrue(tip.lower().startswith(short.lower()), (short, tip))

    def test_local_text_is_the_core_one(self):
        from core.ui_port import net_admin
        self.assertEqual(model.empty_reason(f'x: {net_admin.LOCAL_TEXT}'), 'cw_local_only')

    def test_poller_keeps_the_refusal(self):
        from gui.converse_win.window import StatePoller
        p = StatePoller(None)
        p._done(False, "converse.win_state: needs role 'admin'")
        self.assertEqual((p._value, p.error), (None, "converse.win_state: needs role 'admin'"))
        p._done(True, '', {'rows': []})
        self.assertEqual(p.error, '')


class NoAnswerLink:
    """ ShellLink of a remote GUI: prp.shell_client refused, no rows """

    def rows(self, since=0):
        return None

    def remote(self):
        return True


class TestConsoleRemote(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_state_line_names_the_core(self):
        from gui.prp.admin import tab_console as tc
        from gui.prp.admin.theme import tr
        tab = tc.ConsoleTab(self.root, SimpleNamespace(fonts=SimpleNamespace(mono='TkFixedFont',
                                                                             mono_bold='TkFixedFont')))
        with mock.patch.object(tc, 'ShellLink', lambda _prp: NoAnswerLink()):
            tab.set_station(SimpleNamespace(ch_id=1, uid='u', to_call_str='MD2ABC'), None)
        tab._mode.set('sh')
        tab._mode_changed()
        tab._sh.refresh()
        self.assertEqual(tab._sh._state_lbl.cget('text'), tr('prp_sh_core_only'))
        self.assertTrue(tab._sh._buttons['open'].instate(['disabled']))

    def test_shell_link_remote(self):
        from gui.prp.admin.shell_link import ShellLink
        link = ShellLink(SimpleNamespace(ch_id=1, uid='u', _owner=object()))
        with mock.patch('gui.settings.core_link.remote', lambda win: True):
            self.assertTrue(link.remote())
        with mock.patch('gui.settings.core_link.remote', side_effect=RuntimeError('no window')):
            self.assertFalse(link.remote())

    def test_quick_switch_tooltip_says_why(self):
        from gui.gui_classes.guiCL_tooltip import Tooltip
        from gui.settings.guiPRPSettings import PRPSettings
        from fnc.str_fnc import get_strTab
        check = SimpleNamespace(winfo_exists=lambda: True, state=lambda s=None: None)
        var = tk.BooleanVar(self.root)
        tip = Tooltip(tk.Label(self.root), 'x')
        get = lambda key: get_strTab(key, 1)        # noqa: E731
        fake = SimpleNamespace(_shell_check=check, _shell_on_var=var, _shell_tip=tip, _getTabStr=get,
                               _shell_proxy=SimpleNamespace(state=mock.Mock(side_effect=RuntimeError('refused'))))
        PRPSettings._update_shell_state(fake)
        self.assertTrue(tip.text.startswith(get('prp_sh_core_only')))
        fake._shell_proxy.state = lambda: {'on': True}
        PRPSettings._update_shell_state(fake)
        self.assertFalse(tip.text.startswith(get('prp_sh_core_only')))
        self.assertTrue(var.get())


if __name__ == '__main__':
    unittest.main()
