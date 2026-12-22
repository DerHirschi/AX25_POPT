import cli  # noqa: F401  (import order: avoids circular imports)
"""
L11 (gap audit R42 part 2): a GPIO alarm pin whose read/write failed stops until the next setup. The user
sees it: one system message per pin and error, and an error column in the GPIO settings table. Fakes only.
"""
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from automation.gpio_actions import GpioFollow, GpioFollowExecutor
from automation.manager import AutomationManager
from automation.sensors import SensorStore
from cfg.string_tab import STR_TABLE
from gui.settings import gpio_model


class FakeGpio:
    def __init__(self, ok=True):
        self.ok = ok
        self.level = {}
        self.cfg_generation = 1
        self.conf = {'pin_17': {'pin': 17, 'pin_dir_in': False, 'task_name': 'sysop_alarm', 'value': False}}

    def get_gpio_conf(self):
        return self.conf

    def get_pin_val(self, pin):
        return self.level.get(pin, False)

    def set_pin_val(self, pin, value):
        if not self.ok:
            return False
        self.level[pin] = bool(value)
        return True


class FollowTest(unittest.TestCase):
    def test_write_error_once(self):
        seen = []
        with self.assertLogs(level='ERROR'):
            st = GpioFollow({'pin': 5}, lambda p: False, lambda p, v: False, on_error=lambda *a: seen.append(a))
            st._write(True)                         # a second error: no second message
        self.assertEqual((st.error, st.error_kind, seen), (True, 'write', [(5, 'write')]))

    def test_read_error(self):
        def broken(pin):
            raise IOError('gone')
        seen = []
        st = GpioFollow({'pin': 6}, broken, lambda p, v: True, on_error=lambda *a: seen.append(a))
        st.active = True
        with self.assertLogs(level='ERROR'):
            st.tick()
        self.assertEqual(seen, [(6, 'read')])

    def test_broken_listener_does_not_stop_the_tick(self):
        def boom(*a):
            raise RuntimeError('gui gone')
        with self.assertLogs(level='ERROR') as logs:
            st = GpioFollow({'pin': 5}, lambda p: False, lambda p, v: False, on_error=boom)
        self.assertTrue(st.error)
        self.assertIn('error message failed', '\n'.join(logs.output))

    def test_no_error_no_message(self):
        seen = []
        ex = GpioFollowExecutor(lambda p: False, lambda p, v: True)
        ex.on_error = lambda *a: seen.append(a)
        ex.prepare([{'id': 'r', 'actions': [{'type': 'gpio_follow', 'pin': 4}]}])
        self.assertEqual((ex.errors(), seen), ({}, []))


class ManagerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix='auto_l11_')
        self.addCleanup(shutil.rmtree, tmp, True)
        self.msgs = []
        self.ph = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=self.msgs.append))
        self.tmp = tmp

    def manager(self, gpio):
        return AutomationManager(get_gpio=lambda: gpio, get_port_handler=lambda: self.ph, cfg={},
                                 store=SensorStore(), data_dir=self.tmp)

    def test_error_seen_once_and_in_table(self):
        gpio = FakeGpio(ok=False)
        man = self.manager(gpio)
        with self.assertLogs(level='ERROR'):
            for _ in range(3):
                man.tick()
        self.assertEqual(man.gpio_errors(), {17: 'write'})
        self.assertEqual(len(self.msgs), 1)
        self.assertIn('GPIO 17', self.msgs[0])
        self.assertEqual(gpio_model.pin_errors(lambda: man), {17: 'write'})

    def test_setup_again_clears_the_error(self):
        gpio = FakeGpio(ok=False)
        man = self.manager(gpio)
        with self.assertLogs(level='ERROR'):
            man.tick()
        gpio.ok, gpio.cfg_generation = True, 2        # pins set up again (reinit_gpio)
        man.tick()
        self.assertEqual(man.gpio_errors(), {})
        self.assertEqual(len(self.msgs), 1)

    def test_counter_check_working_pin(self):
        man = self.manager(FakeGpio(ok=True))
        man.tick()
        man.tick()
        self.assertEqual((man.gpio_errors(), self.msgs), ({}, []))


class ModelTest(unittest.TestCase):
    def test_pin_errors_without_core(self):
        self.assertEqual(gpio_model.pin_errors(None), {})
        self.assertEqual(gpio_model.pin_errors(lambda: None), {})
        self.assertEqual(gpio_model.pin_errors(lambda: SimpleNamespace()), {})

        def broken():
            raise RuntimeError('core gone')
        self.assertEqual(gpio_model.pin_errors(broken), {})

    def test_texts_in_all_languages(self):
        for key in ('gpio_col_err', 'gpio_err_read', 'gpio_err_write', 'gpio_err_msg'):
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(str(t).strip() for t in texts), key)
        for text in STR_TABLE['gpio_err_msg']:
            self.assertEqual(text.format(pin=17, err='x').count('17'), 1)


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TableTest(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from tkinter import ttk
        from cfg.default_config import getNew_gpio_pin_cfg
        from cfg.popt_config import Main_CFG
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.cfg = Main_CFG()
        self.cfg.set_gpio_cfg(dict([getNew_gpio_pin_cfg(17), getNew_gpio_pin_cfg(27)]))
        for name in ('gui.settings.guiGPIO_Settings', 'gui.settings.settings_base'):
            p = patch(name + '.POPT_CFG', self.cfg)
            p.start()
            self.addCleanup(p.stop)
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack()

    def tab(self, errors):
        from gui.settings.guiGPIO_Settings import GPIOSettings
        man = SimpleNamespace(gpio_errors=lambda: errors)
        win = SimpleNamespace(get_GPIOfmPH=lambda: SimpleNamespace(get_pin_level=lambda pin: 0),
                              get_PH=lambda: SimpleNamespace(get_automation=lambda: man))
        tab = GPIOSettings(self.notebook, win)
        self.notebook.add(tab, text='x')
        self.root.update()
        return tab

    def cells(self, tab):
        return {tab._tree.set(k, 'pin'): tab._tree.set(k, 'err') for k in tab._tree.get_children()}

    def test_error_column(self):
        tab = self.tab({17: 'write'})
        self.assertEqual(self.cells(tab), {'17': tab._get('gpio_err_write'), '27': ''})

    def test_counter_check_no_error(self):
        self.assertEqual(self.cells(self.tab({})), {'17': '', '27': ''})


if __name__ == '__main__':
    unittest.main()
