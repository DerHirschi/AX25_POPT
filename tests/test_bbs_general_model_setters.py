"""Lücken-Audit R42 (KOORDINATION>BBS-54/56, B1 A12/A16, A18): fwdneg_accept, fwdneg_send_path, fwdneg_block and
guest_sp_sysop had no setter (only a config import). The general tab model now reads and writes them. The GUI
widgets are DEV-GUI's. Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest

from cfg.default_config import getNew_BBS_cfg
from gui.bbs_gui.bbs_settings import general_model as gm


class Setters(unittest.TestCase):

    def test_defaults_shown_as_the_factory(self):
        form = gm.form_from_cfg(getNew_BBS_cfg())
        got = (form['fwdneg_accept'], form['fwdneg_send_path'], form['guest_sp_sysop'], form['fwdneg_block'])
        self.assertEqual(got, (False, True, False, ''))

    def test_old_config_without_the_keys(self):
        pms = {k: v for k, v in dict(getNew_BBS_cfg(), user='MD2BBS', regio='#AB.DEU.EU').items()
               if k not in ('fwdneg_accept', 'fwdneg_send_path', 'fwdneg_block', 'guest_sp_sysop')}
        form = gm.form_from_cfg(pms)
        self.assertTrue(form['fwdneg_send_path'])                  # default True, not False
        new, errors = gm.collect(pms, form)
        self.assertEqual(errors, [])
        self.assertNotIn('fwdneg_block', new)                       # an empty list the config lacked stays out

    def test_switch_on_and_block(self):
        pms = dict(getNew_BBS_cfg(), user='MD2BBS', regio='#AB.DEU.EU')
        form = dict(gm.form_from_cfg(pms), fwdneg_accept=True, fwdneg_send_path=False, guest_sp_sysop=True,
                    fwdneg_block='md5bbs-2, MD6BBS md5bbs')
        new, errors = gm.collect(pms, form)
        self.assertEqual(errors, [])
        self.assertEqual((new['fwdneg_accept'], new['fwdneg_send_path'], new['guest_sp_sysop'], new['fwdneg_block']),
                         (True, False, True, ['MD5BBS', 'MD6BBS']))

    def test_bad_block_entry_reported(self):
        pms = dict(getNew_BBS_cfg(), user='MD2BBS', regio='#AB.DEU.EU')
        new, errors = gm.collect(pms, dict(gm.form_from_cfg(pms), fwdneg_block='MD5BBS 12/34'))
        self.assertIn(('fwdneg_block', 'bbs_err_list_entry', '12/34'), errors)
        self.assertEqual(new['fwdneg_block'], ['MD5BBS'])

    def test_form_without_the_new_fields_changes_nothing(self):
        """ the GUI before its widgets: collect keeps the stored values """
        pms = dict(getNew_BBS_cfg(), user='MD2BBS', regio='#AB.DEU.EU', fwdneg_accept=True, fwdneg_block=['MD5BBS'])
        form = {k: v for k, v in gm.form_from_cfg(pms).items()
                if k not in ('fwdneg_accept', 'fwdneg_send_path', 'fwdneg_block', 'guest_sp_sysop')}
        new, _errors = gm.collect(pms, form)
        self.assertEqual((new['fwdneg_accept'], new['fwdneg_block']), (True, ['MD5BBS']))

    def test_labels_in_all_languages(self):
        from cfg import string_tab_bbs as st
        for key in ('bbs_lbl_fwdneg_accept', 'bbs_lbl_fwdneg_send_path', 'bbs_lbl_fwdneg_block',
                    'bbs_lbl_guest_sp_sysop', 'bbs_tip_guest_sp_sysop', 'bbs_tip_fwdneg_send_path',
                    'bbs_tip_fwdneg_block', 'bbs_fwdneg_no_bbs', 'bbs_fwdneg_col_info'):
            self.assertEqual(len(st._DE_EN[key]), 2, key)
            self.assertEqual(len(st._TR_BBS[key]), 9, key)


if __name__ == '__main__':
    unittest.main()
