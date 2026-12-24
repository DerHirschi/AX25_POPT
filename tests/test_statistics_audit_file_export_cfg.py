"""B9 (Lücken-Audit R42): the running audit export into a file ('stat_audit_export.enabled') can be switched on
in the statistics window (audit area, button 'File export …'). Settings are clamped, old configs load, saving
restarts the export through the hub. Invented values only; the export itself is patched (no file written)."""
import os
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.stat_audit_export_cfg import getNew_stat_audit_export_cfg
from core.statistics import audit_export
from core.statistics.hub import StatisticsHub
from gui.plots.statistic.audit_export_dlg import clean_cfg, load_cfg
from stats_facade_fake import stats_facade


class FakeCfg:
    def __init__(self, stored=None):
        self.stored = stored
        self.written = []

    def get_CFG_by_key(self, key):
        assert key == 'stat_audit_export'
        return self.stored

    def set_CFG_by_key(self, key, data):
        self.written.append((key, dict(data)))
        self.stored = data


class TestCfgValues(unittest.TestCase):

    def test_factory_values_stay_off(self):
        self.assertFalse(getNew_stat_audit_export_cfg()['enabled'])
        self.assertEqual(load_cfg(FakeCfg(None)), getNew_stat_audit_export_cfg())

    def test_old_config_with_some_keys(self):
        cfg = load_cfg(FakeCfg({'enabled': True, 'period_s': 120, 'unknown': 1}))
        self.assertEqual((cfg['enabled'], cfg['period_s'], cfg['max_kb']), (True, 120, 1024))
        self.assertNotIn('unknown', cfg)

    def test_clean_clamps_and_keeps_a_severity(self):
        cfg = clean_cfg({'enabled': 1, 'log': 0, 'period_s': '5', 'max_kb': '999999', 'backups': 'x',
                         'severities': []})
        self.assertEqual((cfg['enabled'], cfg['log']), (True, False))
        self.assertEqual((cfg['period_s'], cfg['max_kb'], cfg['backups']), (10, 65536, 3))
        self.assertEqual(cfg['severities'], ['alarm', 'warn'])
        self.assertEqual(clean_cfg({'severities': ['info', 'alarm']})['severities'], ['alarm', 'info'])


class TestHubRestart(unittest.TestCase):

    def test_without_core_no_export(self):
        hub = StatisticsHub(None, factories=())
        self.assertFalse(hub.restart_audit_export())
        self.assertFalse(hub.audit_export_running())

    def test_restart_stops_the_old_and_starts_as_configured(self):
        old, new = mock.MagicMock(), mock.MagicMock()
        with mock.patch.object(audit_export, 'maybe_start', return_value=None):
            hub = StatisticsHub(SimpleNamespace(), factories=())
        hub._export = old
        with mock.patch.object(audit_export, 'maybe_start', return_value=new) as start:
            self.assertTrue(hub.restart_audit_export())
        old.stop.assert_called_once()
        start.assert_called_once()
        self.assertIs(hub._export, new)
        with mock.patch.object(audit_export, 'maybe_start', return_value=None):
            self.assertFalse(hub.restart_audit_export())             # switched off
        new.stop.assert_called_once()
        self.assertFalse(hub.audit_export_running())


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestWindowButton(unittest.TestCase):

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        self.hub.restart_audit_export = mock.MagicMock(return_value=True)
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core,
                                   get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        from gui.plots.statistic.model import AUDIT
        self.win = StatWindow(root_win)
        self.assertTrue(self.win.model.select(AUDIT))
        end = time.monotonic() + 5.0
        while time.monotonic() < end and (self.win._pending or self.win._audit_data is None):
            self.root.update()
            time.sleep(0.02)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def _buttons(self, widget):
        out = []
        for child in widget.winfo_children():
            if child.winfo_class() == 'TButton':
                out.append(child.cget('text'))
            out += self._buttons(child)
        return out

    def test_button_opens_dialog_and_save_switches_on(self):
        self.assertIn(self.win._getTabStr('stat_aexp_button'), self._buttons(self.win.body))
        cfg = FakeCfg({'enabled': False})
        with mock.patch('cfg.popt_config.POPT_CFG', cfg):
            dlg = self.win._audit_file_export()
            self.root.update()
            self.assertIs(self.win._audit_file_export(), dlg)             # one dialog, raised again
            self.assertFalse(dlg.enabled.get())
            dlg.enabled.set(True)
            dlg.nums['period_s'].set('30')
            saved = dlg.save()
        self.assertTrue(saved['enabled'])
        self.assertEqual(cfg.written[-1][1]['period_s'], 30)
        self.hub.restart_audit_export.assert_called_once()
        self.assertFalse(dlg.winfo_exists())

    def test_dialog_fits_in_every_language(self):
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        from gui.plots.statistic.audit_export_dlg import AuditExportDialog
        rows = []
        for lang in range(len(LANG_IND)):
            with mock.patch('gui.guiToplevelBase.POPT_CFG.get_guiCFG_language', return_value=lang):
                tr = self.win._getTabStr
                dlg = AuditExportDialog(self.win, tr, FakeCfg(None), self.hub, path='/tmp/x/audit_export.log')
                self.root.update()
                rows += [(lang, r) for r in guiCL_fit.overflow(dlg)]
                self.assertLess(dlg.winfo_reqwidth(), 1280)
                self.assertLess(dlg.winfo_reqheight(), 720)
                dlg.destroy()
        self.assertEqual(rows, [])


if __name__ == '__main__':
    unittest.main()
