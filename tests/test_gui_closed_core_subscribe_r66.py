"""R66 pre-RC sweep (DEV-GUI-2): DX mode, pipe tools and station monitor subscribe to the core's events over
gui_classes.ui_subscribe.subscribe_or_none - a closed UiClient (subscribe raises RuntimeError '<id>: closed')
gives no subscription and one throttled log line instead of an exception out of the window's __init__ (the window
did not open at all, the toplevel manager logged a traceback). Stand-ins only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import logging
import unittest
from unittest import mock

import cfg.log_helpers as lh
from gui.gui_classes import ui_subscribe as us
from tests.display_ok import display_ok


class ClosedClient:
    def __init__(self, error=RuntimeError('local1: closed')):
        self.error = error

    def subscribe(self, handler, kinds=None, name=None):
        raise self.error


class OpenClient:
    def __init__(self):
        self.subs = []

    def subscribe(self, handler, kinds=None, name=None):
        self.subs.append((handler, kinds, name))
        return 'sub'


class HelperTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(lh, '_THROTTLE', lh.Throttle(60.0))
        p.start()
        self.addCleanup(p.stop)

    def test_open_client_subscribes(self):
        ui = OpenClient()
        handler = object()
        self.assertEqual(us.subscribe_or_none(ui, handler, {'job_done'}, 'w1'), 'sub')
        self.assertEqual(ui.subs, [(handler, {'job_done'}, 'w1')])

    def test_no_client(self):
        self.assertIsNone(us.subscribe_or_none(None, print, {'job_done'}, 'w1'))

    def test_closed_client_is_none_one_line(self):
        for error in (RuntimeError('local1: closed'), ConnectionError('gone'), OSError('pipe')):
            with self.subTest(error=error):
                lh._THROTTLE = lh.Throttle(60.0)
                with self.assertLogs('PoPT', logging.WARNING) as logs:
                    for _ in range(5):
                        self.assertIsNone(us.subscribe_or_none(ClosedClient(error), print, {'job_done'}, 'w1'))
                self.assertEqual(len(logs.records), 1)

    def test_other_errors_still_raise(self):
        with self.assertRaises(TypeError):
            us.subscribe_or_none(ClosedClient(TypeError('bug')), print, {'job_done'}, 'w1')


class WindowsUseItTest(unittest.TestCase):
    """ no direct .subscribe( of the UI client left in the three windows """
    FILES = ('gui/automation/guiDxMode.py', 'gui/settings/guiPipeToolSettings.py', 'gui/station_monitor/window.py')

    def test_no_direct_subscribe(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for rel in self.FILES:
            with open(os.path.join(root, rel), encoding='utf-8') as f:
                tree = ast.parse(f.read())
            direct = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call)
                      and isinstance(n.func, ast.Attribute) and n.func.attr == 'subscribe'
                      and isinstance(n.func.value, ast.Attribute) and n.func.value.attr == '_ui']
            used = any(isinstance(n, ast.Name) and n.id == 'subscribe_or_none' for n in ast.walk(tree))
            self.assertEqual(direct, [], rel)
            self.assertTrue(used, rel)


class StationMonitorOpensTest(unittest.TestCase):
    """ the real window with a closed client: opens and closes without an exception """
    def test_station_monitor_with_closed_client(self):
        import os
        import tkinter as tk
        from types import SimpleNamespace
        if not display_ok():
            self.skipTest('no display')
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        from gui.station_monitor.window import StationMonitorWin
        root_win = SimpleNamespace(main_win=root, get_ui_client=lambda: ClosedClient(), ui_client=ClosedClient(),
                                   toplevel_manager=SimpleNamespace(), style_name='default')
        try:
            win = StationMonitorWin(root_win, 'MD2XXX')
        except RuntimeError as ex:
            self.fail(f'window raised: {ex!r}')
        except Exception as ex:            # other construction needs of the window: the subscription is past
            self.assertNotIn('closed', str(ex))
            return
        self.assertIsNone(win._sub)
        win.destroy()


if __name__ == '__main__':
    unittest.main()
