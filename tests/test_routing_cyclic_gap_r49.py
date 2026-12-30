import cli  # noqa: F401  (import order: avoids circular imports)
"""NETROM-113 (R49, user 24.12.): the cyclic route check has its own gap check.cyclic_gap, separate from the minimum
gap of the rechecks. 0 (factory, old configs) keeps the former rule: a cyclic check waits min_gap after every
automatic check. Counter-checks: with 0 the old behaviour, the recheck gap does not follow the cyclic gap."""
import os
import time
import unittest

from cli.cli_commands import cli_cmd_routing
from core.routing.cli_view import show_check
from core.routing.config import CHECK_LIMITS, getNew_check_cfg, normalize_check_cfg
from tests.test_routing_sim import RoutingSimBase, pump
from tests.display_ok import display_ok


class TestConfig(unittest.TestCase):
    def test_default_and_old_config(self):
        self.assertEqual(CHECK_LIMITS['cyclic_gap'], (0, 0, 86400))
        self.assertEqual(getNew_check_cfg()['cyclic_gap'], 0)
        old = getNew_check_cfg()
        del old['cyclic_gap']
        self.assertEqual(normalize_check_cfg(old)['cyclic_gap'], 0)         # old config: as before
        self.assertEqual(normalize_check_cfg(dict(cyclic_gap=99999))['cyclic_gap'], 86400)
        self.assertEqual(normalize_check_cfg(dict(cyclic_gap=-5))['cyclic_gap'], 0)

    def test_param_doc_and_schema(self):
        from core.routing import param_doc as D
        self.assertIn('check.cyclic_gap', D.DOC)
        self.assertEqual(D.value_range('check.cyclic_gap'), (0, 86400))
        self.assertEqual(D.default('check.cyclic_gap'), 0)

    def test_gui_field_and_eleven_languages(self):
        from cfg.string_tab import STR_TABLE
        from gui.routing.check_model import LIMITS
        self.assertEqual(LIMITS[:2], ('min_gap', 'cyclic_gap'))
        self.assertEqual(len(STR_TABLE['rt_check_lim_cyclic_gap']), 11)
        self.assertTrue(all(STR_TABLE['rt_check_lim_cyclic_gap']))
        from core.routing.param_doc import tooltip                         # one source: param_doc (PRIO 40)
        for lang in range(11):
            text = tooltip('check.cyclic_gap', lang)
            self.assertIn('0–86400', text, lang)                            # range
            self.assertIn('s', text.split('\n')[1], lang)


