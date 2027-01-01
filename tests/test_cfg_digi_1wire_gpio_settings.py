import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config K7 round 3: settings tabs "Digipeater", "1-Wire" and "GPIO" (Tk-free models + tabs).

Tab tests need a display: run headless with xvfb-run -a (skipped without DISPLAY).
Callsigns and sensor ids are made up (MD<n>xxx).
"""
import ast
import os
import unittest
from unittest.mock import patch

from cfg.default_config import getNew_digi_cfg, getNew_1wire_device_cfg, getNew_gpio_pin_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from log_assert import assert_no_logs
import tk_main_thread_gc  # noqa: F401  (Tk freed in the main thread also when run alone or by pattern, r42 *digi*)
from gui.settings import digi_model as digi
from gui.settings import gpio_model as gpio
from gui.settings import onewire_model as ow
from tests.display_ok import display_ok

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SENS_A, SENS_B, SENS_C = '28-0000000000a1', '28-0000000000b2', '28-0000000000c3'


def sensor_cfg(**mapping):
    out = {}
    for var, path in mapping.items():
        cfg = getNew_1wire_device_cfg(path)
        cfg['StringVar'] = var
        out[var] = cfg
    return out


class DigiModelTest(unittest.TestCase):
    def test_round_trip_keeps_config(self):
        cfg = getNew_digi_cfg()
        cfg.update(digi_enabled=True, digi_ssid_port=False, digi_auto_port=True, extra='keep')
        form = digi.form_from_cfg(cfg)
        self.assertEqual(form['tx_port'], 'mh')
        new, errors = digi.collect(form, cfg)
        self.assertEqual(errors, [])
        self.assertEqual(new, cfg)
        self.assertFalse(digi.is_changed(new, cfg))

    def test_tx_port_modes(self):
        # old configs hold both flags True; at runtime the SSID wins (ax25Digi)
        self.assertEqual(digi.tx_port_mode(getNew_digi_cfg()), 'ssid')
        self.assertEqual(digi.tx_port_mode(dict(digi_ssid_port=False, digi_auto_port=False)), 'rx')
        form = digi.form_from_cfg(getNew_digi_cfg())
        for mode, flags in (('ssid', (True, False)), ('mh', (False, True)), ('rx', (False, False))):
            form['tx_port'] = mode
            new, _ = digi.collect(form, getNew_digi_cfg())
            self.assertEqual((new['digi_ssid_port'], new['digi_auto_port']), flags)
        # the old double flag is the same choice as 'ssid': no false change
        form['tx_port'] = 'ssid'
        new, _ = digi.collect(form, getNew_digi_cfg())
        self.assertFalse(digi.is_changed(new, getNew_digi_cfg()))

    def test_number_errors(self):
        form = digi.form_from_cfg(getNew_digi_cfg())
        form.update(max_buff='x', max_n2='16', last_rx_fail_sec='5')
        new, errors = digi.collect(form, getNew_digi_cfg())
        self.assertEqual([e[0] for e in errors], ['max_buff', 'max_n2', 'last_rx_fail_sec'])
        self.assertEqual(errors[1], ('max_n2', 'cfg_err_number', ('cfg_digi_max_n2', 0, 15)))
        self.assertEqual(new['max_n2'], getNew_digi_cfg()['max_n2'])
        form.update(max_buff='0', max_n2=' 0 ', last_rx_fail_sec='3600')
        new, errors = digi.collect(form, getNew_digi_cfg())
        self.assertEqual(errors, [])
        self.assertEqual((new['max_buff'], new['max_n2'], new['last_rx_fail_sec']), (0, 0, 3600))


class OneWireModelTest(unittest.TestCase):
    def test_merge_keeps_missing_and_adds_new(self):
        sensors = sensor_cfg(**{'$1wire-1': SENS_A, '$1wire-3': SENS_B})
        merged = ow.merge_sensors(sensors, {SENS_A: '21.5', SENS_C: '19.0'})
        self.assertEqual(ow.mapping(merged), {'$1wire-1': SENS_A, '$1wire-2': SENS_C, '$1wire-3': SENS_B})
        self.assertIsNone(merged['$1wire-1']['device_value'])      # readings are not stored (W1)
        self.assertEqual(merged['$1wire-2']['StringVar'], '$1wire-2')
        self.assertIsNone(sensors['$1wire-1']['device_value'])     # input not changed
        self.assertEqual(ow.rows(merged, {SENS_A: '21.5', SENS_C: '19.0'})[2], ('$1wire-3', SENS_B, None, False))
        self.assertEqual(ow.mapping(ow.remove_missing(merged, {SENS_A: '21.5', SENS_C: None})),
                         {'$1wire-1': SENS_A, '$1wire-2': SENS_C})

    def test_max_sensors_and_order(self):
        merged = ow.merge_sensors({}, {SENS_A: None, SENS_B: None, SENS_C: None}, max_sensors=2)
        self.assertEqual(list(merged), ['$1wire-1', '$1wire-2'])
        sensors = sensor_cfg(**{'$1wire-10': SENS_A, '$1wire-2': SENS_B})
        self.assertEqual(list(ow.merge_sensors(sensors, {})), ['$1wire-2', '$1wire-10'])

    def test_timer(self):
        self.assertEqual(ow.check_timer(' 90 '), (90, []))
        self.assertEqual(ow.check_timer('10')[1][0][0], 'loop_timer')
        self.assertIsNone(ow.check_timer('abc')[0])


class GpioModelTest(unittest.TestCase):
    def test_rows(self):
        cfg = dict([getNew_gpio_pin_cfg(17), getNew_gpio_pin_cfg(4)])
        cfg['pin_4'].update(pin_dir_in=True, polarity_high=0, value=None, task_name='dx_alarm')

        def read(pin):
            if pin == 17:
                raise OSError('no sysfs')
            return 1
        rows = gpio.rows(cfg, read)
        self.assertEqual(rows[0], (4, 'in', 'low', '', '1', 1, 0, 'dx_alarm'))
        self.assertEqual(rows[1][:5], (17, 'out', 'high', '0', ''))
        self.assertEqual(gpio.rows({}), [])


class ModelsAreTkFreeTest(unittest.TestCase):
    def test_no_tkinter(self):
        for name in ('digi_model', 'onewire_model', 'gpio_model'):
            with open(os.path.join(ROOT, 'gui', 'settings', name + '.py'), encoding='utf-8') as f:
                tree = ast.parse(f.read())
            mods = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
            mods |= {node.module or '' for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
            self.assertFalse([m for m in mods if 'tkinter' in m or m.startswith('gui')], name)


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TabsTest(TmpDataDirMixin, unittest.TestCase):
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
            'gui.settings.guiDigiSettings', 'gui.settings.gui1WireSettings', 'gui.settings.guiGPIO_Settings',
            'gui.settings.settings_base')]
        for p in self._patches:
            p.start()
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.root.destroy()
        super().tearDown()

    def _add(self, tab):
        self.notebook.add(tab, text='x')
        self.root.update()
        return tab

    def test_digi(self):
        from gui.settings.guiDigiSettings import DIGI_SettingsWin
        cfg = getNew_digi_cfg()
        cfg['digi_enabled'] = True
        self.cfg.set_digi_CFG({'MD1ABC': cfg, 'MD2ABC': getNew_digi_cfg()})
        tab = self._add(DIGI_SettingsWin(self.notebook, None))
        self.assertEqual(sorted(tab._tab_list), ['MD1ABC', 'MD2ABC'])
        self.assertFalse(tab.has_changes())
        self.assertFalse(tab.save_config())
        one = tab._tab_list['MD2ABC']
        one._vars['max_n2'].set('99')
        self.assertTrue(tab.has_changes())
        self.assertFalse(tab.save_config())
        self.assertEqual(tab.errors[0][0], 'max_n2')
        self.assertIn('15', tab.error_lines()[0])
        one._vars['max_n2'].set('6')
        one._vars['tx_port'].set('rx')
        self.assertTrue(tab.save_config())
        saved = self.cfg.get_digi_CFG()
        self.assertEqual(saved['MD2ABC']['max_n2'], 6)
        self.assertEqual((saved['MD2ABC']['digi_ssid_port'], saved['MD2ABC']['digi_auto_port']), (False, False))
        self.assertEqual(saved['MD1ABC'], cfg)
        self.assertFalse(tab.has_changes())

    def test_digi_empty(self):
        from gui.settings.guiDigiSettings import DIGI_SettingsWin
        tab = self._add(DIGI_SettingsWin(self.notebook, None))
        self.assertFalse(tab.has_changes())
        self.assertFalse(tab.save_config())

    def _onewire(self, readings, max_sensors=10, read=None, owner=None, ok=True, error=''):
        """ R58: the page asks the core (onewire.sensors); the core's bus read is replaced """
        from core import onewire_ui_port as owp
        from gui.settings.gui1WireSettings import OneWireSettings
        from settings_fake import answer_jobs, settings_owner
        read = read or (lambda: (dict(readings), max_sensors))
        self.owner = settings_owner() if owner is None else owner
        from cfg.log_helpers import Throttle
        with patch.object(owp, 'read_bus', read), patch.dict(owp._last, clear=True), \
                patch('cfg.log_helpers._THROTTLE', Throttle()):
            tab = self._add(OneWireSettings(self.notebook, self.owner))
            if owner is None:
                answer_jobs(self.owner, ok, error)
        self.root.update()
        return tab

    def test_onewire(self):
        self.cfg.set_1wire_sensor_cfg(sensor_cfg(**{'$1wire-1': SENS_A}))
        tab = self._onewire({SENS_B: '20.5'})
        rows = [tab._tree.item(i)['values'] for i in tab._tree.get_children()]
        self.assertEqual([r[0] for r in rows], ['$1wire-1', '$1wire-2'])
        self.assertTrue(tab.has_changes())              # a new sensor got a variable
        self.assertTrue(tab.save_config())
        self.assertEqual(ow.mapping(self.cfg.get_1wire_sensor_cfg()), {'$1wire-1': SENS_A, '$1wire-2': SENS_B})
        tab.remove_missing()
        tab._timer_var.set('20')
        self.assertFalse(tab.save_config())
        self.assertEqual(tab.errors[0][0], 'loop_timer')
        tab._timer_var.set('120')
        self.assertTrue(tab.save_config())
        self.assertEqual(ow.mapping(self.cfg.get_1wire_sensor_cfg()), {'$1wire-2': SENS_B})
        self.assertEqual(self.cfg.get_1wire_loop_timer(), 120)
        self.assertFalse(tab.has_changes())

    def test_onewire_read_error_shows_the_reason(self):
        """AP-10 B9: no rights on the bus is an error with its reason, not "no sensor found"."""
        from core import onewire_ui_port as owp

        def denied():
            raise PermissionError('/sys/bus/w1 denied')
        with self.assertLogs(owp.logger, level='WARNING') as logs:
            tab = self._onewire({}, read=denied)
        self.assertIn('PermissionError: /sys/bus/w1 denied', logs.output[0])
        text = tab._state.cget('text')
        self.assertIn('PermissionError', text)
        self.assertNotIn(tab._get('cfg_ow_no_sensor'), text)
        self.assertFalse(tab.has_changes())              # nothing read: the assignment stays
        self.assertEqual(owp.read_result(lambda: ({'x': '1'}, 3)), {'readings': {'x': '1'}, 'max': 3, 'error': '', 'notes': {}})

    def test_onewire_asks_the_core_not_this_computer(self):
        """ R58: the readings are the core's (onewire.sensors); counter-check: without a core nothing is read
        and the tab says why, a failed job too - the assignment stays """
        from types import SimpleNamespace
        self.cfg.set_1wire_sensor_cfg(sensor_cfg(**{'$1wire-1': SENS_A}))
        tab = self._onewire({SENS_A: '21.0'})
        self.assertIn(('onewire.sensors', {}), self.owner.ui_client.queries)
        self.assertEqual(tab._readings, {SENS_A: '21.0'})
        self.assertIn(tab._get('cfg_ow_found').format(1, '10'), tab._state.cget('text'))
        no_core = SimpleNamespace(ui_client=None, ui_collector=None)
        with assert_no_logs(self, 'gui.settings', level='ERROR'):
            tab = self._onewire({SENS_B: '1.0'}, owner=no_core)
        self.assertEqual(tab._readings, {})
        self.assertIn(tab._get('cfg_ow_read_error').format('no connection to the core'), tab._state.cget('text'))
        self.assertFalse(tab.has_changes())
        tab = self._onewire({SENS_B: '1.0'}, ok=False, error='refused: role')
        self.assertEqual(tab._readings, {})
        self.assertIn('refused: role', tab._state.cget('text'))
        self.assertFalse(tab.has_changes())

    def test_onewire_without_bus_changes_nothing(self):
        self.cfg.set_1wire_sensor_cfg(sensor_cfg(**{'$1wire-1': SENS_A}))
        tab = self._onewire({}, 0)
        self.assertFalse(tab.has_changes())
        self.assertFalse(tab.save_config())
        self.assertEqual(ow.mapping(self.cfg.get_1wire_sensor_cfg()), {'$1wire-1': SENS_A})

    def test_gpio_reinit_only_after_pin_change(self):
        from gui.settings.guiGPIO_Settings import GPIOSettings
        self.cfg.set_gpio_cfg(dict([getNew_gpio_pin_cfg(17)]))

        from settings_fake import gpio_settings_win

        class Gpio:
            reinit = 0

            def reinit_gpio(self):
                Gpio.reinit += 1
        # R56: the core's gpio.reinit on the fake GPIO part (settings_fake: a stub core)
        with patch.object(GPIOSettings, 'read_pin', staticmethod(lambda pin: 0)):
            tab = self._add(GPIOSettings(self.notebook, gpio_settings_win(Gpio(), cfg=self.cfg)))
            self.assertEqual(len(tab._tree.get_children()), 1)
            self.assertFalse(tab.has_changes())
            self.assertFalse(tab.save_config())
            self.assertEqual(Gpio.reinit, 0)
            tab.update_gpio_tree()                       # what the pin setup window calls after saving
            self.assertTrue(tab.save_config())
            self.assertEqual(Gpio.reinit, 1)
            self.assertFalse(tab.save_config())
        with self.assertRaises(AttributeError):
            GPIOSettings(self.notebook, None)


if __name__ == '__main__':
    unittest.main()
