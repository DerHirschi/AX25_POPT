import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" R40: 'Print' in the QSO export dialog (core.printer of DEV-TNC, replaced here by a fake module). """
import threading
import time
import tkinter as tk
import types
import unittest
from unittest import mock

from cfg.string_tab import STR_TABLE
from gui.guiMain import guiMain_QsoExportWin as qw
from test_gui_qso_export_win import _Root


def fake_printer(configured=True, result=(True, ''), gate=None):
    mod = types.ModuleType('core.printer')
    mod.jobs = []
    mod.printer_configured = lambda cfg=None: configured

    def print_job(data, cfg=None):
        mod.jobs.append((data, threading.current_thread().name))
        if gate is not None:
            gate.wait(5)
        if isinstance(result, Exception):
            raise result
        return result
    mod.print_job = print_job
    return mod


class TestPrint(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()
        self.root = _Root(self.tk, 'Hello\nend\n', {1: {'my_call': 'MD1XYZ', 'to_call': 'MD2ABC'}})

    def tearDown(self):
        self.tk.destroy()

    def make(self, mod):
        with mock.patch.object(qw, 'printer_module', lambda: mod):
            return qw.QsoExportWin(self.root)

    def wait(self, win, until):
        end = time.time() + 5
        while time.time() < end and not until():
            self.tk.update()
            time.sleep(0.02)

    def test_no_module_no_button(self):
        win = self.make(None)
        self.assertIsNone(win._print_btn)

    def test_real_lookup_without_module(self):
        with mock.patch.object(qw.importlib.util, 'find_spec', return_value=None):
            self.assertIsNone(qw.printer_module())
        with mock.patch.object(qw.importlib.util, 'find_spec', side_effect=ImportError):
            self.assertIsNone(qw.printer_module())

    def test_grey_without_printer(self):
        win = self.make(fake_printer(configured=False))
        self.assertIn('disabled', win._print_btn.state())
        self.assertEqual(win._print_tip(), win._getTabStr('qexp_print_off'))
        win._print()
        self.assertEqual(win._printer.jobs, [])

    def test_prints_export_bytes_in_thread(self):
        gate = threading.Event()
        mod = fake_printer(gate=gate)
        # the export head carries the time (HH:MM): fixed, a minute change between print and check is no failure
        strftime, epoch = time.strftime, time.gmtime(0)
        fixed = mock.patch.object(qw.time, 'strftime', lambda fmt, *a: strftime(fmt, epoch))
        fixed.start()
        self.addCleanup(fixed.stop)
        win = self.make(mod)
        win._print()
        self.assertIn('disabled', win._print_btn.state())          # one job at a time
        self.assertEqual(win._print_state.cget('text'), win._getTabStr('qexp_printing'))
        win._print()                                               # second click while running: nothing
        gate.set()
        self.wait(win, lambda: win._print_state.cget('text') == win._getTabStr('qexp_printed'))
        self.assertEqual(len(mod.jobs), 1)
        data, thread_name = mod.jobs[0]
        self.assertEqual(data, win.build_bytes())
        self.assertEqual(thread_name, 'qso-export-print')
        self.assertNotIn('disabled', win._print_btn.state())
        self.assertTrue(win.winfo_exists())                         # stays open (save closes, print does not)

    def test_error_key_shown(self):
        extra = {} if 'prn_err_paper' in STR_TABLE else {'prn_err_paper': ('Papier',) + ('Paper out',) * 10}
        with mock.patch.dict(STR_TABLE, extra):
            win = self.make(fake_printer(result=(False, 'prn_err_paper')))
            win._print()
            want = win._getTabStr('qexp_print_failed').format(win._getTabStr('prn_err_paper'))
            self.wait(win, lambda: win._print_state.cget('text') == want)
            self.assertEqual(win._print_state.cget('text'), want)

    def test_exception_in_job(self):
        win = self.make(fake_printer(result=OSError('device gone')))
        win._print()
        self.wait(win, lambda: 'device gone' in win._print_state.cget('text'))
        self.assertIn('device gone', win._print_state.cget('text'))

    def test_texts(self):
        for key in ('qexp_print', 'qexp_print_tip', 'qexp_print_off', 'qexp_printing', 'qexp_printed',
                    'qexp_print_failed'):
            self.assertEqual(len(STR_TABLE[key]), 11, key)
        for lang in STR_TABLE['qexp_print_failed']:
            self.assertEqual(lang.count('{}'), 1)


if __name__ == '__main__':
    unittest.main()