class TestPlanner(RoutingSimBase):
    def setUp(self):
        super().setUp()
        self.cfg = getNew_check_cfg()
        self.a.check.configure(self.cfg)
        self.advance(15)
        self.chk = self.a.check

    def configure(self, **values):
        self.cfg.update(values)
        self.chk.configure(self.cfg)

    def _first_cyclic(self):
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 1)
        pump()

    def test_zero_keeps_the_min_gap_rule(self):
        """counter-check: factory 0, the cyclic check goes as soon as min_gap is over"""
        self.configure(cyclic=True)
        self._first_cyclic()
        self.chk.tick()
        self.assertEqual(self.chk.pause, 'gap')
        self.chk.next_auto = 0
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 2)

    def test_own_gap_after_the_last_cyclic_check(self):
        self.configure(cyclic=True, cyclic_gap=600)
        self._first_cyclic()
        self.assertGreater(self.chk.next_cyclic, time.time() + 590)
        self.chk.next_auto = 0                                              # min_gap over
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 1)                          # still waits its own gap
        self.assertEqual(self.chk.pause, 'gap')
        self.assertGreater(self.chk.snapshot()['next_cyclic'], time.time() + 590)
        self.chk.next_cyclic = 0
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 2)

    def test_rechecks_keep_the_min_gap(self):
        self.configure(cyclic=True, on_demand=True, cyclic_gap=3600)
        self._first_cyclic()
        self.chk.observe('CCC', 'BBB', False, 'l4')                         # suspicion -> on-demand check
        self.chk.next_auto = 0
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 2)                          # not held by the cyclic gap
        pending = list(self.a.nrr.pending.values()) or [i for i in self.chk.pending.values()]
        self.assertEqual(pending[0]['dest'], 'CCC')

    def test_recheck_gap_does_not_follow_the_cyclic_gap(self):
        self.configure(min_gap=60)
        before = self.chk.recheck_gap()
        self.configure(cyclic_gap=3600)
        self.assertEqual(self.chk.recheck_gap(), before)
        self.assertEqual(before, 600.0)                                     # 30 min / 3, at least min_gap

    def test_cyclic_gap_below_min_gap_is_not_held_by_min_gap(self):
        """min_gap only applies to rechecks: a short cyclic gap is not stretched to min_gap"""
        self.configure(cyclic=True, cyclic_gap=30, min_gap=600)
        self._first_cyclic()
        self.assertGreater(self.chk.next_auto, time.time() + 590)
        self.chk.next_cyclic = 0
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 2)

    def test_on_demand_waits_min_gap_even_if_cyclic_is_ready(self):
        self.configure(on_demand=True, cyclic=False, cyclic_gap=30, min_gap=600)
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 1)
        pump()
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self.chk.next_cyclic = 0
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 1)
        self.assertEqual(self.chk.pause, 'gap')

    def test_status_line(self):
        self.configure(cyclic=True)
        self.assertIn('Cyclic:      60 s after every check (minimum gap)', show_check(self.chk.snapshot()))
        self.configure(cyclic_gap=900)
        self.assertIn('Cyclic:      every 900 s (own gap)', show_check(self.chk.snapshot()))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestGuiFit(unittest.TestCase):
    """tab Check with the new field: the upper band and the field fit at 1280x720 / 1536x810, all languages,
    also with 10 % wider fonts (DEV-GUI-2 does the acceptance)"""

    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def _misfits(self):
        import tkinter as tk
        from tkinter import ttk
        from unittest import mock
        from gui.routing.tab_check import CheckTab
        out = []
        for lang in range(11):
            with mock.patch('gui.routing.tab_check.POPT_CFG.get_guiCFG_language', return_value=lang):
                for width, height in ((1280, 720), (1536, 810)):
                    top = tk.Toplevel(self.root)
                    top.geometry(f'{width}x{height}+0+0')
                    areas = ttk.Notebook(top)
                    areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
                    sub = ttk.Notebook(areas)
                    areas.add(sub, text='Area')
                    tab = CheckTab(sub, mock.MagicMock())
                    sub.add(tab, text='Tab')
                    for _ in range(3):
                        top.update()
                    band = tab.winfo_children()[0]
                    if band.winfo_reqwidth() > tab.winfo_width():
                        out.append((lang, width, 'band', band.winfo_reqwidth(), tab.winfo_width()))
                    var = tab._lim['cyclic_gap']
                    boxes = [w for frame in band.winfo_children() for w in frame.winfo_children()
                             if isinstance(w, ttk.Spinbox) and str(w.cget('textvariable')) == str(var)]
                    if len(boxes) != 1 or boxes[0].winfo_width() < boxes[0].winfo_reqwidth() \
                            or boxes[0].winfo_rootx() + boxes[0].winfo_width() > tab.winfo_rootx() + tab.winfo_width():
                        out.append((lang, width, 'field'))
                    top.destroy()
        return out

    def test_fits(self):
        self.assertEqual(self._misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self._misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


class TestManualFailureNeedsAutomaticCheck(RoutingSimBase):
    """NETROM-113 side order (KOORDINATION 24.12., live 02:03 'suspect -> dead (3 fails, lock 120 min)' after
    nrr-manual): a lock never rests on manual checks alone; with verify on one automatic NRR decides."""

    def setUp(self):
        super().setUp()
        self.cfg = getNew_check_cfg()
        self.cfg.update(effect=True)
        self.a.check.configure(self.cfg)
        self.advance(15)
        self.chk = self.a.check
        self.peer = self.a.db.find_peer('BBB')
        self.key = ('CCC', 'BBB')

    def configure(self, **values):
        self.cfg.update(values)
        self.chk.configure(self.cfg)

    def _manual_timeout(self):
        self.chk.nrr_result(dict(dest='CCC', via='BBB', status='timeout', text='no answer'))

    def _live_case(self):
        """two failures before (an automatic NRR timeout and an L4 failure), the 3rd one is a manual NRR"""
        self.chk.observe('CCC', 'BBB', False, 'nrr', 'no answer', active=True)
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self._manual_timeout()
        return self.chk.pairs[self.key]

    def _verify_now(self):
        self.chk._verify[self.key] = 0
        self.chk.next_auto = 0
        self.chk.tick()
        self.assertEqual(next(iter(self.chk.pending.values()))['kind'], 'verify')
        return next(iter(self.chk.pending))

    def test_live_case_no_lock_until_the_automatic_check(self):
        state = self._live_case()
        self.assertEqual(state.state, 'suspect')
        self.assertFalse(state.blocked)
        self.assertTrue(self.peer.routes['CCC'].quality)                    # route still used
        self.assertIn(self.key, self.chk._verify)
        self.assertIn('last one manual, verification pending', self.a.db.changes[-1][2])
        uid = self._verify_now()
        self.chk.nrr_result(dict(uid=uid, dest='CCC', via='BBB', status='timeout', text='no answer'))
        self.assertEqual(state.state, 'dead')                               # confirmed automatically: lock
        self.assertTrue(state.blocked)
        self.assertEqual(self.peer.routes['CCC'].quality, 0)

    def test_automatic_ok_clears_it(self):
        state = self._live_case()
        uid = self._verify_now()
        self.chk.nrr_result(dict(uid=uid, dest='CCC', via='BBB', status='ok', text='Route', hops=[]))
        self.assertEqual(state.state, 'ok')
        self.assertFalse(self.chk._verify)

    def test_only_manual_nrr_failures(self):
        self.configure(passive=False)
        for _ in range(3):
            self._manual_timeout()
        state = self.chk.pairs[self.key]
        self.assertEqual(state.state, 'suspect')
        self.assertFalse(state.blocked)
        due = self.chk._verify[self.key]
        self._manual_timeout()                                              # further manual ones: no lock,
        self.assertEqual((state.state, self.chk._verify[self.key]), ('suspect', due))   # due time kept

    def test_manual_nrr_and_l4_failures_without_automatic_nrr(self):
        self._manual_timeout()
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self.chk.observe('CCC', 'BBB', False, 'l4')                          # deciding one passive, NRR only manual
        state = self.chk.pairs[self.key]
        self.assertEqual(state.state, 'suspect')
        self.assertIn('NRR only manual', self.a.db.changes[-1][2])

    def test_counter_check_automatic_deciding_failure_locks(self):
        self._manual_timeout()
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self.chk.observe('CCC', 'BBB', False, 'nrr', 'no answer', active=True)   # 3rd: automatic
        state = self.chk.pairs[self.key]
        self.assertEqual(state.state, 'dead')
        self.assertTrue(state.blocked)

    def test_counter_check_verify_off_locks_as_before(self):
        self.configure(verify=False)
        state = self._live_case()
        self.assertEqual(state.state, 'dead')
        self.assertTrue(state.blocked)
        self.assertNotIn(self.key, self.chk._verify)


class TestCli(unittest.TestCase):
    def test_cyclicgap_word(self):
        import inspect
        source = inspect.getsource(cli_cmd_routing.CliCmdRouting)
        self.assertIn("words[0] == 'CYCLICGAP'", source)
        self.assertIn('admin.check_set(cyclic_gap=int(words[1]))', source)
        self.assertIn('CYCLICGAP <0..86400 s', source)


if __name__ == '__main__':
    unittest.main()
