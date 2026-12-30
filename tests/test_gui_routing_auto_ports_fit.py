import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
KOORDINATION>GUI-322 (side find of GUI-321): Routing > Konfiguration > Autorouting with one port was 102 px too wide
at 1280x720 in all languages - the note 'node call is not on this port' stood in the port row. No fit test had
ports (test_gui_routing_fit builds the tab without). Now the note has a row of its own below its port, hidden while
empty. Fit with 1 and 4 ports (every note shown), every page of the tab: 11 languages x themes, 1280x720 and
1536x810, also 10 % wider fonts. Calls MD<n>xxx.
"""
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from tests.display_ok import display_ok
from fit_themes import each_theme  # noqa: E402

PORTS = {1: {0: ('P0', 'KISS')}, 4: {n: (f'P{n}', ('KISS', 'AXIP', 'KISSTCP', 'DW')[n]) for n in range(4)}}


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
@each_theme
class TestFitPorts(unittest.TestCase):
    SIZES = ((1280, 720), (1536, 810))

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def build(self, lang, width, height, ports):
        from gui.routing.tab_config import ConfigTab
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        ttk.Label(top, text='status').pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4))
        areas = ttk.Notebook(top)
        areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        sub = ttk.Notebook(areas)
        areas.add(sub, text='Area')
        window = mock.MagicMock()
        window.own_station_calls = lambda: ['MD1OWN']
        window.popt = None
        window.port_choices.return_value = dict(ports)
        with mock.patch('gui.routing.tab_config.POPT_CFG.get_guiCFG_language', return_value=lang):
            tab = ConfigTab(sub, window)
        sub.add(tab, text='Tab')
        return top, tab

    def misfits(self):
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        rows = []
        for lang in range(len(LANG_IND)):
            for count, ports in PORTS.items():
                for width, height in self.SIZES:
                    top, tab = self.build(lang, width, height, ports)
                    notes = [note for _box, note in tab._auto_modes.values()]
                    self.assertTrue(notes and all(n.cget('text') and n.winfo_manager() for n in notes))
                    for page in tab._nb.tabs():
                        tab._nb.select(page)
                        for _ in range(2):
                            top.update()
                        rows += [(lang, count, width, tab._nb.tab(page, 'text'), r) for r in guiCL_fit.overflow(top)]
                    top.destroy()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestNoteRow(unittest.TestCase):
    """ the note: below its port, hidden while empty """

    def test_note_below_and_hidden_when_empty(self):
        self.root = tk.Tk()
        self.root.withdraw()
        try:
            _top, tab = TestFitPorts.build(self, 1, 1280, 720, PORTS[1])
            box, note = tab._auto_modes[0]
            self.assertEqual(int(note.grid_info()['row']), int(box.grid_info()['row']) + 1)
            with mock.patch('gui.routing.tab_config.get_station_ports', return_value=[0]):
                tab._update_auto_ports()
            self.assertEqual((note.cget('text'), note.winfo_manager()), ('', ''))
            tab._update_auto_ports()
            self.assertEqual(note.winfo_manager(), 'grid')
        finally:
            self.root.destroy()


if __name__ == '__main__':
    unittest.main()
