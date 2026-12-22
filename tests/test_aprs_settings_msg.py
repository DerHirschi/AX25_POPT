"""
Gap audit R42 U6 (KOORDINATION>APRS-33): the APRS message and bulletin keys get fields (settings tab "Messages"):
aprs_msg_path, aprs_msg_port_paths, aprs_msg_reply_ack, aprs_bln_alarm, aprs_bln_realarm_min, aprs_bln_alarm_is,
aprs_bln_groups. Factory values stay (unchanged keys are not written), invalid input warns and keeps the old value.
"""
import unittest

from ax25aprs.aprs_msg_store import bln_groups_from_text, msg_default_path, msg_path_check
from test_aprs_silent_errors import _TkCase

MOD = 'gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Msg'


class TestCheckers(unittest.TestCase):
    def test_path(self):
        self.assertEqual(msg_path_check('wide1-1, WIDE2-1'), (['WIDE1-1', 'WIDE2-1'], []))
        self.assertEqual(msg_path_check('WIDE1-1>WIDE2-2'), (['WIDE1-1', 'WIDE2-2'], []))
        self.assertEqual(msg_path_check(''), ([], []))
        self.assertEqual(msg_path_check('WIDE1-1,WI;DE,TOOLONGCALL1')[1], ['WI;DE', 'TOOLONGCALL1'])
        hops, bad = msg_path_check(','.join(f'MD{n}DIG' for n in range(1, 11)))
        self.assertEqual(len(hops), 8)
        self.assertEqual(sorted(bad), ['MD10DIG', 'MD9DIG'])     # MD10DIG no call, MD9DIG the 9th hop

    def test_groups(self):
        self.assertEqual(bln_groups_from_text('wx, club wx'), (['WX', 'CLUB'], []))
        self.assertEqual(bln_groups_from_text('TOOLONG a-b ok'), (['OK'], ['TOOLONG', 'A-B']))
        self.assertEqual(bln_groups_from_text(''), ([], []))
        names, bad = bln_groups_from_text(' '.join(f'G{n}' for n in range(25)), 20)
        self.assertEqual((len(names), len(bad)), (20, 5))


class TestTab(_TkCase):
    def setUp(self):
        super().setUp()
        self.root_win.cfg = {}                  # an old config: none of the keys present
        self.warn = self.patch(f'{MOD}.messagebox.showwarning')
        self.patch(f'{MOD}.radio_cfg_ids', return_value=[0, 1])

    def tab(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Msg import APRSmsgSettings
        return APRSmsgSettings(self.root, self.root_win)

    def test_factory_values_shown_and_not_written(self):
        tab = self.tab()
        self.assertEqual(tab.path_var.get(), 'WIDE1-1,WIDE2-1')
        self.assertTrue(tab.reply_ack_var.get())
        self.assertTrue(tab.bln_alarm_var.get())
        self.assertFalse(tab.bln_is_var.get())
        self.assertEqual(tab.realarm_var.get(), '5')
        self.assertFalse(tab.save_config())     # never a reinit
        self.assertEqual(self.root_win.cfg, {})
        self.assertEqual(self.warn.call_count, 0)

    def test_path_saved_normalized(self):
        tab = self.tab()
        tab.path_var.set('wide2-2')
        tab.save_config()
        self.assertEqual(self.root_win.cfg, {'aprs_msg_path': 'WIDE2-2'})
        self.assertEqual(msg_default_path(0, self.root_win.cfg), ['WIDE2-2'])

    def test_empty_path_is_direct(self):
        tab = self.tab()
        tab.path_var.set('')
        tab.save_config()
        self.assertEqual(msg_default_path(0, self.root_win.cfg), [])

    def test_invalid_path_warns_and_keeps(self):
        self.root_win.cfg = {'aprs_msg_path': 'WIDE1-1'}
        tab = self.tab()
        tab.path_var.set('WIDE1-1,WI;DE')
        tab.save_config()
        self.assertEqual(self.warn.call_count, 1)
        self.assertEqual(self.root_win.cfg['aprs_msg_path'], 'WIDE1-1')

    def test_port_path_direct_and_general(self):
        tab = self.tab()
        tab.tree.selection_set('1')
        tab._on_select()
        tab.own_var.set(True)
        tab.port_path_var.set('')
        self.assertTrue(tab.apply_port())
        tab.save_config()
        self.assertEqual(self.root_win.cfg, {'aprs_msg_port_paths': {'1': ''}})
        self.assertEqual(msg_default_path(1, self.root_win.cfg), [])                # direct
        self.assertEqual(msg_default_path(0, self.root_win.cfg), ['WIDE1-1', 'WIDE2-1'])     # general

    def test_port_edit_taken_on_save_without_apply(self):
        tab = self.tab()
        tab.tree.selection_set('0')
        tab._on_select()
        tab.own_var.set(True)
        tab.port_path_var.set('md1dig')
        tab.save_config()
        self.assertEqual(self.root_win.cfg['aprs_msg_port_paths'], {'0': 'MD1DIG'})

    def test_gone_port_kept(self):
        self.root_win.cfg = {'aprs_msg_port_paths': {7: 'WIDE1-1'}}
        tab = self.tab()
        tab.reply_ack_var.set(False)
        tab.save_config()
        self.assertEqual(self.root_win.cfg['aprs_msg_port_paths'], {7: 'WIDE1-1'})     # untouched
        self.assertIs(self.root_win.cfg['aprs_msg_reply_ack'], False)

    def test_bulletin_fields(self):
        tab = self.tab()
        tab.bln_alarm_var.set(False)
        tab.bln_is_var.set(True)
        tab.realarm_var.set('0')
        tab.groups_var.set('wx, TOOLONG')
        tab.save_config()
        self.assertEqual(self.warn.call_count, 1)                                     # TOOLONG left out
        self.assertEqual(self.root_win.cfg, {'aprs_bln_alarm': False, 'aprs_bln_alarm_is': True,
                                             'aprs_bln_realarm_min': 0, 'aprs_bln_groups': ['WX']})

    def test_realarm_typo_warns_and_keeps(self):
        self.root_win.cfg = {'aprs_bln_realarm_min': 15}
        tab = self.tab()
        tab.realarm_var.set('1x')
        tab.save_config()
        self.assertEqual(self.warn.call_count, 1)
        self.assertEqual(self.root_win.cfg['aprs_bln_realarm_min'], 15)
        self.assertEqual(tab.realarm_var.get(), '15')

    def test_fits_without_scrolling(self):
        """ the settings window is 690 px high (1280x720); notebook area below the buttons ~ 600 px """
        for lang in range(11):
            with self.subTest(lang=lang):
                self.patch(f'{MOD}.POPT_CFG.get_guiCFG_language', return_value=lang)
                tab = self.tab()
                tab.update_idletasks()
                self.assertLessEqual(tab.winfo_reqheight(), 560)
                self.assertLessEqual(tab.winfo_reqwidth(), 640)
                tab.destroy()

    def test_strings_in_all_languages(self):
        from fnc.str_fnc import get_strTab
        for key in ('aprs_msg_settings', 'aprs_ms_path_tip', 'aprs_ms_err_path', 'aprs_ms_bln_groups_tip'):
            texts = {get_strTab(key, lang, warning=False) for lang in range(11)}
            self.assertGreater(len(texts), 5, key)


if __name__ == '__main__':
    unittest.main()
