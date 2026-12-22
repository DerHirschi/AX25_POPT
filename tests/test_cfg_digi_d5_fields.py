import cli  # noqa: F401  (import order: avoids circular imports)
"""
R43 gap audit (KOORDINATION>AX25-60, DEV-AX25): the digipeater tab got fields for the PRIO 38 D3-D5 keys
rnr_frames_factor, digi_dm_on_fail, max_vias, digi_alias, ui_dupe_sec, ui_mh_rx_port; the send port choice
keeps tx_port_rule in step (a set rule wins at runtime, the window only wrote the two old flags before).

Tab tests need a display: run headless with xvfb-run -a (skipped without DISPLAY). Calls made up (MD<n>xxx).
"""
import unittest
from unittest.mock import patch

from ax25.ax25_l3.ax25Digi import tx_port_rule
from ax25.ax25_ports.ax25Port import DIGI_MAX_VIAS
from cfg import cfg_schema
from cfg.default_config import getNew_digi_cfg
from cfg.popt_config import Main_CFG
from cfg.string_tab_config import STR_TABLE_CONFIG
from cfg_tmpdir import TmpDataDirMixin
import tk_main_thread_gc  # noqa: F401
from gui.settings import digi_model as digi

NEW_KEYS = ('rnr_frames_factor', 'digi_dm_on_fail', 'max_vias', 'digi_alias', 'ui_dupe_sec', 'ui_mh_rx_port')


class ModelTest(unittest.TestCase):
    def test_form_has_the_new_keys(self):
        form = digi.form_from_cfg(getNew_digi_cfg())
        for key in NEW_KEYS:
            self.assertIn(key, form)
        self.assertEqual((form['rnr_frames_factor'], form['max_vias'], form['ui_dupe_sec'], form['digi_alias']),
                         ('2', '8', '0', ''))
        self.assertEqual((form['digi_dm_on_fail'], form['ui_mh_rx_port']), (True, False))

    def test_unchanged_form_saves_identical(self):
        cfg = getNew_digi_cfg()
        cfg.update(digi_enabled=True, digi_alias='MD2DIG-3', ui_dupe_sec=30, tx_port_rule='rx',
                   digi_ssid_port=False, digi_auto_port=False)
        new, errors = digi.collect(digi.form_from_cfg(cfg), cfg)
        self.assertEqual(errors, [])
        self.assertEqual(new, cfg)
        self.assertFalse(digi.is_changed(new, cfg))

    def test_values_written(self):
        cfg = getNew_digi_cfg()
        form = digi.form_from_cfg(cfg)
        form.update(rnr_frames_factor='0', max_vias=' 3 ', ui_dupe_sec='120', digi_alias=' md2dig-3 ',
                    digi_dm_on_fail=False, ui_mh_rx_port=True)
        new, errors = digi.collect(form, cfg)
        self.assertEqual(errors, [])
        self.assertEqual([new[k] for k in NEW_KEYS], [0, False, 3, 'MD2DIG-3', 120, True])
        self.assertTrue(digi.is_changed(new, cfg))
        form['digi_alias'] = ''
        new, errors = digi.collect(form, dict(cfg, digi_alias='MD2DIG-3'))
        self.assertEqual((errors, new['digi_alias']), ([], ''))

    def test_errors(self):
        form = digi.form_from_cfg(getNew_digi_cfg())
        form.update(rnr_frames_factor='11', max_vias='9', ui_dupe_sec='-1', digi_alias='NOT A CALL')
        new, errors = digi.collect(form, getNew_digi_cfg())
        self.assertEqual([e[0] for e in errors], ['rnr_frames_factor', 'max_vias', 'ui_dupe_sec', 'digi_alias'])
        self.assertEqual(errors[1], ('max_vias', 'cfg_err_number', ('cfg_digi_max_vias', 1, DIGI_MAX_VIAS)))
        self.assertEqual(errors[3], ('digi_alias', 'cfg_err_digi_alias', ('NOT A CALL',)))
        self.assertEqual(new['digi_alias'], '')                     # bad value: the stored one stays

    def test_set_rule_follows_the_choice(self):
        """ before, a set tx_port_rule kept its rule: the window choice wrote the old flags only """
        cfg = getNew_digi_cfg()
        cfg['tx_port_rule'] = 'mh'
        form = digi.form_from_cfg(cfg)
        self.assertEqual(form['tx_port'], 'mh')                     # the window shows what runs
        form['tx_port'] = 'rx'
        new, _errors = digi.collect(form, cfg)
        self.assertEqual(tx_port_rule(new), 'rx')                   # and the digi uses what was chosen
        self.assertTrue(digi.is_changed(new, cfg))

    def test_choice_without_rule_runs(self):
        for mode in digi.TX_PORT_MODES:
            form = digi.form_from_cfg(getNew_digi_cfg())
            form['tx_port'] = mode
            new, _errors = digi.collect(form, getNew_digi_cfg())
            self.assertEqual(tx_port_rule(new), mode)

    def test_mode_matches_the_digi(self):
        for cfg in (dict(), dict(tx_port_rule='rx'), dict(digi_ssid_port=False),
                    dict(digi_ssid_port=False, digi_auto_port=False), dict(tx_port_rule='bad')):
            self.assertEqual(digi.tx_port_mode(cfg), tx_port_rule(cfg), cfg)

    def test_schema_and_limits_agree(self):
        for key in ('rnr_frames_factor', 'max_vias', 'ui_dupe_sec'):
            entry = cfg_schema.find(f'digi_cfg.MD1ABC.{key}')
            self.assertEqual(tuple(entry['range']), digi.LIMITS[key], key)
        for key in ('tx_port_rule', 'digi_alias'):
            self.assertIsNotNone(cfg_schema.find(f'digi_cfg.MD1ABC.{key}'), key)

    def test_texts_in_all_languages(self):
        for key in ('cfg_digi_page_basic', 'cfg_digi_page_more', 'cfg_digi_rnr_factor', 'cfg_digi_more', 'cfg_digi_dm_on_fail', 'cfg_digi_alias',
                    'cfg_digi_max_vias', 'cfg_digi_more_hint', 'cfg_digi_ui', 'cfg_digi_ui_dupe',
                    'cfg_digi_ui_mh_rx', 'cfg_digi_ui_hint', 'cfg_err_digi_alias'):
            texts = STR_TABLE_CONFIG[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(texts), key)
            self.assertNotEqual(texts[2], texts[1], key)                # translated, not the English fallback


class TabTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        import tkinter as tk
        from tkinter import ttk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.cfg = Main_CFG()
        self._patches = [patch(name + '.POPT_CFG', self.cfg) for name in (
            'gui.settings.guiDigiSettings', 'gui.settings.settings_base')]
        for p in self._patches:
            p.start()
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.root.destroy()
        super().tearDown()

    def test_new_fields_save(self):
        from gui.settings.guiDigiSettings import DIGI_SettingsWin
        cfg = getNew_digi_cfg()
        cfg.update(digi_enabled=True, managed_digi=True, tx_port_rule='mh')
        self.cfg.set_digi_CFG({'MD1ABC': cfg})
        tab = DIGI_SettingsWin(self.notebook, None)
        self.notebook.add(tab, text='x')
        self.root.update()
        self.assertFalse(tab.has_changes())
        one = tab._tab_list['MD1ABC']
        one._vars['digi_alias'].set('md1abc-7')
        one._vars['ui_dupe_sec'].set('30')
        one._vars['max_vias'].set('4')
        one._vars['rnr_frames_factor'].set('3')
        one._vars['digi_dm_on_fail'].set(False)
        one._vars['ui_mh_rx_port'].set(True)
        one._vars['tx_port'].set('rx')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        saved = self.cfg.get_digi_CFG()['MD1ABC']
        self.assertEqual([saved[k] for k in NEW_KEYS], [3, False, 4, 'MD1ABC-7', 30, True])
        self.assertEqual(tx_port_rule(saved), 'rx')
        self.assertFalse(tab.has_changes())
        one._vars['digi_alias'].set('X Y')
        self.assertFalse(tab.save_config())
        self.assertEqual(tab.errors[0][0], 'digi_alias')


if __name__ == '__main__':
    unittest.main()
