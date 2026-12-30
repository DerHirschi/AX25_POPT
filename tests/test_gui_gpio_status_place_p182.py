import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""P182 (KOORDINATION>GUI-289, user 29.12. F7): where DEV-Direwolf's frame "GPIO status" sits.
* side tab view (side=True, DIREWOLF>GUI-11: fits 425 x 178): a tab of its own, 'GPIO' (side_pages, new at the
  end: the saved codes stay), hidden with the
  module 'auto' like the GPIO settings page; it asks only while shown (the frame's own rule).
* Dire Wolf status page of the port settings: the compact frame did not fit (test_gui_direwolf_fit, 1064x570) -
  as F7 says then, a button 'GPIO status' next to Start/Stop/Restart opens the side tab in the main window.
  A new port without a number has none.
* the main window: open_gpio_status() selects the tab (upper side frame, else the lower one); set_text_tags gives
  the frames the colours of the theme."""
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.guiMain.frames import side_pages as sp
import sys

from fit_themes import each_theme
from test_gui_port_settings_scroll import ROOMS, _Tk


class TestPage(unittest.TestCase):
    def test_new_page_at_the_end(self):
        self.assertEqual(sp.PAGES[-1], 'gpio')
        self.assertEqual(sp.code_of('aprs'), sp.CODE_BASE + 12)                  # old codes unchanged
        self.assertEqual(sp.page_of(sp.code_of('gpio')), 'gpio')
        self.assertEqual(sp.SHORT['gpio'], 'GPIO')
        self.assertIn('gpio', sp.main_row())
        self.assertIsNone(sp.group_of('gpio'))                                   # a tab of its own

    def test_module_and_name(self):
        from gui import gui_modules
        from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        self.assertEqual(gui_modules.OWNER['side']['gpio'], 'auto')
        self.assertEqual(SideTabbedFrame._FULL_KEY['gpio'], 'dw_gs_title')
        self.assertEqual(len(STR_TABLE_DIREWOLF['dw_gs_title']), 11)

    def test_side_frame_builds_the_full_view_and_starts_it(self):
        import inspect
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        src = inspect.getsource(SideTabbedFrame.__init__)
        self.assertIn("self.gpio_status = GpioStatusFrame(nb, gui_ask(self._root_class)", src)
        call = src[src.index('GpioStatusFrame('):src.index("'gpio', self.gpio_status")]
        self.assertNotIn('compact=True', call)
        self.assertIn('side=True', call)                                       # DIREWOLF>GUI-11: fits 425 x 178
        self.assertIn("self._add_page(nb, 'gpio', self.gpio_status)", src)
        self.assertIn('self.gpio_status.start()', src)


class _Side:
    def __init__(self, ok):
        self.ok, self.asked, self.tags = ok, [], 0
        self.gpio_status = NS(set_tags=self._tag)

    def _tag(self):
        self.tags += 1

    def select_page(self, page):
        self.asked.append(page)
        return self.ok


class TestMainWindow(unittest.TestCase):
    def setUp(self):
        try:
            from gui.guiMain.guiMain import PoPT_GUI_Main
        except ImportError as ex:           # aprslib and friends: the test hosts have them
            self.skipTest(f'main window not importable here: {ex}')
        self.cls = PoPT_GUI_Main

    def test_open_upper_else_lower(self):
        up, low = _Side(True), _Side(True)
        self.assertTrue(self.cls.open_gpio_status(NS(tabbed_sideFrame=up, tabbed_sideFrame2=low)))
        self.assertEqual((up.asked, low.asked), (['gpio'], []))
        up, low = _Side(False), _Side(True)                                      # hidden above
        self.assertTrue(self.cls.open_gpio_status(NS(tabbed_sideFrame=up, tabbed_sideFrame2=low)))
        self.assertEqual(low.asked, ['gpio'])
        self.assertFalse(self.cls.open_gpio_status(NS(tabbed_sideFrame=_Side(False), tabbed_sideFrame2=_Side(False))))
        self.assertFalse(self.cls.open_gpio_status(NS()))

    def test_text_tags_reach_both_frames(self):
        up, low = _Side(True), _Side(True)
        frame = NS(set_tags=lambda: None)
        win = NS(qso_frame=frame, monFrame=frame, _pre_txt_frame=frame, dw_monitor=None,
                 tabbed_sideFrame=up, tabbed_sideFrame2=low)
        self.cls.set_text_tags(win)
        self.assertEqual((up.tags, low.tags), (1, 1))


class TestDwPageNoNumber(unittest.TestCase):
    def test_new_port_has_none(self):
        from gui.settings.port_settings.direwolf_views import DirewolfView
        view = DirewolfView.__new__(DirewolfView)
        view._tab = NS(port_setting={'parm_PortNr': -1})
        self.assertIsNone(view._build_gpio(None, 9))
        view._tab = NS(port_setting={})
        self.assertIsNone(view._build_gpio(None, 9))


class TestDwPage(_Tk):
    """ the real Dire Wolf tab of the port settings (the helper of the scroll / fit tests) """
    def _tab(self):
        top = self.window(1064, 570)
        return top, self.tab_in(top, 'DIREWOLF'), self

    def test_button_beside_start_opens_the_side_tab(self):
        top, tab, _helper = self._tab()
        view = tab._dw_view
        btn = view.gpio_btn
        self.assertIsNotNone(btn)
        self.assertIs(btn.master, view._buttons['start'].master)                # the row of Start/Stop/Restart
        self.assertEqual(btn.cget('text'), view._get('dw_gs_title'))
        self.assertFalse(hasattr(view, 'gpio_frame'))                           # no compact frame on this page
        opened = []
        with mock.patch('gui.settings.port_settings.direwolf_views.core_link.owner_of',
                        return_value=NS(open_gpio_status=lambda: opened.append(1))):
            btn.invoke()
        self.assertEqual(opened, [1])
        with mock.patch('gui.settings.port_settings.direwolf_views.core_link.owner_of', return_value=NS()):
            btn.invoke()                                                         # a window without it: nothing
        self.assertEqual(opened, [1])



def _fonts(root):
    import tkinter.font as tkfont
    from gui.gui_classes import guiCL_fit
    fonts = {n: tkfont.Font(root=root, name=n, exists=True) for n in guiCL_fit.NAMED_FONTS}
    return fonts, {n: f.cget('size') for n, f in fonts.items()}


def _scaled(root, fonts, sizes, scale):
    from gui.gui_classes import guiCL_fit
    for name, size in sizes.items():
        fonts[name].configure(size=size)
    guiCL_fit.scale_fonts(root, scale)


@each_theme         # KOORDINATION>GUI-290: default/clam/alt/classic, awdark/awlight on the test hosts
class TestDwButtonFit(_Tk):
    """ GUI-290: the button 'GPIO status' in the row of Start/Stop/Restart - every language, 100 / +10 %, the
        port tab rooms of 1280x720 and 1536x810 (test_gui_port_settings_scroll.ROOMS): not cut, inside the page;
        the tightest rest in px to stderr for the report """
    def test_fit_button_every_language_room_scale(self):
        from tkinter import ttk
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        __import__('fit_themes').ready(ttk.Style(self.root))
        fonts, sizes = _fonts(self.root)
        rests, cut = [], []
        try:
            for scale in (1.0, 1.1):
                _scaled(self.root, fonts, sizes, scale)
                for lang in sorted(set(LANG_IND.values())):
                    for room in ROOMS:
                        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            top = self.window(*room)
                            tab = self.tab_in(top, 'DIREWOLF')
                            btn = tab._dw_view.gpio_btn
                            for _path in guiCL_fit.each_tab(top):
                                self.settle(top)
                                if btn.winfo_ismapped():
                                    break
                            self.assertTrue(btn.winfo_ismapped(), (lang, room))
                            why = f'x{scale} lang {lang} {room[0]}x{room[1]} {btn.cget("text")!r}'
                            rest = top.winfo_rootx() + top.winfo_width() - btn.winfo_rootx() - btn.winfo_width()
                            rests.append((rest, why))
                            if btn.winfo_width() < btn.winfo_reqwidth() or rest < 0:
                                cut.append(why)
                            top.destroy()
        finally:            # each_theme: the next theme starts from the same sizes
            for name, size in sizes.items():
                fonts[name].configure(size=size)
        self.assertEqual(cut, [])
        low = min(rests)
        sys.stderr.write(f'\nFIT P182 DW button: {len(rests)} cases, tightest rest {low[0]} px ({low[1]})\n')


@each_theme
class TestTabRowFit(unittest.TestCase):
    """ GUI-290: the side tab row with 'GPIO' (all tabs on, factory) - the short tab texts are the same in every
        language (side_pages.SHORT); 100 / +10 %, at most 425 px (the side frame at 1280x720; 1536x810 is wider) """
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()         # before each_theme looks for the default root
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(self.root.destroy)

    def test_fit_tab_row_with_gpio(self):
        from tkinter import ttk
        root = self.root
        self.assertIn('gpio', sp.main_row())
        from test_gui_side_pages import side_row_in
        fonts, sizes = _fonts(root)
        bad, paged = [], []
        try:
            for scale in (1.0, 1.1):
                _scaled(root, fonts, sizes, scale)
                holder, nb, cuts, lost = side_row_in(root)
                case = f'x{scale} {ttk.Style(root).theme_use()}'
                if cuts or lost:
                    bad.append((case, cuts, lost))
                if nb.overflowing():
                    paged.append(case)
                holder.destroy()
        finally:            # each_theme runs this once per theme in the same root: no growing fonts
            for name, size in sizes.items():
                fonts[name].configure(size=size)
        # KOORDINATION>GUI-304: GPIO stays a tab of its own; a row wider than 425 px pages (ScrollNotebook)
        self.assertEqual(bad, [])
        sys.stderr.write(f'\nFIT P182 tab row: no cut, every tab reachable; pages in {paged or "none"}\n')


if __name__ == '__main__':
    unittest.main()
