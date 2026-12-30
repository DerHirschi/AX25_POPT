"""
U4 (Lücken-Audit R42, KOORDINATION>AX25-47): port keys that had no field in the port window.
* parm_full_duplex, parm_axip_watch (AXIP) and parm_kernel_outgoing (AX.25 kernel) in the connection group
  (gui/settings/port_settings/link_model.py via model.py);
* parm_digi_TXD_factor in the expert part of the protocol tab (protocol_model.EXPERT_DIGI);
* an unchanged port saves byte-identical (also with odd stored values), factory values stay, old configs load;
* the tab itself (Tk, skipped without a display): fields shown per type, saved.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import pickle
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from ax25.ax25_ports.kernel_const import KERNEL_OUTGOING_MODES
from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.default_config import getNew_port_cfg
from gui.settings.port_settings import link_model, model, protocol_model
from tests.display_ok import display_ok

KEYS = ('parm_full_duplex', 'parm_axip_watch', 'parm_kernel_outgoing', 'parm_axip_i_dupe_s')


def port_cfg(typ='AXIP', **extra):
    cfg = getNew_port_cfg()
    parm = ('0.0.0.0', 10093) if typ == 'AXIP' else ('ax0', 0)
    cfg.update(parm_PortNr=1, parm_PortName='Port', parm_PortTyp=typ, parm_PortParm=parm)
    cfg.update(extra)
    return cfg


def save(cfg, **link):
    form = model.form_from_cfg(cfg)
    form['link'].update(link)
    return model.collect(cfg, form)


class TestLinkModel(unittest.TestCase):
    def test_groups_per_type(self):
        axip, kernel = link_model.GROUP_AXIP, link_model.GROUP_KERNEL
        for choice, expected in (('AXIP', {axip}), ('AX25KERNEL', {kernel}), ('KISSTCP', set()),
                                 ('KISSSER', set()), ('AGWPE-TCP', set()), (model.slave_choice(0), set()),
                                 (model.master_choice(0), set())):
            with self.subTest(choice=choice):
                self.assertEqual(model.groups_of(choice) & {axip, kernel}, expected)

    def test_factory_form(self):
        self.assertEqual(model.form_from_cfg(port_cfg())['link'],
                         dict(full_duplex=False, axip_watch=True, kernel_outgoing='monitor', axip_i_dupe='0'))
        self.assertEqual(link_model.DEFAULTS, {k: getNew_port_cfg()[k] for k in KEYS})

    def test_unchanged_port_byte_identical(self):
        for typ in ('AXIP', 'AX25KERNEL', 'KISSTCP'):
            for odd in ({}, dict(parm_full_duplex=0, parm_axip_watch=1, parm_kernel_outgoing='kaputt',
                                 parm_axip_i_dupe_s=999)):
                with self.subTest(typ=typ, odd=odd):
                    cfg = port_cfg(typ, **odd)
                    cfg.update(model.collect(cfg, model.form_from_cfg(cfg))[0])     # saved once by the window
                    new, errors = save(cfg)
                    self.assertEqual(errors, [])
                    self.assertEqual(pickle.dumps(new, 2), pickle.dumps(cfg, 2))

    def test_old_config_without_keys(self):
        cfg = port_cfg()
        for key in KEYS:
            del cfg[key]
        new, errors = save(cfg)
        self.assertEqual(errors, [])
        for key in KEYS:
            self.assertNotIn(key, new)

    def test_axip_values_saved(self):
        new, errors = save(port_cfg(), full_duplex=True, axip_watch=False)
        self.assertEqual(errors, [])
        self.assertEqual((new['parm_full_duplex'], new['parm_axip_watch']), (True, False))

    def test_axip_i_dupe_field(self):
        """ R43 AX25-52: window of the I-frame duplicate filter """
        new, errors = save(port_cfg(), axip_i_dupe=' 10 ')
        self.assertEqual((errors, new['parm_axip_i_dupe_s']), ([], 10))
        low, high = PORT_LIMITS['parm_axip_i_dupe_s']
        for text, err in (('61', ('axip_i_dupe', 'tn_err_range', (low, high))),
                          ('x', ('axip_i_dupe', 'tn_err_number', ()))):
            with self.subTest(text=text):
                new, errors = save(port_cfg(), axip_i_dupe=text)
                self.assertEqual(errors, [err])
                self.assertEqual(new['parm_axip_i_dupe_s'], 0)

    def test_kernel_mode_saved(self):
        for mode in KERNEL_OUTGOING_MODES:
            with self.subTest(mode=mode):
                new, errors = save(port_cfg('AX25KERNEL'), kernel_outgoing=mode)
                self.assertEqual((errors, new['parm_kernel_outgoing']), ([], mode))
        new, _ = save(port_cfg('AX25KERNEL', parm_kernel_outgoing='kaputt'), kernel_outgoing='no mode')
        self.assertEqual(new['parm_kernel_outgoing'], 'kaputt')       # unknown stored value is left alone

    def test_hidden_fields_are_not_saved(self):
        new, _ = save(port_cfg('KISSTCP'), full_duplex=True, axip_watch=False, kernel_outgoing='rx')
        self.assertEqual([new[k] for k in KEYS], [getNew_port_cfg()[k] for k in KEYS])
        new, _ = save(port_cfg('AX25KERNEL'), full_duplex=True)
        self.assertFalse(new['parm_full_duplex'])


class TestFrmrResetsField(unittest.TestCase):
    def test_expert_field(self):
        """ AX-FRMR1: parm_frmr_resets_max in the expert part (Acknowledge) """
        self.assertIn(('frmr_resets_max', 'parm_frmr_resets_max'), protocol_model.EXPERT_ACK)
        cfg = port_cfg('KISSTCP')
        form = protocol_model.form_of(cfg)
        new, errors = {}, []
        form['frmr_resets_max'] = '5'
        protocol_model.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual((new, errors), (dict(parm_frmr_resets_max=5), []))
        new, errors = {}, []
        form['frmr_resets_max'] = '0'
        protocol_model.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual(([e[0] for e in errors], new), (['frmr_resets_max'], {}))


class TestT1HoldTotalField(unittest.TestCase):
    def test_expert_field(self):
        """ Cleanup N1: parm_T1_hold_total in the expert part (Acknowledge), 0 allowed (no limit) """
        self.assertIn(('t1_hold_total', 'parm_T1_hold_total'), protocol_model.EXPERT_ACK)
        cfg = port_cfg('KISSTCP')
        for text, want, bad in (('0', dict(parm_T1_hold_total=0), []), ('900', dict(parm_T1_hold_total=900), []),
                                ('3601', {}, ['t1_hold_total'])):
            with self.subTest(text=text):
                form = protocol_model.form_of(cfg)
                form['t1_hold_total'] = text
                new, errors = {}, []
                protocol_model.apply_to_cfg(new, cfg, form, errors)
                self.assertEqual((new, [e[0] for e in errors]), (want, bad))


class TestT1HoldDcdField(unittest.TestCase):
    def test_expert_switch(self):
        """ gap audit R71: rule 7 (parm_T1_hold_dcd) as a port switch on the AX.25 page, factory off; not an expert
        value (the expert page is full at 1280x720) """
        self.assertIn(('t1_hold_dcd', 'parm_T1_hold_dcd'), protocol_model.AX25_TIMER)
        self.assertNotIn('parm_T1_hold_dcd', dict(protocol_model.EXPERT).values())
        self.assertEqual(protocol_model.type_of('t1_hold_dcd'), 'bool')
        cfg = port_cfg('KISSTCP')
        form = protocol_model.form_of(cfg)
        self.assertIs(form['t1_hold_dcd'], False)
        new, errors = {}, []
        protocol_model.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual((new, errors), ({}, []))                     # unchanged: nothing written
        form['t1_hold_dcd'] = True
        protocol_model.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual((new, errors), (dict(parm_T1_hold_dcd=True), []))
        cfg['parm_T1_hold_dcd'] = True
        self.assertIs(protocol_model.form_of(cfg)['t1_hold_dcd'], True)

    def test_tip_names_the_dcd_source(self):
        from cfg.string_tab_tnc2emu import STR_TABLE_TNC2EMU
        for lang, tip in enumerate(STR_TABLE_TNC2EMU['t2e_t1_hold_dcd_tip']):
            self.assertIn('Dire Wolf', tip, lang)
            self.assertIn('GPIO', tip, lang)                     # KOORDINATION 27.12. D7: both sources
            self.assertIn('DCD', STR_TABLE_TNC2EMU['t2e_t1_hold_dcd'][lang], lang)


class TestDigiWait(unittest.TestCase):
    def test_field_in_the_expert_part(self):
        self.assertIn(('digi_txd_factor', 'parm_digi_TXD_factor'), protocol_model.EXPERT)
        self.assertEqual(protocol_model.range_of('digi_txd_factor'), PORT_LIMITS['parm_digi_TXD_factor'])

    def test_saved_and_checked(self):
        cfg = port_cfg('KISSTCP')
        form = protocol_model.form_of(cfg)
        new, errors = {}, []
        protocol_model.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual((new, errors), ({}, []))                     # unchanged: nothing written
        form['digi_txd_factor'] = '0'
        protocol_model.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual((new, errors), (dict(parm_digi_TXD_factor=0), []))
        new, errors = {}, []
        form['digi_txd_factor'] = str(PORT_LIMITS['parm_digi_TXD_factor'][1] + 1)
        protocol_model.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual(new, {})
        self.assertEqual([e[0] for e in errors], ['digi_txd_factor'])


class TestTexts(unittest.TestCase):
    def test_eleven_languages(self):
        from cfg.string_tab_tnc2emu import STR_TABLE_TNC2EMU
        keys = ['t2e_grp_digi', 't2e_digi_txd_factor', 't2e_digi_txd_factor_tip', 't2e_frmr_resets_max',
                't2e_frmr_resets_max_tip', 't2e_t1_hold_total', 't2e_t1_hold_total_tip',
                't2e_t1_hold_dcd', 't2e_t1_hold_dcd_tip']
        for field, label in link_model.FIELD_LABELS.items():
            keys += [label, label + '_tip']
        keys += list(link_model.MODE_LABELS.values())
        for key in keys:
            row = STR_TABLE_TNC2EMU[key]
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
        self.assertNotEqual(STR_TABLE_TNC2EMU['t2e_axip_watch_tip'][2], STR_TABLE_TNC2EMU['t2e_axip_watch_tip'][1])


class TestTab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def make_tab(self, cfg):
        from cfg.popt_config import POPT_CFG
        cfg.update(model.collect(cfg, model.form_from_cfg(cfg))[0])     # as the window saved it
        cfg_patch = patch.dict(POPT_CFG._config, {'stat_cfgs': {}, 'port_cfgs': {1: cfg}})
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)
        pm = MagicMock()
        pm.get_all_ports_f_cfg.return_value = {}
        pm.get_multi_ch_master_ports.return_value = {}
        pm.get_dualPort_primary_PH.return_value = None
        popt = MagicMock()
        popt.port_manager = pm
        popt.get_mcast_server.return_value.get_mcast_port.return_value = None
        main = SimpleNamespace(get_popt_handler=lambda: popt, style_name='default',
                               switch_mcast_chb=lambda *a: None)
        from tkinter import ttk
        from gui.settings.guiPortSettings import PortSetTab
        nb = ttk.Notebook(self.root)
        self.addCleanup(nb.destroy)
        self.setting = POPT_CFG._config['port_cfgs'][1]
        tab = PortSetTab(main, self.setting, nb, 1)
        nb.add(tab.tab, text='Port 1')
        return tab

    def test_axip_fields_saved(self):
        tab = self.make_tab(port_cfg())
        self.assertNotIn('kernel_outgoing', tab._vars)
        before = pickle.dumps(dict(self.setting), 2)
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertEqual(pickle.dumps(dict(self.setting), 2), before)
        tab._vars['full_duplex'].set(True)
        tab._vars['axip_watch'].set(False)
        tab._vars['p_digi_txd_factor'].set('2')
        tab._vars['p_frmr_resets_max'].set('6')
        tab._vars['p_t1_hold_total'].set('600')
        tab._vars['axip_i_dupe'].set('20')
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertEqual((self.setting['parm_full_duplex'], self.setting['parm_axip_watch'],
                          self.setting['parm_digi_TXD_factor'], self.setting['parm_frmr_resets_max'],
                          self.setting['parm_axip_i_dupe_s'], self.setting['parm_T1_hold_total']),
                         (True, False, 2, 6, 20, 600))
        tab._vars['axip_i_dupe'].set('99')
        self.assertFalse(tab.set_vars_to_cfg())
        self.assertTrue(any('60' in line for line in tab.error_lines()), tab.error_lines())

    def test_t1_hold_dcd_switch_saved(self):
        """ gap audit R71: the switch sits on the AX.25 page, off from the factory, saved per port """
        tab = self.make_tab(port_cfg())
        self.assertIs(tab._vars['p_t1_hold_dcd'].get(), False)
        before = pickle.dumps(dict(self.setting), 2)
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertEqual(pickle.dumps(dict(self.setting), 2), before)     # untouched: byte-identical
        tab._vars['p_t1_hold_dcd'].set(True)
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertIs(self.setting['parm_T1_hold_dcd'], True)

    def test_kernel_mode_saved(self):
        tab = self.make_tab(port_cfg('AX25KERNEL'))
        self.assertNotIn('full_duplex', tab._vars)
        names = dict(tab._kernel_out_names)
        tab._vars['kernel_outgoing'].set(names['ignore'])
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertEqual(self.setting['parm_kernel_outgoing'], 'ignore')
        self.assertTrue(tab.need_reinit())


if __name__ == '__main__':
    unittest.main()
