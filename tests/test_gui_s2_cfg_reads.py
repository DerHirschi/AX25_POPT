"""Fern-GUI S2 (KOORDINATION, R57 rest of DEV-GUI): the main window, its frames, the port group monitor and the MH
window read config areas of the core only through the config mirror of the main window (ui_access.mirror_of), not
from POPT_CFG; the GUI's own areas (get_guiCFG_*, load_guiPARM_main) may stay (CFG_READ_ALLOWED)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import test_ui_port_arch_s2 as arch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ('gui/guiMain/guiMain.py', 'gui/guiMain/frames/guiMain_MonFrame.py',
         'gui/guiMain/frames/guiMain_MonTreeFrame.py', 'gui/guiMain/frames/guiMain_ConnStatusFrame.py',
         'gui/guiMain/frames/guiMain_QsoFrame.py', 'gui/guiMain/guiMain_Utilities.py', 'gui/guiDualPortMon.py',
         'gui/guiMH/guiMH.py', 'gui/guiMH/gui_ConnPath_plot.py')


def _cfg_reads(rel):
    """ POPT_CFG.<reader>() calls that are not the GUI's own areas """
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        tree = ast.parse(f.read())
    return sorted(n.func.attr for n in ast.walk(tree)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and isinstance(n.func.value, ast.Name) and n.func.value.id == 'POPT_CFG'
                  and n.func.attr not in arch.CFG_READ_ALLOWED)


class TestNoDirectReads(unittest.TestCase):
    def test_only_the_gui_areas_from_popt_cfg(self):
        self.assertEqual({rel: _cfg_reads(rel) for rel in FILES if _cfg_reads(rel)}, {})


class _Mirror:
    """ records the reads; answers like the config """
    def __init__(self, **answers):
        self.reads, self._answers = [], answers

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)

        def read(*args, **kwargs):
            self.reads.append((name, args, kwargs))
            return self._answers[name]
        return read


class TestOwners(unittest.TestCase):
    """ each place asks the mirror of the main window: in the remote GUI (S4) only that one knows the core """

    def test_ftext_over_the_window_mirror(self):
        from gui.guiMain import guiMain_Utilities as gu
        main, mirror = object(), _Mirror(get_f_text_fm_id=('', 'utf-8'))
        with mock.patch.object(gu, 'mirror_of', lambda owner: mirror if owner is main else None):
            gu.GuiUtilities._insert_ftext_fm_menu(SimpleNamespace(_root_cl=main), 3)
        self.assertEqual(mirror.reads, [('get_f_text_fm_id', (), {'f_id': 3})])

    def test_mh_window_uses_its_root(self):
        from gui.guiMH import guiMH
        main = object()
        with mock.patch.object(guiMH, 'mirror_of', side_effect=lambda owner: owner) as mo:
            self.assertIs(guiMH._cfg(SimpleNamespace(_root_win=main)), main)
            guiMH._cfg(SimpleNamespace())                       # a fake without root: the local mirror
        self.assertEqual(mo.call_args_list[-1], mock.call(None))

    def test_conn_path_plot_uses_the_main_window(self):
        import inspect
        from gui.guiMH import gui_ConnPath_plot as cp
        self.assertIn("mirror_of(getattr(self._root_win, '_root_win', self._root_win))", inspect.getsource(cp))

    def test_port_group_tab_gets_the_main_window(self):
        import inspect
        from gui import guiDualPortMon as dp
        self.assertIn('cfg_owner', inspect.signature(dp.DP_MonitorTab.__init__).parameters)
        self.assertIn('cfg_owner=self._root_win', inspect.getsource(dp.DualPort_Monitor))


if __name__ == '__main__':
    unittest.main()
