import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""GCV-6/7 (R83, DEV-Testwache value comparison): a remote admin's settings window showed the factory value for
File transfer > Share (share_gets_per_hour, share_upload_total_kb, ... ) and PRP > handshake timeout. The core's
cfg.get for a remote admin (secret_gate.MASKED -> leaks.redact_secrets) took NEVER_READ on its own - its 'sha\\w*'
has no word start and took share_*, handshake_*: '***' came, the page's normalizer put the factory value in, and an
Apply would have saved it. Now:
  - core (own commit): NEVER_READ's 'sha' from a word start - plain numbers come
  - a page whose own fields still come masked ('***') is locked: inputs disabled, a hint names them, nothing saved
The core part has its own test (test_ui_port_never_read_gcv67_r83). Values off the factory ones. Counter-check:
on the base the page has no lock and saves the factory value."""
import tkinter as tk
import unittest
from unittest import mock

from cfg.ft_cfg import getNew_ft_cfg
from core.ui_port import leaks

SEED_FT = {'share_gets_per_hour': 152, 'share_upload_total_kb': 631954, 'share_max_file_kb': 4321,
           'share_upload_max_file_kb': 777, 'share_upload_call_kb': 888}


class _TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    @staticmethod
    def raw_reader(area, value):
        from cfg.popt_config import POPT_CFG
        orig = POPT_CFG.get_CFG_by_key

        def read(key, *args, **kwargs):
            return value if key == area else orig(key, *args, **kwargs)
        return mock.patch.object(POPT_CFG, 'get_CFG_by_key', read)


def _inputs(widget, out=None):
    out = [] if out is None else out
    for child in widget.winfo_children():
        if child.winfo_class() in ('TSpinbox', 'TEntry', 'TCheckbutton', 'TCombobox'):
            out.append(child)
        _inputs(child, out)
    return out


class TestFtPage(_TkCase):
    def tab(self, raw, stored):
        from cfg.popt_config import POPT_CFG
        from gui.settings.guiFTSettings import FTSettings
        from cfg.ft_cfg import normalize_ft_cfg
        patches = [self.raw_reader('ft_cfg', raw),
                   mock.patch.object(POPT_CFG, 'get_ft_cfg', lambda: normalize_ft_cfg(raw)),
                   mock.patch.object(POPT_CFG, 'set_ft_cfg', lambda c: stored.update(ft=c)),
                   mock.patch.object(POPT_CFG, 'get_logging_cfg', lambda: {'ft_log': False}),
                   mock.patch.object(POPT_CFG, 'set_logging_cfg', lambda c: stored.update(log=c))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return FTSettings(self.root)

    def test_masked_values_lock_the_page(self):
        raw = dict(getNew_ft_cfg(), share_gets_per_hour=leaks.REDACTED, share_upload_total_kb=leaks.REDACTED)
        stored = {}
        tab = self.tab(raw, stored)
        self.assertEqual(tab.masked, ['share_gets_per_hour', 'share_upload_total_kb'])
        self.assertTrue(all('disabled' in w.state() for w in _inputs(tab)))
        from gui.settings import ft_model as fm
        self.assertIn(tab._get(fm.label_key('share_gets_per_hour')), tab._error_label.cget('text'))
        tab._vars['rx_part_max'].set('7')                   # even a change: nothing written
        self.assertFalse(tab.has_changes())
        self.assertFalse(tab.save_config())
        self.assertEqual(stored, {})

    def test_values_there_page_as_before(self):
        raw = dict(getNew_ft_cfg(), **SEED_FT)
        stored = {}
        tab = self.tab(raw, stored)
        self.assertEqual(tab.masked, [])
        self.assertEqual(tab._vars['share_upload_total_kb'].get(), '631954')
        self.assertFalse(any('disabled' in w.state() for w in _inputs(tab) if w.winfo_class() == 'TSpinbox'))
        tab._vars['rx_part_max'].set('7')
        self.assertTrue(tab.save_config())
        self.assertEqual((stored['ft']['share_upload_total_kb'], stored['ft']['share_gets_per_hour']), (631954, 152))


class TestPrpPage(_TkCase):
    def tab(self, prp, saved):
        from cfg.popt_config import POPT_CFG
        from gui.settings import guiPRPSettings
        from tests.test_gui_prp_shell_section import FakeProxy
        patches = [self.raw_reader('prp_cfg', prp),
                   mock.patch.object(type(POPT_CFG), 'prp_cfg', new_callable=mock.PropertyMock,
                                     return_value=dict(prp)),
                   mock.patch.object(POPT_CFG, 'set_prp_cfg', lambda c: saved.append(c)),
                   mock.patch.object(guiPRPSettings, 'ShellProxy', lambda _w: FakeProxy())]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return guiPRPSettings.PRPSettings(self.root)

    def test_masked_timeout_locks_the_page(self):
        saved = []
        tab = self.tab({'handshake_timeout': leaks.REDACTED, 'handshake_always': True}, saved)
        self.assertEqual(tab.masked, ['handshake_timeout'])
        self.assertIn('handshake_timeout', tab._masked_lbl.cget('text'))
        self.assertTrue(all('disabled' in w.state() for w in _inputs(tab)))
        self.assertFalse(tab.save_config())
        self.assertEqual(saved, [])

    def test_timeout_there_shown_and_kept(self):
        saved = []
        tab = self.tab({'handshake_timeout': 93}, saved)
        self.assertEqual((tab.masked, tab._handshake_timeout_var.get()), ([], 93))
        self.assertTrue(tab.save_config())
        self.assertEqual(saved[-1]['handshake_timeout'], 93)


if __name__ == '__main__':
    unittest.main()
