"""R62b BBS-146: the message center without the facade (no bbs.msg_list, no client) imports nothing of the BBS and
shows an empty window with the hint 'no answer from the core'; the write buttons stay grey. The old HoldRunner path
is only the seam FALLBACK_READ / FALLBACK_WRITE (test_gui_msgcenter_window). Needs a display (xvfb). MD<n>xxx only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import unittest
from unittest import mock

import test_gui_msgcenter_window as tw
from gui.msgcenter import center_win as cw
from cfg.string_tab_msgcenter import _MC as TAB

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestNoClient(tw._Base):
    def setUp(self):
        super().setUp()
        patch = mock.patch.multiple(cw.MessageCenter, FALLBACK_READ=cw.NoClientRead, FALLBACK_WRITE=None)
        patch.start()
        self.addCleanup(patch.stop)

    def test_empty_with_hint(self):
        win = self.open()
        self.assertIn(win._status.cget('text'), set(TAB['mc_no_answer']))
        self.assertEqual(win._list.get_children(), ())
        self.assertIsNone(win._write_facade)
        self.assertEqual(tw.FakeFacade.calls, [])


class TestNoBbsImport(unittest.TestCase):
    def test_center_win_imports_no_bbs(self):
        with open(os.path.join(ROOT, 'gui', 'msgcenter', 'center_win.py'), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        mods = {n.module or '' for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        self.assertEqual(sorted(m for m in mods if m == 'bbs' or m.startswith('bbs.')), [])

    def test_no_client_read_fails_every_read(self):
        read = cw.NoClientRead(lambda: None)
        for name in ('folders', 'list', 'read', 'rubrics', 'queue_partners', 'route_why', 'status'):
            with self.subTest(name=name), self.assertRaises(cw.NoClient):
                getattr(read, name)()


if __name__ == '__main__':
    unittest.main()
