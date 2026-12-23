""" Icon bar of the main window (user 22.12., KOORDINATION>GUI-101): less border above and below, the icons keep
their size and are never cut, in every theme. Tk: xvfb-run -a. """
import cli  # noqa: F401  (import order: avoids circular imports)
import inspect
import os
import tkinter as tk
import unittest
from tkinter import font, ttk

from cfg.constant import STYLES_AWTHEMES_PATH
from gui.gui_classes.guiCL_status_icons import StatusFrame
from gui.guiMain.frames import guiMain_AlarmFrame as af


def _themes(root) -> list:
    names = [t for t in ('default', 'clam', 'alt', 'classic') if t in ttk.Style(root).theme_names()]
    if os.path.isdir(STYLES_AWTHEMES_PATH):
        try:
            root.tk.call('lappend', 'auto_path', STYLES_AWTHEMES_PATH)
            root.tk.call('package', 'require', 'awthemes')
            for name in ('awdark', 'awlight'):
                root.tk.call('package', 'require', name)
                names.append(name)
        except tk.TclError:
            pass
    return names


class TestSlimBar(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')

    def tearDown(self):
        self.root.destroy()

    def _bar(self, cfg):
        frame = tk.Frame(self.root)
        frame.pack()
        bar = StatusFrame(frame, status_frame_cfg=cfg)
        self.root.update_idletasks()
        return frame, bar

    def test_icons_not_cut_and_bar_slimmer(self):
        old_cfg = {k: v for k, v in af.STATUS_FRM_CFG.items() if k != 'icon_label_opts'}
        for theme in _themes(self.root):
            ttk.Style(self.root).theme_use(theme)
            frame_old, _ = self._bar(old_cfg)
            frame_new, bar = self._bar(af.STATUS_FRM_CFG)
            for name, icon in bar.icon_tab.items():
                need = font.Font(font=icon.icon.cget('font')).metrics('linespace')
                self.assertGreaterEqual(icon.icon.winfo_reqheight(), need, f'{theme} {name} cut')
            self.assertLess(frame_new.winfo_reqheight(), frame_old.winfo_reqheight(), theme)
            frame_old.destroy()
            frame_new.destroy()

    def test_icon_size_unchanged_and_less_padding(self):
        self.assertEqual(af.STATUS_FRM_CFG['icon_size'], 10)
        self.assertEqual(af.STATUS_FRM_CFG['icon_label_opts'], {'pady': 0, 'bd': 0})
        self.assertIn("new_frame.pack(fill='x', pady=1,", inspect.getsource(af.AlarmIconFrame.__init__))


if __name__ == '__main__':
    unittest.main()
