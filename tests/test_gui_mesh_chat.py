""" Mesh chat window 'mesh_chat' (Tk, under xvfb): open, show, filter, send, close without listener leak. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace

from ax25.ax25_ports.mesh.chat_model import MeshChatModel
from ax25.ax25_ports.mesh.text_bridge import MeshChatLog
from gui.guiToplevelBase import theme_mismatches
from gui.mesh.guiMeshChat import MeshChatWin
from test_mesh_chat_model import CALL, FakePort, Handler, PHONE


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
        self.model = MeshChatModel(Handler({3: self.port}), chat_log=self.log)
        self.manager = SimpleNamespace(mesh_chat_win=None)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager, style=None,
                                        get_PH_mainGUI=lambda: None)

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
        self.assertEqual(self.port.sent[-1], (b'hallo', PHONE))
        self.assertEqual(win._entry_var.get(), '')
        win._poll()
        self.assertIn(f'> {CALL} hallo', self.text(win))

        win._direct_var.set(True)
        win._on_filter()
        self.assertNotIn('Verlauf', self.text(win))
        self.assertEqual(theme_mismatches(win), [])
        win.destroy_win()
        self.assertIsNone(self.manager.mesh_chat_win)
        self.assertEqual(self.log._listeners, [])

    def test_no_bridge_disables_send(self):
        port = FakePort(4, bridge=False, log=self.log)
        model = MeshChatModel(Handler({4: port}), chat_log=self.log)
        win = MeshChatWin(self.root_win, model=model)
        self.assertEqual(str(win._send_btn.cget('state')), 'disabled')
        win.destroy_win()


if __name__ == '__main__':
    unittest.main()
