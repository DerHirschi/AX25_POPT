"""
Fehlerjagd r42 (CLEANUP>APRS-3, SOLL): errors in the APRS settings and the WX export are shown, not dropped.

    - IGate / Digi tab: a typo in a number field -> warning; as before nothing of the tab is saved
    - APRS-IS tab: latitude/longitude with a comma or a port typo -> warning; the saved values are the same as
      before (the position goes into beacons and the tracer: no change of what is sent)
    - WX window: a failed CSV export -> error box
"""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock


class _TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.root_win = SimpleNamespace(style=None, style_name='default', cfg={'ais_host': ('192.0.2.1', 10093)})
        self.root_win.get_aprs_cfg = lambda: self.root_win.cfg

    def patch(self, target, **kw):
        p = mock.patch(target, **kw)
        started = p.start()
        self.addCleanup(p.stop)
        return started


class TestIGateDigi(_TkCase):
    def _check(self, module, cls, var_name, setter):
        warn = self.patch(f'gui.aprs.guiAPRS_Settings.{module}.messagebox.showwarning')
        # Fern-GUI S2 order 5: the tab hands its area to the main window (aprs.settings_save writes it)
        saved = self.root_win.set_area_cfg = mock.Mock()
        mod = __import__(f'gui.aprs.guiAPRS_Settings.{module}', fromlist=[cls])
        tab = getattr(mod, cls)(self.root, self.root_win)
        self.assertFalse(tab.save_config())                 # GCV-8: unchanged - nothing handed over
        self.assertEqual(saved.call_count, 0)
        getattr(tab, var_name).set(77)
        self.assertTrue(tab.save_config())
        self.assertEqual(saved.call_count, 1)
        getattr(tab, var_name).set('3x')                    # typo in a number field
        self.assertFalse(tab.save_config())
        self.assertEqual(saved.call_count, 1)               # as before: the tab is not saved
        self.assertEqual(warn.call_count, 1)                # new: the user is told

    def test_igate(self):
        self._check('guiAPRS_Settings_IGate', 'APRSigateSettings', '_igate_dup_time_var', 'set_CFG_aprs_igate')

    def test_digi(self):
        self._check('guiAPRS_Settings_Digi', 'APRSdigiSettings', '_digi_dup_time_var', 'set_CFG_aprs_digi')


class TestAIS(_TkCase):
    def setUp(self):
        super().setUp()
        self.warn = self.patch('gui.aprs.guiAPRS_Settings.guiAPRS_Settings_AIS.messagebox.showwarning')
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_AIS import APRSaisSettings
        self.tab = APRSaisSettings(self.root, self.root_win)

    def test_valid_entries_no_warning(self):
        self.tab._ais_lat_var.set('50.5')
        self.tab._ais_lon_var.set('8.25')
        self.tab.save_config()
        self.assertEqual(self.warn.call_count, 0)
        self.assertEqual((self.root_win.cfg['ais_lat'], self.root_win.cfg['ais_lon']), (50.5, 8.25))

    def test_comma_warns_values_as_before(self):
        self.tab._ais_loc_var.set('')
        self.tab._ais_lat_var.set('50,5')
        self.tab._ais_lon_var.set('8.25')
        self.tab.save_config()
        self.assertEqual(self.warn.call_count, 1)
        self.assertIn('50,5', self.warn.call_args.args[1])
        self.assertEqual(self.root_win.cfg['ais_lat'], 0.0)         # unchanged behaviour: invalid -> 0

    def test_port_typo_warns_host_kept(self):
        self.tab._ais_host_var.set('198.51.100.7')
        self.tab._ais_port_var.set('1oo93')
        self.tab.save_config()
        self.assertEqual(self.warn.call_count, 1)
        self.assertEqual(self.root_win.cfg['ais_host'], ('192.0.2.1', 10093))     # as before: kept


class TestWXExport(unittest.TestCase):
    def setUp(self):
        import test_aprs_wx_window as wxt
        self._wxt = wxt.TestWXWindow
        self._wxt.setUp(self)

    def tearDown(self):
        self._wxt.tearDown(self)

    @staticmethod
    def core_answers(ok, error, result):
        """ aprs.wx_export over DEV-GUI's core_query_then: done(ok, error, result) with this answer """
        from gui.guiMain import ui_access

        def query_then(owner, name, done, **args):
            done(ok, error, result)
            return 1
        return mock.patch.object(ui_access, 'core_query_then', query_then, create=True)

    def test_failed_export_is_shown(self):
        win = self.win
        with mock.patch('gui.aprs.guiAPRS_wx_win.filedialog.asksaveasfilename',
                        return_value='/nonexistent-dir-popt/x.csv'), \
                mock.patch.object(win.model, 'series_query', return_value=self.query()), \
                self.core_answers(False, 'no WX data', None), \
                mock.patch('gui.aprs.guiAPRS_wx_win.messagebox.showerror') as err:
            win._export_csv('MD5WX')
            end = time.monotonic() + 8
            while not err.called and time.monotonic() < end:
                self.root.update()
                time.sleep(0.02)
        self.assertTrue(err.called)

    def test_good_export_no_box(self):
        import os
        import tempfile
        win = self.win
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'x.csv')
            with mock.patch('gui.aprs.guiAPRS_wx_win.filedialog.asksaveasfilename', return_value=path), \
                    mock.patch.object(win.model, 'series_query', return_value=self.query()), \
                    self.core_answers(True, '', {'csv': 'a;b\r\n', 'rows': 1, 'total': 1}), \
                    mock.patch('gui.aprs.guiAPRS_wx_win.messagebox.showerror') as err:
                win._export_csv('MD5WX')
                end = time.monotonic() + 8
                while not os.path.exists(path) and time.monotonic() < end:
                    self.root.update()
                    time.sleep(0.02)
                for _ in range(20):
                    self.root.update()
                    time.sleep(0.02)
                with open(path, encoding='utf-8', newline='') as f:
                    self.assertEqual(f.read(), 'a;b\r\n')
            self.assertFalse(err.called)

    @staticmethod
    def query():
        from core.statistics.types import Query
        return Query(['wx_temp'], 1.0, 2.0, 'minute', ['MD5WX'])


if __name__ == '__main__':
    unittest.main()
