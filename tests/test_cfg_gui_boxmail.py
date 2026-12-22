import cli  # noqa: F401  (import order: avoids circular imports)
"""
Box mail list (DEV-GUI, GUI>CONFIG-15): the switch gui_parm_boxmail_on (default on, local) and the mails
under data/userdata/<CALL>/boxmail/ are private mails, never part of a config export.
"""
import json
import os
import unittest

from cfg import cfg_schema as S, cfg_transfer as T
from cfg.constant import CFG_data_path, CFG_usertxt_path
from cfg.default_config import getNew_maniGUI_parm, getNew_station_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

CALL = 'MD1BOX'
MARK = 'BOXMAIL-PRIVATE-MARK'


class BoxmailSwitchTest(unittest.TestCase):
    def test_default_on(self):
        self.assertIs(getNew_maniGUI_parm()['gui_parm_boxmail_on'], True)

    def test_schema(self):
        entry = S.find('gui_main_parm.gui_parm_boxmail_on')
        self.assertEqual((entry['type'], entry['remote']), ('bool', False))


class StatusBarSizeTest(unittest.TestCase):
    # GUI>CONFIG-17: upper and lower status bar, font size and padding, default as before
    def test_defaults_and_schema(self):
        from cfg.schema.gui import STAT_BAR_PAD_RANGE, STAT_BAR_SIZE_RANGE
        gui = getNew_maniGUI_parm()
        for where in ('top', 'bottom'):
            size, pad = 'gui_parm_stat_bar_%s_size' % where, 'gui_parm_stat_bar_%s_pad' % where
            self.assertEqual((gui[size], gui[pad]), (9, 0))
            self.assertEqual(S.find('gui_main_parm.' + size)['range'], STAT_BAR_SIZE_RANGE)
            self.assertEqual(S.find('gui_main_parm.' + pad)['range'], STAT_BAR_PAD_RANGE)
            self.assertFalse(S.find('gui_main_parm.' + size)['remote'])
            self.assertFalse(S.validate('gui_main_parm.' + size, 30)[0])


class MainWindowKeysTest(unittest.TestCase):
    # GUI>CONFIG-20/-21: text font, protocol details open (window state); the QSO time stamp is per channel
    def test_defaults_and_schema(self):
        from cfg.schema import RUNTIME_SUBKEYS
        gui = getNew_maniGUI_parm()
        self.assertEqual((gui['gui_parm_text_font'], gui['gui_parm_ax25_details_open']), ('', False))
        self.assertNotIn('gui_parm_qso_timestamp', gui)
        # GUI>CONFIG-23: the extended status bar can be switched off - a setting, not window state
        self.assertIs(gui['gui_parm_ax25_details'], True)
        self.assertEqual(S.find('gui_main_parm.gui_parm_ax25_details')['type'], 'bool')
        self.assertNotIn('gui_parm_ax25_details', RUNTIME_SUBKEYS['gui_main_parm'])
        font = S.find('gui_main_parm.gui_parm_text_font')
        self.assertEqual((font['type'], font['max_len'], font['remote']), ('str', 64, False))
        self.assertTrue(S.validate('gui_main_parm.gui_parm_text_font', 'DejaVu Sans Mono')[0])
        self.assertFalse(S.validate('gui_main_parm.gui_parm_text_font', 'x' * 65)[0])
        self.assertIsNone(S.find('gui_main_parm.gui_parm_qso_timestamp'))
        # window state: never exported, an import keeps the local value
        self.assertIn('gui_parm_ax25_details_open', RUNTIME_SUBKEYS['gui_main_parm'])
        self.assertTrue(S.is_runtime_path('gui_main_parm.gui_parm_ax25_details_open'))

    def test_settings_page(self):
        # DEV-Koordination for DEV-GUI-2 (R41): last shown settings page, window state over a restart
        from cfg.schema import RUNTIME_SUBKEYS
        from cfg.settings_page import page_to_store, settings_page
        self.assertEqual(getNew_maniGUI_parm()['gui_parm_settings_page'], '')
        self.assertIn('gui_parm_settings_page', RUNTIME_SUBKEYS['gui_main_parm'])
        self.assertIsNone(S.find('gui_main_parm.gui_parm_settings_page'))
        self.assertFalse(S.remote_writable('gui_main_parm.gui_parm_settings_page'))
        pages = ['general', 'ports', 'transfer']
        self.assertEqual(settings_page('ports', pages), 'ports')
        for stored in ('', 'gone', None, 7, ['ports']):              # factory value or unknown: the first page
            self.assertEqual(settings_page(stored, pages), 'general', stored)
        self.assertEqual(settings_page('ports', []), '')
        self.assertEqual((page_to_store('ports'), page_to_store(None), page_to_store('x' * 65)), ('ports', '', ''))


class BoxmailNotExportedTest(TmpDataDirMixin, unittest.TestCase):
    def test_export_leaves_boxmail_out(self):
        cfg = Main_CFG()
        self.assertTrue(cfg.set_stat_CFG_fm_conf(dict(getNew_station_cfg(), stat_parm_Call=CALL)))
        box = os.path.join(CFG_data_path + CFG_usertxt_path, CALL, 'boxmail', 'MD1BBS')
        os.makedirs(os.path.join(box, 'msg'))
        with open(os.path.join(box, 'msg', '1.txt'), 'w') as file:
            file.write(MARK)
        with open(os.path.join(box, 'index.json'), 'w') as file:
            json.dump({'1': {'subject': MARK}}, file)
        text = T.dumps_export(T.build_export(cfg, sections=list(T.SECTIONS)))
        self.assertIn(CALL, text)                   # the station is exported ...
        self.assertNotIn(MARK, text)                # ... its box mails are not
        self.assertNotIn('boxmail/', text)


if __name__ == '__main__':
    unittest.main()
