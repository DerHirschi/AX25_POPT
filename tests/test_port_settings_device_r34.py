"""
R34: device settings of a port in schema and port window.
* parm_serial_apply_lines (KISS serial), parm_kiss_smack (KISS window), parm_dev_reconnect and
  parm_dev_backoff_max (KISS TCP/serial, AGWPE, AX.25 kernel, Dire Wolf) in cfg/schema/ax25.py;
* port settings model (gui/settings/port_settings/device_model.py via model.py): which type shows what,
  an unchanged port saves byte-identical (also with odd stored values), checks with PORT_LIMITS;
* the tab itself (Tk, skipped without a display): fields in the scroll area, restart off disables the pause,
  save, error names the field.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import pickle
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from ax25.ax25_l2.ax25Kiss import SMACK_MODES
from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.default_config import getNew_port_cfg
from cfg.schema import ax25 as schema
from fnc.str_fnc import get_strTab
from gui.settings.port_settings import device_model, model
from tests.display_ok import display_ok

KEYS = ('parm_serial_apply_lines', 'parm_dev_reconnect', 'parm_dev_backoff_max')


def port_cfg(typ='KISSSER', **extra):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=1, parm_PortName='TNC', parm_PortTyp=typ, parm_PortParm=('/dev/ttyUSB0', 9600))
    cfg.update(extra)
    return cfg


def save_unchanged(cfg):
    new, errors = model.collect(cfg, model.form_from_cfg(cfg))
    return new, errors


class TestSchema(unittest.TestCase):
    def setUp(self):
        self.entries = {e['path'].rsplit('.', 1)[1]: e for e in schema.ENTRIES}

    def test_entries(self):
        for key in KEYS + ('parm_kiss_smack',):
            entry = self.entries[key]
            self.assertFalse(entry['remote'], key)
            self.assertTrue(entry['restart'], key)
            self.assertEqual(entry['protect'], 'access_port', key)
            self.assertTrue(entry['help'][0] and entry['help'][1], key)
        self.assertEqual(self.entries['parm_serial_apply_lines']['group'], 'ax25.serial')
        self.assertEqual(self.entries['parm_kiss_smack']['group'], 'ax25.kiss')
        self.assertEqual(self.entries['parm_dev_reconnect']['group'], 'ax25.device')
        self.assertIn('ax25.device', schema.GROUPS)
        self.assertEqual(self.entries['parm_dev_backoff_max']['range'], PORT_LIMITS['parm_dev_backoff_max'])
        self.assertEqual(self.entries['parm_dev_backoff_max']['unit'], 's')

    def test_smack_choices_are_the_driver_modes(self):
        self.assertEqual(tuple(value for value, _names in self.entries['parm_kiss_smack']['choices']),
                         SMACK_MODES)

    def test_defaults_fit_the_schema(self):
        defaults = getNew_port_cfg()
        low, high = PORT_LIMITS['parm_dev_backoff_max']
        self.assertTrue(low <= defaults['parm_dev_backoff_max'] <= high)
        self.assertIn(defaults['parm_kiss_smack'], SMACK_MODES)
        self.assertEqual([defaults[k] for k in KEYS], [False, True, 30])

    def test_driver_limits_match(self):
        from ax25.ax25_ports.ax25Port import AX25Port
        port = object.__new__(AX25Port)
        low, high = PORT_LIMITS['parm_dev_backoff_max']
        for value, expected in ((low - 1, low), (high + 1, high), (low, low), (high, high)):
            port._port_cfg = {'parm_dev_backoff_max': value}
            self.assertEqual(port._backoff_max(), expected)


class TestModel(unittest.TestCase):
    def test_groups_per_type(self):
        lines, dev = device_model.GROUP_LINES, device_model.GROUP_DEVICE
        for choice, expected in (('KISSSER', {lines, dev}), ('KISSTCP', {dev}), ('AGWPE-TCP', {dev}),
                                 ('AX25KERNEL', {dev}), ('DIREWOLF', {dev}), ('AXIP', set()),
                                 ('TNC-EMU-TCP-CL', set()), (model.slave_choice(0), set()),
                                 (model.master_choice(0), set())):
            with self.subTest(choice=choice):
                self.assertEqual(model.groups_of(choice) & {lines, dev}, expected)

    def test_direwolf_choice_is_known(self):
        from gui.settings.port_settings import direwolf_model
        self.assertIn(direwolf_model.TYPE_CHOICE, device_model.RECONNECT_TYPES)

    def test_unchanged_port_byte_identical(self):
        for typ in ('KISSSER', 'KISSTCP', 'AGWPE-TCP', 'AX25KERNEL', 'AXIP'):
            with self.subTest(typ=typ):
                cfg = port_cfg(typ)
                cfg.update(model.collect(cfg, model.form_from_cfg(cfg))[0])     # saved once by the window
                new, errors = save_unchanged(cfg)
                self.assertEqual(errors, [])
                self.assertEqual(pickle.dumps(new, 2), pickle.dumps(cfg, 2))

    def test_odd_stored_values_stay(self):
        """ hand-edited values the user did not touch are not rewritten (type, out of range) """
        cfg = port_cfg(parm_serial_apply_lines=0, parm_dev_reconnect=1, parm_dev_backoff_max=9999)
        new, errors = save_unchanged(cfg)
        self.assertEqual(errors, [])
        for key in KEYS:
            self.assertIs(new[key], cfg[key], key)

    def test_old_config_without_keys(self):
        cfg = port_cfg()
        for key in KEYS:
            del cfg[key]
        new, errors = save_unchanged(cfg)
        self.assertEqual(errors, [])
        for key in KEYS:
            self.assertNotIn(key, new)

    def test_values_saved(self):
        cfg = port_cfg()
        form = model.form_from_cfg(cfg)
        self.assertEqual(form['device'], dict(serial_apply_lines=False, dev_reconnect=True, dev_backoff='30',
                                              tnc_probe=False, tnc_probe_kiss_exit=False,       # 45a fields
                                              tnc_auto_kiss=False, tnc_store_ok=False,          # 45b fields
                                              tcp_connect='3',                                  # TNC S2, R78
                                              serial_bytesize='8', serial_parity='N', serial_stopbits='1',   # B25
                                              serial_rtscts=False, serial_write_timeout='0',
                                              kiss_banner_wait='1000', kiss_close_wait='2000', tcp_send='200'))
        form['device'].update(serial_apply_lines=True, dev_reconnect=False, dev_backoff=' 5 ')
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual([new[k] for k in KEYS], [True, False, 5])

    def test_errors(self):
        cfg = port_cfg()
        low, high = PORT_LIMITS['parm_dev_backoff_max']
        for value, error in (('x', 'tn_err_number'), ('', 'tn_err_number'), (str(low - 1), 'tn_err_range'),
                             (str(high + 1), 'tn_err_range')):
            with self.subTest(value=value):
                form = model.form_from_cfg(cfg)
                form['device']['dev_backoff'] = value
                new, errors = model.collect(cfg, form)
                self.assertEqual([(f, e) for f, e, _a in errors], [('dev_backoff', error)])
                self.assertEqual(new['parm_dev_backoff_max'], 30)

    def test_hidden_fields_are_not_checked_or_saved(self):
        cfg = port_cfg('AXIP', parm_PortParm=('192.0.2.1', 10093))
        form = model.form_from_cfg(cfg)
        form['device'].update(serial_apply_lines=True, dev_reconnect=False, dev_backoff='x')
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual([new[k] for k in KEYS], [False, True, 30])

    def test_lines_only_for_serial(self):
        cfg = port_cfg('KISSTCP', parm_PortParm=('192.0.2.1', 10094))
        form = model.form_from_cfg(cfg)
        form['device']['serial_apply_lines'] = True
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertIs(new['parm_serial_apply_lines'], False)

    def test_texts(self):
        for key in ('t2e_serial_apply_lines', 't2e_serial_apply_lines_tip', 't2e_dev_reconnect',
                    't2e_dev_reconnect_tip', 't2e_dev_backoff', 't2e_dev_backoff_tip', 't2e_kiss_smack_tip'):
            for lang in (0, 1, 2, 10):
                self.assertTrue(get_strTab(key, lang), (key, lang))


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

    def in_scroll_area(self, tab, widget):
        inner = str(tab._host)            # user 22.12.: no scroll frame any more, the body host of the tab
        return str(widget).startswith(inner + '.')

    def test_serial_fields_in_scroll_area_and_save_unchanged(self):
        tab = self.make_tab(port_cfg())
        for name in ('serial_apply_lines', 'dev_reconnect', 'dev_backoff'):
            self.assertIn(name, tab._vars)
        self.assertTrue(self.in_scroll_area(tab, tab._dev_backoff))
        self.assertEqual(str(tab._dev_backoff.cget('state')), 'normal')
        before = pickle.dumps(dict(self.setting), 2)
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertEqual(pickle.dumps(dict(self.setting), 2), before)
        self.assertFalse(tab.need_reinit())

    def test_values_saved(self):
        tab = self.make_tab(port_cfg())
        tab._vars['serial_apply_lines'].set(True)
        tab._vars['dev_backoff'].set('5')
        tab._vars['dev_reconnect'].set(False)
        tab._on_dev_reconnect()
        self.assertEqual(str(tab._dev_backoff.cget('state')), 'disabled')
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertEqual([self.setting[k] for k in KEYS], [True, False, 5])
        self.assertTrue(tab.need_reinit())

    def test_bad_value_names_the_field(self):
        tab = self.make_tab(port_cfg())
        before = dict(self.setting)
        tab._vars['dev_backoff'].set('0')
        self.assertFalse(tab.set_vars_to_cfg())
        self.assertEqual(self.setting, before)
        labels = tuple(get_strTab('t2e_dev_backoff', lang).rstrip(':') for lang in (0, 1))
        self.assertTrue(any(line.startswith(labels) for line in tab.error_lines()), tab.error_lines())

    def test_agwpe_has_restart_but_no_lines(self):
        tab = self.make_tab(port_cfg('AGWPE-TCP', parm_PortParm=('127.0.0.1', 10095), parm_kiss_is_on=False))
        self.assertIn('dev_reconnect', tab._vars)
        self.assertNotIn('serial_apply_lines', tab._vars)
        tab._type_var.set('AXIP')
        tab._on_type_change()
        self.assertNotIn('dev_reconnect', tab._vars)


if __name__ == '__main__':
    unittest.main()
