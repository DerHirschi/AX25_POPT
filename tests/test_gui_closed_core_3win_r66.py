"""R66 (DEV-GUI-2, sweep find 1): new connection, right level editor and port group window subscribe over
gui_classes.ui_subscribe.subscribe_or_none like DX mode / pipe tools / station monitor (2957e8322). With a closed
UiClient (subscribe raises RuntimeError '<id>: closed') they opened not at all - the port group window stayed
registered half built and its tasker logged "no attribute '_sub'" every tick. Stand-ins only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import unittest
from unittest import mock

import cfg.log_helpers as lh

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ('gui/guiNewConnWin.py', 'gui/guiRightLevelEditor.py', 'gui/portgroup/window.py')


class ClosedClient:
    def subscribe(self, handler, kinds=None, name=None):
        raise RuntimeError('local1: closed')

    def unsubscribe(self, sub):
        raise AssertionError('nothing to unsubscribe')


class NoDirectSubscribeTest(unittest.TestCase):
    def test_files_use_the_helper(self):
        for rel in FILES:
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                tree = ast.parse(f.read())
            direct = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call)
                      and isinstance(n.func, ast.Attribute) and n.func.attr == 'subscribe']
            used = any(isinstance(n, ast.Name) and n.id == 'subscribe_or_none' for n in ast.walk(tree))
            self.assertEqual(direct, [], rel)
            self.assertTrue(used, rel)


class RightLevelWriterTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(lh, '_THROTTLE', lh.Throttle(60.0))
        p.start()
        self.addCleanup(p.stop)

    def test_writer_with_a_closed_client(self):
        from gui.guiRightLevelEditor import FacadeWriter
        with self.assertLogs('PoPT', 'WARNING') as logs:
            writer = FacadeWriter(ClosedClient(), None, lambda _text: None)
        self.assertIsNone(writer._sub)
        self.assertIn('right_level_editor', logs.output[0])
        writer.close() if hasattr(writer, 'close') else None      # never unsubscribes a missing subscription


class PortGroupTaskerTest(unittest.TestCase):
    def test_tasker_without_subscription(self):
        """ the half built window of before: a tasker run with _sub None and jobs waiting does not raise """
        from gui.portgroup.window import PortGroupWin
        win = PortGroupWin.__new__(PortGroupWin)
        win._sub, win._jobs, win._next = None, {1: ('save', (), None)}, float('inf')
        self.assertIsNotNone(PortGroupWin.tasker(win))


if __name__ == '__main__':
    unittest.main()
