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
