"""PRIO 40: tooltips of the routing GUI come from the router parameter reference (core/routing/param_doc.py)."""
import tkinter as tk
from tkinter import ttk
import unittest
from unittest import mock

from core.routing import param_doc
from gui.routing import param_tips as pt


def _used_keys() -> list:
    from core.routing.bridge import CLASSES
    from core.routing.ip.ip_config import LIMITS_RANGE
    from gui.routing import check_model as cm
    from gui.routing.tab_config import PARAMS
    bridge = [(src, dst) for src in CLASSES for dst in CLASSES if dst != 'local' and src != dst]
    return pt.gui_keys(params=[k for k, _t in PARAMS], check=cm.SWITCHES + cm.LIMITS + cm.LOCK_SWITCHES + cm.LOCK_LIMITS,
                       bridge=bridge, ip_limits=LIMITS_RANGE)


class TestParamTipsModel(unittest.TestCase):
    def test_every_used_key_has_a_tooltip(self):
        """A typo in a key would leave a field without help: every key gives text in DE and EN."""
        keys = _used_keys()
        self.assertGreater(len(keys), 80)
        for key in keys:
            for lang in (0, 1):
                self.assertTrue(pt.tip(key, lang).strip(), f'{key} lang {lang}')

    def test_text_comes_from_param_doc(self):
        self.assertEqual(pt.tip('params.min_quality', 0), param_doc.tooltip('params.min_quality', 0))
        self.assertEqual(pt.tip('check.effect', 1), param_doc.tooltip('check.effect', 1))
        self.assertEqual(pt.tip('no.such.key', 0), '')
        self.assertEqual(pt.tip('', 0), '')

    def test_key_helpers(self):
        self.assertEqual(pt.link_key('call'), 'links.*.call')
        self.assertEqual(pt.link_key('call', local=True), 'local.*.call')
        self.assertEqual(pt.link_key('digis', local=True), 'links.*.digis')       # no local.* key: the link text
        self.assertEqual(pt.bridge_key('inp', 'netrom'), 'bridge.inp.netrom')
        self.assertEqual(pt.check_key('recheck_min'), 'check.recheck_min')
        self.assertEqual(pt.debug_key('log_mb'), 'debug.log_mb')

    def test_old_check_tips_are_gone(self):
        """One source per text: the rt_check_tip_* strings were replaced by param_doc."""
        from cfg.string_tab_routing import STR_TABLE_ROUTING
        self.assertFalse([k for k in STR_TABLE_ROUTING if k.startswith('rt_check_tip_')])


class TestParamTipsWidgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def test_link_dialog_fields_have_tips(self):
        from gui.routing import link_dialog
        made = []
        real = link_dialog.param_tip

        def spy(key, *widgets):
            made.append(key)
            return real(key, *widgets)
        with mock.patch.object(link_dialog, 'param_tip', spy), mock.patch.object(link_dialog.LinkDialog, 'grab_set'):
            dlg = link_dialog.LinkDialog(self.root, {1: ('PORT1', 'KISS')}, None, lambda *_a: None, [])
        try:
            self.assertEqual(set(made), {pt.link_key(f) for f in pt.LINK_FIELDS})
        finally:
            dlg.destroy()
        made.clear()
        with mock.patch.object(link_dialog, 'param_tip', spy), mock.patch.object(link_dialog.LinkDialog, 'grab_set'):
            dlg = link_dialog.LinkDialog(self.root, {1: ('PORT1', 'KISS')}, None, lambda *_a: None, [],
                                         local_only=True)
        try:
            self.assertIn('local.*.call', made)
        finally:
            dlg.destroy()

    def test_param_tip_reads_the_language_when_shown(self):
        from gui.routing import common
        win = tk.Toplevel(self.root)
        try:
            entry = ttk.Entry(win)
            entry.pack()
            win.update()
            with mock.patch.object(common.Tooltip, '__init__', return_value=None) as init:
                common.param_tip('params.min_quality', entry)
            text = init.call_args[0][1]
            with mock.patch.object(common.POPT_CFG, 'get_guiCFG_language', return_value=1):
                self.assertEqual(text(), param_doc.tooltip('params.min_quality', 1))
            with mock.patch.object(common.POPT_CFG, 'get_guiCFG_language', return_value=0):
                self.assertEqual(text(), param_doc.tooltip('params.min_quality', 0))
        finally:
            win.destroy()

    def test_heading_tips_per_column(self):
        from gui.routing.common import SortableTree, heading_tips
        from gui.routing.tab_config import ROUTE_COLUMNS
        win = tk.Toplevel(self.root)
        try:
            table = SortableTree(win, ROUTE_COLUMNS, height=3)
            table.pack()
            win.update()
            tip = heading_tips(table, pt.ROUTE_COLUMN_KEYS)
            tip._col = 'metric'
            self.assertEqual(tip.text, param_doc.tooltip('ip.routes.*.metric',
                                                         common_lang()))
            tip._col = None
            self.assertEqual(tip.text, '')
        finally:
            win.destroy()


def common_lang():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_guiCFG_language()


if __name__ == '__main__':
    unittest.main()
