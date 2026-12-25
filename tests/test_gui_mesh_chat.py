""" Mesh chat window 'mesh_chat' (Tk, under xvfb): open, show, filter, send, close without listener leak. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import tkinter as tk
import unittest
from types import SimpleNamespace

from ax25.ax25_ports.mesh.text_bridge import MeshChatLog
from gui.guiToplevelBase import theme_mismatches
from gui.mesh.chat_model import MeshChatModel
from gui.mesh.guiMeshChat import MeshChatWin
from test_mesh_chat_model import CALL, FakePort, PHONE
from test_mesh_chat_ui_port_r63 import window_client


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class TestMeshChatWin(unittest.TestCase):
    def setUp(self):
        self.tk_root = _tk_root()
        self.log = MeshChatLog()
        self.port = FakePort(3, log=self.log)
        self.ports = {3: self.port}
        self.core, self.ui = window_client(self, self.ports, self.log)    # R63: the window only through meshchat.*
        self.model = MeshChatModel(self.ui)
        self.manager = SimpleNamespace(mesh_chat_win=None)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager, style=None,
                                        get_ui_client=lambda: self.ui)

    def tearDown(self):
        self.tk_root.destroy()

    def text(self, win):
        return win._text.get('1.0', 'end')

    def test_open_show_send_close(self):
        self.log.add(3, 'rx', PHONE, CALL, 'Verlauf', False)
        win = MeshChatWin(self.root_win, model=self.model)
        self.assertIs(self.manager.mesh_chat_win, win)
        self.assertIn(f'{CALL} : Verlauf', self.text(win))
        self.log.add(3, 'rx', PHONE, CALL, 'neu', True)        # listener: no widget access here
        win._poll()
        self.assertIn(f'{CALL} * neu', self.text(win))
        self.assertEqual(str(win._send_btn.cget('state')), 'normal')

        win._entry_var.set('hallo')
        self.assertIn('5', win._size_label.cget('text'))
        win._dest_mode.set('node')
        win._on_dest()
        self.assertEqual(win._dest_var.get(), CALL)
        win._on_send()
        self.assertEqual(win._entry_var.get(), '')
        self.core.ui_jobs.run_fast()                            # the core's next round
        self.assertEqual(self.port.sent[-1], (b'hallo', PHONE))
        win._poll()
        self.assertIn(win._getTabStr('mesh_chat_send_ok'), win._result_label.cget('text'))
        self.assertIn(f'> {CALL} hallo', self.text(win))

        win._direct_var.set(True)
        win._on_filter()
        self.assertNotIn('Verlauf', self.text(win))
        self.assertEqual(theme_mismatches(win), [])
        win.destroy_win()
        self.assertIsNone(self.manager.mesh_chat_win)
        self.assertEqual(self.ui._subs, [])                     # R63: no subscription left
        self.assertNotIn(win._model, [getattr(f, '__self__', None) for f in self.log._listeners])

    def test_listener_in_port_thread_never_touches_the_window(self):
        win = MeshChatWin(self.root_win, model=self.model)
        worker = threading.Thread(target=lambda: self.log.add(3, 'rx', PHONE, CALL, 'fremd', False))
        worker.start()
        worker.join()
        self.assertNotIn('fremd', self.text(win))               # nothing from the port thread
        win._poll()
        self.assertIn('fremd', self.text(win))
        win.destroy_win()

    def test_no_bridge_disables_send(self):
        self.ports.clear()
        self.ports[4] = FakePort(4, bridge=False, log=self.log)
        model = MeshChatModel(self.ui)
        win = MeshChatWin(self.root_win, model=model)
        self.assertEqual(str(win._send_btn.cget('state')), 'disabled')
        win.destroy_win()


if __name__ == '__main__':
    unittest.main()
