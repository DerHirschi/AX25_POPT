"""PRIO 58e FWDNEG, GUI part (gap audit R42 B1, BBS>GUI-43): 'Negotiate partner ...' window of the partner tab.
fwdneg_start / issue_code / drafts run in a worker thread, never in the Tk thread; the code is never logged; 'take'
pre-fills the editor, the draft is dropped only after the save. Calls MD<n>xxx only. Needs xvfb."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.default_config import getNew_BBS_cfg
from fnc.str_fnc import get_strTab
from tests.test_bbs_settings_bs3 import FakePopt, _partner, _tk_root
from tests.test_bbs_suggest_58c import _shown, _wait
from bbs_settings_link import DirectLink
from gui.bbs_gui.bbs_settings.bbs_link import OffLink

DRAFT = dict(call='MD5NEW', side='A', time=1.0e9, pn=True, bl=False, bin=['B'], dist_out=['eu'], topic_out=[],
             haddr='MD5NEW.#AB.DEU.EU', path=['MD5NEW'], window='')
CODE = '493817'


class FakeBBS:
    def __init__(self):
        self.threads = []
        self.calls = []
        self.drafts = [dict(DRAFT)]
        self.start_res = (True, 'connecting')

    def _rec(self, *call):
        self.threads.append(threading.current_thread())
        self.calls.append(call)

    def get_partner_states(self):
        return {}

    def get_fwdneg_drafts(self):
        self._rec('drafts')
        return [dict(d) for d in self.drafts]

    def drop_fwdneg_draft(self, call):
        self._rec('drop', call)
        before = len(self.drafts)
        self.drafts = [d for d in self.drafts if d['call'] != call]
        return len(self.drafts) != before

    def fwdneg_start(self, call, kind='AUTH', code='', port_id=-1):
        self._rec('start', call, kind, code, port_id)
        return self.start_res

    def fwdneg_issue_code(self, call):
        self._rec('code', call)
        return CODE


class _Tab(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.cfg = dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={'MD2BBS': _partner('MD2BBS')})
        self.bbs = FakeBBS()
        self.link = DirectLink(self.bbs)
        root_win = SimpleNamespace(style=None, add_win=None, get_bbs_link=lambda: self.link,
                                   get_root_pms_cfg=lambda: self.cfg, flush_routing=lambda: None,
                                   partners_changed=lambda: None)
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        self.tab = BBSPartnerSettings(ttk.Notebook(self.root), root_win, popt_cfg=FakePopt())
        self.addCleanup(self.tab.destroy_win)

    def open(self):
        self.tab._fwdneg()
        dlg = self.tab._fwdneg_win
        self.assertTrue(_wait(dlg, lambda: dlg._worker is None))
        return dlg


class TestWindow(_Tab):
    def test_one_window_drafts_loaded_through_the_facade(self):
        # BBS-116: the dialog asks the core (bbs.fwdneg_drafts), it never holds the BBS object
        dlg = self.open()
        self.tab._fwdneg()
        self.assertIs(self.tab._fwdneg_win, dlg)
        self.assertEqual(list(dlg._rows), ['MD5NEW'])
        self.assertEqual(sorted({n for n, _a in self.link.asked if n.startswith('bbs.fwdneg')}),
                         ['bbs.fwdneg_drafts', 'bbs.fwdneg_status'])         # PRIO 127 a F1: runs and results
        self.assertFalse(hasattr(dlg, '_bbs'))
        self.assertEqual(dlg._call_var.get(), 'MD2BBS')          # the chosen partner
        dlg.close()
        self.assertIsNone(self.tab._fwdneg_win)

    def test_start_with_code_through_the_core_and_the_code_field_is_cleared(self):
        dlg = self.open()
        dlg._call_var.set('md5new')
        dlg._kind_var.set('CODE')
        dlg._kind_changed()
        dlg._code_var.set('ABC123')
        port = next(iter(dlg._ports))
        dlg._port_var.set(port)
        dlg._start()
        self.assertTrue(_wait(dlg, lambda: dlg._worker is None))
        self.assertEqual(self.bbs.calls[-1], ('start', 'MD5NEW', 'CODE', 'ABC123', int(dlg._ports[port])))
        self.assertEqual(dlg._code_var.get(), '')
        self.assertIn('MD5NEW', dlg._msg.cget('text'))
        self.assertIn(('bbs.fwdneg_start', {'call': 'MD5NEW', 'kind': 'CODE', 'code': 'ABC123',
                                            'port_id': int(dlg._ports[port])}), self.link.asked)   # slow command

    def test_start_refused_says_why(self):
        self.bbs.start_res = (False, 'no S&F password for this BBS')
        dlg = self.open()
        dlg._call_var.set('MD5NEW')
        dlg._start()
        self.assertTrue(_wait(dlg, lambda: dlg._worker is None))
        self.assertEqual(self.bbs.calls[-1][2:4], ('AUTH', ''))       # AUTH sends no code
        self.assertIn('no S&F password', dlg._msg.cget('text'))

    def test_code_is_shown_never_logged(self):
        dlg = self.open()
        dlg._call_var.set('MD5NEW')
        with self.assertLogs(level='DEBUG') as logs:
            import logging
            logging.getLogger().debug('marker')
            dlg._issue_code()
            self.assertTrue(_wait(dlg, lambda: dlg._worker is None))
        self.assertIn(CODE, dlg._code_out.get('1.0', 'end'))
        self.assertFalse([line for line in logs.output if CODE in line])

    def test_discard_drops_the_draft(self):
        dlg = self.open()
        dlg._tree.selection_set('MD5NEW')
        dlg._draft_action('reject')
        self.assertTrue(_wait(dlg, lambda: dlg._worker is None and not dlg._rows))
        self.assertIn(('drop', 'MD5NEW'), self.bbs.calls)

    def test_take_prefills_and_drops_only_after_the_save(self):
        dlg = self.open()
        dlg._tree.selection_set('MD5NEW')
        dlg._draft_action('take')
        self.assertIs(self.tab._fwdneg_win, dlg)                       # PRIO 127 a F7: stays open, draft marked
        self.assertIn('MD5NEW', self.cfg['fwd_bbs_cfg'])
        self.assertTrue(self.cfg['fwd_bbs_cfg']['MD5NEW']['pn_fwd'])
        self.assertNotIn(('drop', 'MD5NEW'), self.bbs.calls)          # not saved yet
        self.tab.save_config()
        self.tab.saved()
        self.assertTrue(_wait(self.root, lambda: ('drop', 'MD5NEW') in self.bbs.calls))

    def test_without_bbs_everything_is_locked(self):
        self.bbs = None
        holder = ttk.Frame(self.root)
        holder.fwdneg_closed = lambda: None
        from gui.bbs_gui.bbs_settings.guiBBS_Fwdneg import BBSFwdnegDialog
        dlg = BBSFwdnegDialog(holder, OffLink(), lambda k: get_strTab(k, 0, warning=False), {'0 P0': '0'})
        self.assertTrue(all(b.instate(['disabled']) for b in dlg._btn.values()))
        dlg.close()


FIT_THEMES = ('default', 'clam', 'alt', 'classic')     # built in (awthemes need data/)


class TestFit(unittest.TestCase):
    """ user rule: no main-frame scrolling at 1280x720 and 1536x810, all languages (guiCL_fit) """
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)

    def _misfits(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Fwdneg import BBSFwdnegDialog
        from gui.gui_classes.guiCL_fit import fit_report
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        bad = []
        try:
            for theme in [t for t in FIT_THEMES if t in style.theme_names()]:
                style.theme_use(theme)
                for lang in sorted(LANG_IND.values()):
                    holder = ttk.Frame(self.root)
                    holder.fwdneg_closed = lambda: None
                    dlg = BBSFwdnegDialog(holder, OffLink(), lambda k, _l=lang: get_strTab(k, _l, warning=False),
                                          {'0 Port-0': '0', '1 Port-1': '1'}, '0 Port-0')
                    dlg._loaded([dict(DRAFT, call=f'MD{n}NEW') for n in range(2, 10)])     # more rows than fit
                    _shown(dlg)
                    bad += [dict(r, theme=theme, lang=lang) for r in fit_report(dlg)]
                    dlg.destroy()
                    holder.destroy()
        finally:
            style.theme_use(theme0)
        return bad

    def test_dialog_fits_all_languages_and_themes(self):
        """ GUI-2>GUI-24: every built-in theme, not only default """
        bad = self._misfits()
        self.assertEqual(bad, [], bad)

    def test_dialog_fits_with_ten_percent_wider_fonts(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            bad = self._misfits()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [], bad)

if __name__ == '__main__':
    unittest.main()
