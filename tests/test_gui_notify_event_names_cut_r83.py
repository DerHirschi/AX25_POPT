import cli  # noqa: F401  (import order)
"""
R83 fit (KOORDINATION, GUI-2): the events table of Settings > Notifications was 8-32 px too wide at 1280 with +10 %
fonts in it/ru/ua/esp on pi2 (11-15 px on ws2 before: the two event columns side by side). An event name wider than
EVENT_CHARS average characters is now cut with … and its tooltip starts with the whole name (then the help text);
a name that fits stays whole with its help tooltip as before. The width itself: test_gui_notify_settings_fit_langs_b7.
"""
import unittest
from unittest.mock import patch

from gui.settings import notify_model as nm
from test_gui_notify_settings_fit import ROOMS, TestNotifyFits


class EventNamesCut(TestNotifyFits):
    test_every_inner_tab_fits = None
    test_fits_with_ten_percent_wider_fonts = None
    test_inner_tabs = None
    test_hints_are_info_icons = None

    def _labels(self, tab, lang):
        names = {nm.category_label(c, lang): c for c in nm.categories()}
        tips = {id(t._widget): t._text for t in tab._tooltips}
        out = []
        page = tab._inner_pages['notify.events']
        for frame in page.winfo_children():
            for w in frame.winfo_children():
                if w.winfo_class() == 'TLabel' and id(w) in tips:
                    out.append((str(w.cget('text')), tips[id(w)], names))
        return out

    def test_long_names_cut_with_the_whole_name_in_the_tooltip(self):
        self.top.destroy()
        cut = 0
        for lang in range(11):
            with patch.object(self.cfg, 'get_guiCFG_language', return_value=lang):
                top, tab = self.rebuild(*ROOMS[0])
                try:
                    for shown, tip, names in self._labels(tab, lang):
                        if shown in names:
                            continue                     # whole: as before
                        if not shown.endswith('…'):
                            continue                     # a row label (enabled / details), not an event
                        cut += 1
                        whole = next(n for n in names if n.startswith(shown[:-1].rstrip()))
                        self.assertTrue(tip.startswith(whole), (lang, shown, tip))
                        self.assertIn(nm.category_help(names[whole], lang) or '', tip)
                finally:
                    top.destroy()
        self.top, self.tab = self.rebuild(*ROOMS[0])
        self.assertGreater(cut, 0, 'no event name was cut - the … path is not tested')


del TestNotifyFits

if __name__ == '__main__':
    unittest.main()
