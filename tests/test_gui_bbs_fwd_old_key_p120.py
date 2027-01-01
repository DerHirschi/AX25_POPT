"""
PRIO 120 rest (KOORDINATION>PLAN-AUTOMATION-57 E1): the old forward queue window BBS_fwd_Q is gone. Its key
'pms_fwq_q' (menu, side panel, alarm frame, netmap / route audit jump) opens the BBS window on Operation > Queue;
the jump to a partner takes the BBS window's forward panel. No product file names the old class any more; its panel
tests run against tests/bbs_fwdq_window.FwdQWindow. Invented calls only.
"""
import ast
import os
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Win:
    def __init__(self):
        self.shown = []
        self.panel = mock.MagicMock()

    def show(self, area, key='', select=''):
        self.shown.append((area, key))

    def fwdq(self):
        return self.panel

    def winfo_exists(self):
        return True


def _manager():
    from gui.guiMain import guiMain_ToplevelManager as tm

    class Bare(tm.ToplevelManager):
        def __getattr__(self, name):        # the other window attributes of the table: no window open
            if name.startswith('__'):
                raise AttributeError(name)
            return None
    man = Bare.__new__(Bare)
    man._gui_root = SimpleNamespace(main_win=None)
    man.bbs_win = None
    man.built = []

    def build(manager, key, make):
        manager.built.append(key)
        manager.bbs_win = _Win()
    return tm, man, build


class OldKey(unittest.TestCase):
    def test_old_key_opens_the_bbs_window_on_the_queue(self):
        tm, man, build = _manager()
        with mock.patch.object(tm, '_build_window', build), \
                mock.patch.object(tm.ToplevelManager, 'module_hidden', lambda _s, _k: False), \
                mock.patch.object(tm, 'window_refused', lambda _k: False):
            man.open_window('pms_fwq_q')
            self.assertEqual(man.built, ['bbs_window'])
            self.assertEqual(man.bbs_win.shown, [('operation', 'queue')])
            man.open_window('pms_fwq_q')                     # open: lifted and shown again, not built twice
            self.assertEqual(man.built, ['bbs_window'])
            self.assertEqual(man.bbs_win.shown, [('operation', 'queue')] * 2)

    def test_refused_remote_login_gets_no_window(self):
        tm, man, build = _manager()
        with mock.patch.object(tm, '_build_window', build), \
                mock.patch.object(tm.ToplevelManager, 'module_hidden', lambda _s, _k: False), \
                mock.patch.object(tm, 'window_refused', lambda k: k == 'bbs_window'), \
                mock.patch.object(tm.ToplevelManager, '_open_role_note') as note:
            man.open_window('pms_fwq_q')
        self.assertEqual(man.built, [])
        note.assert_called_once_with('bbs_window')          # GCV-31/36: the role note of the BBS window
        self.assertEqual(tm.WINDOW_NEEDS['pms_fwq_q'], tm.WINDOW_NEEDS['bbs_window'])

    def test_bbs_module_off_hides_it(self):
        tm, man, build = _manager()
        with mock.patch.object(tm, '_build_window', build), \
                mock.patch.object(tm.ToplevelManager, 'module_hidden', lambda _s, k: k == 'bbs_window'), \
                mock.patch.object(tm, 'window_refused', lambda _k: False):
            man.open_window('pms_fwq_q')
        self.assertEqual(man.built, [])

    def test_jump_to_a_partner_takes_the_panel(self):
        from gui.bbs_gui import bbs_fwd_jump as jump
        win = _Win()
        win.panel.select_partner.return_value = True
        opened = []
        man = SimpleNamespace(bbs_win=win, open_window=opened.append)
        self.assertIs(jump.open_bbs_fwd(SimpleNamespace(toplevel_manager=man), 'routes', 'MD2BBX'), win.panel)
        self.assertEqual(opened, ['pms_fwq_q'])
        win.panel.select_partner.assert_called_once_with('MD2BBX')


class NoOldClass(unittest.TestCase):
    def test_no_product_file_names_bbs_fwd_q(self):
        hits = []
        for top in ('gui', 'core', 'bbs', 'cli', 'web', 'fnc', 'cfg'):
            for base, _dirs, files in os.walk(os.path.join(ROOT, top)):
                for name in files:
                    if name.endswith('.py'):
                        path = os.path.join(base, name)
                        with open(path, encoding='utf-8') as f:
                            src = f.read()
                        tree = ast.parse(src)
                        for node in ast.walk(tree):
                            if isinstance(node, (ast.Name, ast.Attribute, ast.ClassDef)):
                                ident = getattr(node, 'id', None) or getattr(node, 'attr', None) \
                                    or getattr(node, 'name', None)
                                if ident in ('BBS_fwd_Q', 'BBS_fwd_q_list'):
                                    hits.append(os.path.relpath(path, ROOT))
        self.assertEqual(sorted(set(hits)), [])

    def test_owner_and_p176_register(self):
        from gui import gui_modules
        from tests.gui_compare import windows
        self.assertNotIn('pms_fwq_q', gui_modules.OWNER['window'])
        self.assertEqual(windows.MENU_KEY['bbs_fwd_queue'], 'bbs:window_queue')
        self.assertIn('bbs:window_queue', windows.WINDOWS)
        self.assertNotIn('window:pms_fwq_q', windows.all_keys(ROOT))


if __name__ == '__main__':
    unittest.main()
