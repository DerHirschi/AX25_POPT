import cli  # noqa: F401  (import order: avoids circular imports)
"""R83 (GCV-24/25, KOORDINATION>PLAN-AUTOMATION-105 2): the 1-Wire settings page WITH sensors in every state
(found, CRC error, read error, bad value, 85 °C dropped, missing) fits in every GUI language, every theme
(fit_themes.THEMES), with 10 % wider fonts, at 1280x720 and 1536x810. test_gui_settings_pages_fit builds the page
with an empty table, so the state texts were never measured there. Besides the page cuts (guiCL_fit.overflow),
every cell text of the state column is measured against its column width (a Treeview cuts cell text unseen)."""
import tkinter.font as tkfont
from tkinter import ttk

from fit_themes import THEMES
from settings_fit_base import PageFitTest, all_langs

DEVS = ['28-0000000000%02x' % n for n in range(6)]
NOTES = {DEVS[1]: 'crc', DEVS[2]: 'eio', DEVS[3]: 'bad', DEVS[4]: 'power_on'}
PAD = 12            # px of cell padding and separator in a Treeview column


class OneWireFitTest(PageFitTest):
    def setUp(self):
        super().setUp()
        self.cells = []             # (theme, column width, text, text width) of every cut cell
        self.margins = []           # column width - text width of every state cell

    def _prepare(self, page):
        page._readings = {d: ('21.5' if d not in NOTES else None) for d in DEVS[:5]}   # DEVS[5]: not on the bus
        page._notes = dict(NOTES)
        page._sensors = {f'$1wire-{n + 1}': {'device_path': d} for n, d in enumerate(DEVS)}
        page._fill()
        style = ttk.Style(page)
        name = style.lookup('Treeview', 'font') or 'TkDefaultFont'
        try:
            fnt = tkfont.nametofont(name)
        except Exception:                       # noqa: BLE001 - a font description, not a name
            fnt = tkfont.Font(font=name)
        width = int(page._tree.column('state', 'width'))
        for item in page._tree.get_children():
            text = str(page._tree.item(item, 'values')[3])
            need = fnt.measure(text) + PAD
            self.margins.append(width - need)
            if need > width:
                self.cells.append((style.theme_use(), width, text, need))

    def test_fit_all_states_langs_themes_wider_fonts(self):
        self.assertTrue(set(THEMES) >= {'default', 'clam', 'alt', 'classic'})
        from gui.settings.gui1WireSettings import OneWireSettings
        self.assertFitsWiderFonts(OneWireSettings, prepare=self._prepare, langs=all_langs(), themes=list(THEMES))
        self.assertEqual(self.cells, [])
        self.assertTrue(self.margins)
        print(f'\n1-Wire fit: themes {list(THEMES)}, langs {len(all_langs())}, '
              f'state cells {len(self.margins)}, tightest margin {min(self.margins)} px')
