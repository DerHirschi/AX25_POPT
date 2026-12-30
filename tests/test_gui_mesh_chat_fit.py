""" Mesh chat window without cut widgets in every built-in theme and GUI language, normal and with 10 % wider
fonts, at its start size (GUI-2>MESHTASTIC-1: the top row was 65 px too wide in classic/clam). The longest
state texts are shown. Invented calls only. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch

from ax25.ax25_ports.mesh.text_bridge import MeshChatLog
from cfg.constant import LANG_IND
from gui.mesh.chat_model import MeshChatModel
from test_mesh_chat_model import FakePort
from test_mesh_chat_ui_port_r63 import window_client

LANG = 'gui.guiToplevelBase.POPT_CFG.get_guiCFG_language'
from fit_themes import THEMES  # noqa: E402  built in + awdark/awlight where the host has awthemes (GUI-2-101)
from tests.display_ok import display_ok
STATES = ('mesh_chat_no_ports', 'mesh_chat_bridge_off', 'mesh_chat_disconnected')


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestMeshChatFits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        cls.style = ttk.Style(cls.root)
        __import__('fit_themes').ready(cls.style)          # GUI-2-101: awdark/awlight loaded
        cls.theme = cls.style.theme_use()

    @classmethod
    def tearDownClass(cls):
        cls.style.theme_use(cls.theme)
        cls.root.destroy()

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        from gui.mesh.guiMeshChat import MeshChatWin
        log = MeshChatLog()
        _core, ui = window_client(self, {3: FakePort(3, log=log)}, log)        # R63: through meshchat.*
        model = MeshChatModel(ui)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(mesh_chat_win=None),
                                   style=None, get_ui_client=lambda: ui)
        rows = []
        for theme in THEMES:
            self.style.theme_use(theme)
            for lang in range(len(LANG_IND)):
                with patch(LANG, return_value=lang):
                    win = MeshChatWin(root_win, model=model)
                    try:
                        for key in STATES:
                            win._state_label.configure(text='● ' + win._getTabStr(key))
                            for _ in range(3):
                                win.update()
                            rows += [(theme, lang, key, r) for r in guiCL_fit.overflow(win)]
                    finally:
                        win.destroy_win()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
