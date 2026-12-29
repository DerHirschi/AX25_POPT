"""
PRIO 39 G6: AGWPE settings of a port (parm_agw_port, parm_agw_flow, parm_agw_outstanding).
* config schema (cfg/schema/ax25.py) and PORT_LIMITS: one source for schema, settings window and driver;
* port settings model (gui/settings/port_settings/agw_model.py via model.py): only AGWPE-TCP shows the fields,
  defaults save unchanged, checks with the limits;
* the tab itself (Tk, skipped without a display): fields, flow control enables the limit, save, DAMA hint.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from ax25.ax25_l2.ax25AGWPE import AGWPEHandler, AGW_PORT_ALL
from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.default_config import getNew_port_cfg
from cfg.schema import ax25 as schema
from fnc.str_fnc import get_strTab
from gui.settings.port_settings import model
from tests.display_ok import display_ok

KEYS = ('parm_agw_port', 'parm_agw_flow', 'parm_agw_outstanding')


def agw_cfg(**extra):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=1, parm_PortName='AGW', parm_PortTyp='AGWPE-TCP', parm_PortParm=('127.0.0.1', 8000),
               parm_kiss_is_on=False)     # as a saved AGWPE port has it (model.collect)
    cfg.update(extra)
    return cfg


class TestSchema(unittest.TestCase):
    def test_entries(self):
        entries = {e['path'].rsplit('.', 1)[1]: e for e in schema.ENTRIES if e['group'] == 'ax25.agwpe'}
        self.assertEqual(set(entries), set(KEYS))
        self.assertEqual(entries['parm_agw_port']['range'], PORT_LIMITS['parm_agw_port'])
        self.assertEqual(entries['parm_agw_outstanding']['range'], PORT_LIMITS['parm_agw_outstanding'])
        self.assertEqual(entries['parm_agw_flow']['type'], 'bool')
        self.assertIn('DAMA', entries['parm_agw_flow']['help'][0])
        for entry in entries.values():
            self.assertFalse(entry['remote'])
            self.assertTrue(entry['restart'])

    def test_driver_uses_the_same_limits(self):
        low, high = PORT_LIMITS['parm_agw_port']
        self.assertEqual(AGWPEHandler({'parm_agw_port': high}).agw_port, high)
        self.assertEqual(AGWPEHandler({'parm_agw_port': high + 1}).agw_port, AGW_PORT_ALL)
        self.assertEqual(AGWPEHandler({'parm_agw_port': low}).agw_port, AGW_PORT_ALL)
        low, high = PORT_LIMITS['parm_agw_outstanding']
        self.assertEqual(AGWPEHandler({'parm_agw_outstanding': high + 5}).outstanding_max, high)
        self.assertEqual(AGWPEHandler({'parm_agw_outstanding': low - 5}).outstanding_max, low)


class TestModel(unittest.TestCase):
    def test_only_agwpe_shows_the_fields(self):
        self.assertIn('agw', model.groups_of('AGWPE-TCP'))
        for choice in ('KISSTCP', 'KISSSER', 'AXIP', 'AX25KERNEL'):
            self.assertNotIn('agw', model.groups_of(choice), choice)

    def test_defaults_save_unchanged(self):
        cfg = agw_cfg()
        form = model.form_from_cfg(cfg)
        self.assertEqual(form['agw'], dict(agw_port='-1', agw_flow=False, agw_outstanding='8'))
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual([new[k] for k in KEYS], [-1, False, 8])

    def test_values_saved(self):
        cfg = agw_cfg()
        form = model.form_from_cfg(cfg)
        form['agw'].update(agw_port=' 1 ', agw_flow=True, agw_outstanding='4')
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual([new[k] for k in KEYS], [1, True, 4])

    def test_errors(self):
        cfg = agw_cfg()
        for field, value, error in (('agw_port', 'x', 'tn_err_number'), ('agw_port', '256', 'tn_err_range'),
                                    ('agw_port', '-2', 'tn_err_range'), ('agw_outstanding', '0', 'tn_err_range'),
                                    ('agw_outstanding', '65', 'tn_err_range'), ('agw_outstanding', '', 'tn_err_number')):
            with self.subTest(field=field, value=value):
                form = model.form_from_cfg(cfg)
                form['agw'][field] = value
                new, errors = model.collect(cfg, form)
                self.assertEqual([(f, e) for f, e, _a in errors], [(field, error)])
                key = 'parm_' + field
                self.assertEqual(new[key], cfg[key])            # old value kept, nothing saved anyway

    def test_other_types_keep_the_values(self):
        cfg = agw_cfg(parm_agw_port=2, parm_agw_flow=True)
        form = model.form_from_cfg(cfg)
        form['choice'] = 'KISSTCP'
        form['agw'].update(agw_port='x')            # not shown for KISS TCP: no check, no change
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual([new[k] for k in KEYS], [2, True, 8])

    def test_old_config_without_keys(self):
        cfg = agw_cfg()
        for key in KEYS:
            del cfg[key]
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        self.assertEqual([new[k] for k in KEYS], [-1, False, 8])

    def test_texts(self):
        for key in ('t2e_agw_port', 't2e_agw_port_tip', 't2e_agw_flow', 't2e_agw_flow_tip',
                    't2e_agw_outstanding'):
            for lang in (0, 1, 2, 10):
                self.assertTrue(get_strTab(key, lang), (key, lang))
        self.assertIn('DAMA', get_strTab('t2e_agw_flow_tip', 0))
        self.assertIn('DAMA', get_strTab('t2e_agw_flow_tip', 1))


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

    def setUp(self):
        from cfg.popt_config import POPT_CFG
        self.cfg_patch = patch.dict(POPT_CFG._config, {'stat_cfgs': {}, 'port_cfgs': {1: agw_cfg()}})
        self.cfg_patch.start()
        self.addCleanup(self.cfg_patch.stop)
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
        self.nb = ttk.Notebook(self.root)
        self.addCleanup(self.nb.destroy)
        self.setting = POPT_CFG._config['port_cfgs'][1]
        self.tab = PortSetTab(main, self.setting, self.nb, 1)
        self.nb.add(self.tab.tab, text='Port 1')

    def test_fields_and_save_unchanged(self):
        for name in ('agw_port', 'agw_flow', 'agw_outstanding'):
            self.assertIn(name, self.tab._vars)
        self.assertEqual(str(self.tab._agw_out.cget('state')), 'disabled')
        self.assertFalse(self.tab.need_reinit())
        before = dict(self.setting)
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual(self.setting, before)
        self.assertFalse(self.tab.need_reinit())

    def test_flow_on_enables_limit_and_saves(self):
        self.tab._vars['agw_flow'].set(True)
        self.tab._on_agw_flow()
        self.assertEqual(str(self.tab._agw_out.cget('state')), 'normal')
        self.tab._vars['agw_port'].set('1')
        self.tab._vars['agw_outstanding'].set('4')
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual([self.setting[k] for k in KEYS], [1, True, 4])
        self.assertTrue(self.tab.need_reinit())

    def test_bad_value_names_the_field(self):
        before = dict(self.setting)
        self.tab._vars['agw_port'].set('999')
        self.assertFalse(self.tab.set_vars_to_cfg())
        self.assertEqual(self.setting, before)
        label = get_strTab('t2e_agw_port', 0).rstrip(':')
        label_en = get_strTab('t2e_agw_port', 1).rstrip(':')
        self.assertTrue(any(line.startswith((label, label_en)) for line in self.tab.error_lines()),
                        self.tab.error_lines())

    def test_kiss_tcp_has_no_agw_fields(self):
        self.tab._type_var.set('KISSTCP')
        self.tab._on_type_change()
        self.assertNotIn('agw_port', self.tab._vars)


if __name__ == '__main__':
    unittest.main()
