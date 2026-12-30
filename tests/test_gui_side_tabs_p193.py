import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 193 (user 29.12., KOORDINATION>GUI-2-144): in the side frame's main row 'Set' became the gear (tooltip: the full,
translated name 'Einstellungen'), its inner tabs carry their full, translated names ('Kanal | Global') instead of
'Ch | Gl'. The saved tab codes stay. Fit: main row and inner row <= ~425 px in every theme and language, +10 % fonts;
the gear is drawn (a font of the host has U+2699). Needs a display (xvfb).
"""
import shutil
import subprocess
import sys
import tkinter as tk
import unittest
from tkinter import font as tkfont
from tkinter import ttk
from types import SimpleNamespace

from fnc.str_fnc import get_strTab
from gui.guiMain.frames import side_pages as sp
from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame as SideFrame
from tests.test_gui_side_pages import _themes

GEAR = '⚙'
MAX_W = 425


def side(lang):
    """ the methods of the side frame that name the tabs, without building it """
    me = SimpleNamespace(_getTabStr=lambda key: get_strTab(key, lang), _plot_text=None, _pages={}, _sub_nbs={},
                         _FULL_KEY=SideFrame._FULL_KEY, _FULL_TEXT=SideFrame._FULL_TEXT)
    for name in ('_full_text', '_page_full_text', '_add_page'):
        setattr(me, name, getattr(SideFrame, name).__get__(me))
    return me


class TestNames(unittest.TestCase):
    def test_gear_and_full_inner_names(self):
        self.assertEqual(sp.GROUP_SHORT['settings'], GEAR)
        self.assertEqual(sp.FULL_NAME_PAGES, ('kanal', 'global'))
        for lang in range(11):
            me = side(lang)
            self.assertEqual(me._full_text('kanal'), get_strTab('channel', lang))
            self.assertEqual(me._full_text('global'), get_strTab('side_tab_global', lang))
            self.assertNotIn(me._full_text('global'), ('', 'side_tab_global'))

    def test_codes_stay(self):
        """ the saved codes do not depend on the texts: a stored 'kanal' / 'global' page opens as before """
        for page in ('kanal', 'global'):
            self.assertEqual(sp.page_of(sp.code_of(page)), page)


class _Tk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()


class TestTabs(_Tk):
    def test_add_page_full_name_and_tooltip(self):
        for lang in (0, 1, 9):
            me = side(lang)
            nb = ttk.Notebook(self.root)
            me._sub_nbs = {'settings': nb}
            for page in ('kanal', 'global'):
                me._add_page(nb, page, ttk.Frame(nb))
            self.assertEqual([nb.tab(t, 'text') for t in nb.tabs()],
                             [get_strTab('channel', lang), get_strTab('side_tab_global', lang)])
            self.assertEqual(me._page_full_text(nb), get_strTab('settings', lang))      # the gear's tooltip
            nb.destroy()

    def test_rows_fit_425(self):
        """ main row (gear): nothing cut, every tab reachable; the inner row with the longest names fits; every theme
            and language, +10 % fonts """
        base = tkfont.nametofont('TkDefaultFont')
        size = base.cget('size')
        style = ttk.Style(self.root)
        too_wide, widest = {}, 0
        try:
            for theme in _themes(self.root):
                style.theme_use(theme)
                style.configure(sp.TAB_STYLE + '.Tab', padding=sp.TAB_PAD)
                for scale in (1.0, 1.1):
                    base.configure(size=int(round(size * scale)))
                    # KOORDINATION>GUI-304: the main row is a ScrollNotebook that pages when wider than 425 px
                    from test_gui_side_pages import side_row_in
                    holder, _nb, cuts, lost = side_row_in(self.root, MAX_W)
                    if cuts or lost:
                        too_wide[f'{theme} x{scale} main'] = (cuts, lost)
                    holder.destroy()
                    rows = {}
                    for lang in range(11):
                        me = side(lang)
                        rows[f'inner {lang}'] = [me._full_text(p) for p in sp.FULL_NAME_PAGES]
                    for name, texts in rows.items():
                        nb = ttk.Notebook(self.root, style=sp.TAB_STYLE)
                        for text in texts:
                            nb.add(ttk.Frame(nb, width=1, height=1), text=text)
                        self.root.update_idletasks()
                        width = nb.winfo_reqwidth()
                        widest = max(widest, width)
                        if width > MAX_W:
                            too_wide[f'{theme} x{scale} {name}'] = width
                        nb.destroy()
        finally:
            base.configure(size=size)
        self.assertEqual(too_wide, {})
        print(f'\nPRIO 193 side tabs: widest row {widest} px of {MAX_W}', file=sys.stderr)

    def test_gear_is_drawn(self):
        """ a font of the host has U+2699 (else Tk draws a box): fontconfig hosts (Linux, Pi); macOS and Windows
            bring it with their symbol fonts """
        if not shutil.which('fc-list'):
            self.skipTest('no fontconfig (macOS / Windows: system symbol font)')
        out = subprocess.run(['fc-list', ':charset=2699', 'family'], stdout=subprocess.PIPE, timeout=20).stdout
        self.assertTrue(out.strip(), 'no font with U+2699 (gear) installed')
        self.assertGreater(tkfont.nametofont('TkDefaultFont').measure(GEAR), 3)


if __name__ == '__main__':
    unittest.main()
