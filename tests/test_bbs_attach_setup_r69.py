"""R69 KOORDINATION>BBS-168: a way to set up the 7PLUS file settings (attach_bl, attach_bl_max_kb,
attach_bl_max_parts, attach_bl_day_max, attach_unzip). Bulletins with files are off from the factory (user) and
for a config without the switch; the tab 'Files (7PLUS)' of the BBS settings, its model, the check of
bbs.cfg_apply and the error line that brings the tab to the front. Own tests of DEV-BBS; Tk part under xvfb."""
import os
import tkinter as tk
import unittest
from unittest import mock

import cli  # noqa: F401
from bbs import bbs_attach as attach
import bbs.bbs_cfg_check as chk
from cfg.default_config import getNew_BBS_cfg
from gui.bbs_gui.bbs_settings import attach_model as am
from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
from test_bbs_attach_bulletin_r69 import ROW, SMALL, Base, fake_bbs
from bbs.bbs_center_write import BbsCenterWrite
from tests.display_ok import display_ok


class Default(Base):
    def test_factory_values(self):
        cfg = getNew_BBS_cfg()
        self.assertEqual({k: cfg[k] for k in am.FIELDS},
                         {'attach_bl': False, 'attach_unzip': False, 'attach_bl_max_kb': 64,
                          'attach_bl_max_parts': 8, 'attach_bl_day_max': 3,
                          'attach_pn_day_kb': 2048})                  # R71 BBS-170
        self.assertEqual(chk.check_attach(cfg), [])
        self.assertIs(attach.BL_LIMITS, chk.ATTACH_BL_LIMITS)
        self.assertEqual(chk.ATTACH_BL_LIMITS['attach_bl_max_kb'][2], attach.MAX_FILE // 1024)

    def test_off_sends_no_bulletin_file(self):
        for cfg in (getNew_BBS_cfg(), {}, {'attach_bl_day_max': 50}, {'attach_bl': 'yes'}, {'attach_bl': 1}):
            bbs = fake_bbs()
            bbs.get_pms_cfg.return_value = dict(cfg, user='MD1BBS', regio='#BLN.DEU.EU')   # {}: without the key
            with self.subTest(cfg):
                self.assertEqual(BbsCenterWrite(lambda b=bbs: b, own_calls=lambda: ['MD1ABC']).send_7plus(
                    dict(ROW, name='a.bin', data=SMALL)), (attach.BL_DAY, []))
                bbs.new_msg.assert_not_called()

    def test_pn_files_without_the_switch(self):
        bbs = fake_bbs({'attach_bl': False})
        self.assertEqual(self.send(bbs, typ='P', to_call='MD2XYZ', name='a.bin', data=SMALL)[0], attach.OK)


class Model(unittest.TestCase):
    def test_round_trip_and_only_its_fields(self):
        pms = {'user': 'MD1BBS', 'attach_bl': True, 'attach_bl_max_kb': 100}
        form = am.form_from_cfg(pms)
        self.assertEqual(form, {'attach_bl': True, 'attach_unzip': False, 'attach_bl_max_kb': '100',
                                'attach_bl_max_parts': '8', 'attach_bl_day_max': '3',
                                'attach_pn_day_kb': '2048'})          # R71 BBS-170
        new, errors = am.collect(pms, dict(form, attach_bl_day_max=' 7 ', attach_unzip=True))
        self.assertEqual(errors, [])
        self.assertEqual(new, {'user': 'MD1BBS', 'attach_bl': True, 'attach_unzip': True, 'attach_bl_max_kb': 100,
                               'attach_bl_max_parts': 8, 'attach_bl_day_max': 7, 'attach_pn_day_kb': 2048})
        self.assertNotIn('attach_unzip', pms)                         # a copy

    def test_wrong_values_are_named_not_cut(self):
        _new, errors = am.collect({}, dict(am.form_from_cfg({}), attach_bl_max_kb='600', attach_bl_max_parts='x',
                                           attach_bl_day_max='-1'))
        self.assertEqual(errors, [('attach_bl_max_kb', 'bbs_err_range', '600 (1-512)'),
                                  ('attach_bl_max_parts', 'bbs_err_number', 'x'),
                                  ('attach_bl_day_max', 'bbs_err_range', '-1 (0-50)')])
        self.assertEqual({bss.tab_of(e[0]) for e in errors}, {'attach_settings'})
        line = bss.error_line(errors[0], 0)
        self.assertTrue(line.startswith('Größe je Sendung in KB'), line)

    def test_check_of_cfg_apply(self):
        errors, _w = chk.check_all({'user': 'MD1BBS', 'attach_bl': 'ja', 'attach_unzip': 1,
                                    'attach_bl_day_max': True, 'attach_bl_max_parts': 65}, {})
        self.assertEqual([e for e in errors if e[0].startswith('attach_')],
                         [('attach_bl', 'mailsrv_err_bool', 'ja'), ('attach_unzip', 'mailsrv_err_bool', 1),
                          ('attach_bl_max_parts', 'bbs_err_range', '65 (1-64)'),
                          ('attach_bl_day_max', 'bbs_err_number', True)])

    def test_texts(self):
        from fnc.str_fnc import get_strTab
        for key in ('bbs_tab_attach', 'bbs_grp_attach_bl', 'bbs_attach_bl_hint', 'bbs_grp_attach_rx',
                    'bbs_attach_unzip_hint') + tuple(f'bbs_lbl_{k}' for k in am.FIELDS):
            for lang in range(11):
                with self.subTest(key=key, lang=lang):
                    text = get_strTab(key, lang)
                    self.assertNotEqual(text, key)
                    self.assertNotIn('{', text)


class Tab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def tab(self, pms):
        from gui.bbs_gui.bbs_settings.guiBBS_Attach_Settings import BBSAttachSettings
        root_win = mock.Mock(get_root_pms_cfg=lambda: pms)
        tab = BBSAttachSettings(self.root, root_win)
        self.addCleanup(tab.destroy)
        return tab

    def test_greyed_while_off_and_saved_into_the_copy(self):
        pms = {'user': 'MD1BBS'}
        tab = self.tab(pms)
        self.assertFalse(tab.has_changes())
        self.assertTrue(all(e.instate(['disabled']) for e in tab._entries))
        tab._vars['attach_bl'].set(True)
        tab._states()
        self.assertFalse(any(e.instate(['disabled']) for e in tab._entries))
        tab._vars['attach_bl_day_max'].set('5')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertEqual((pms['attach_bl'], pms['attach_bl_day_max'], pms['attach_unzip']), (True, 5, False))
        tab.saved()
        self.assertFalse(tab.has_changes())

    def test_error_writes_nothing(self):
        pms = {'user': 'MD1BBS'}
        tab = self.tab(pms)
        tab._vars['attach_bl_max_kb'].set('9999')
        self.assertFalse(tab.save_config())
        self.assertEqual(pms, {'user': 'MD1BBS'})
        self.assertEqual(len(tab.error_lines()), 1)


if __name__ == '__main__':
    unittest.main()
