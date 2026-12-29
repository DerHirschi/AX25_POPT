"""
A7 housekeeping, settings part (doc/protokolle/bbs_housekeeping.md 7) under the fit rule of KOORDINATION>BBS-251
(user 29.12.): the part "Housekeeping" of the BBS settings window must fit in every language (11) x every theme
(fit_themes: 4 built-in, awdark/awlight on the test hosts) x 1280x720 and 1536x810, +10 % fonts: no cut widget, no
scrolling - also with the rules box full (50 long rules) and an error line shown. The smallest rest (px, width and
height) of the part is printed for the report. Needs a display (xvfb). Invented values only.
"""
import cli  # noqa: F401  (import order)
import sys
import unittest
from types import SimpleNamespace
from unittest import mock
from tkinter import ttk

from fit_themes import each_theme
from settings_fit_base import all_langs
from test_bbs_settings_bs3 import TestWindow, wider_fonts

SIZES = ((1280, 720), (1536, 810))
REST = {}
TAB = 'hk_settings'


@each_theme
class HousekeepingTabFit(TestWindow):

    def _open(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        from test_bbs_settings_bs3 import open_settings_main
        root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                   toplevel_manager=SimpleNamespace(settings_win=None),
                                   sysMsg_to_monitor=lambda _m: None)
        return open_settings_main(BBSSettingsMain, root_win, self.bbs)

    def test_hk_tab_fit_all_langs(self):
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes.guiCL_fit import fit_report
        from gui.settings.port_settings.common import show_state
        theme = ttk.Style(self.root).theme_use()
        if self.win.winfo_exists():
            self.win.destroy_win()
        rows, seen = [], 0
        rules = '\n'.join(f'subject a long daily report of station MD{n % 9 + 1}ABC {n}' for n in range(50))
        with wider_fonts(self.root):
            for lang in all_langs():
                with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                    win = self._open()
                    try:
                        tab = win._tab_list[TAB]
                        if lang == 0:           # the time of the nightly job is shown (KOORDINATION 29.12.)
                            texts = [w.cget('text') for w in _walk(tab) if isinstance(w, ttk.Label)]
                            self.assertTrue(any(t.endswith(': ' + tab._night_time()) and ':' in tab._night_time()
                                                for t in texts), texts[:6])
                        tab._rules.insert('1.0', rules)
                        win._tabControl.select(tab)
                        show_state(win._msg_label, 'down', tab._get('bbs_err_range').format(99999)) \
                            if hasattr(win, '_msg_label') else None
                        win.update()
                        mine = (win._tab_title(TAB).strip(),)
                        rows += [(lang, r) for r in fit_report(win, SIZES) if r['tab'].startswith(mine)]
                        for w, h in SIZES:
                            win.geometry(f'{w}x{h}')
                            for _ in range(3):
                                win.update()
                            rest = (tab.winfo_width() - tab.winfo_reqwidth(), tab.winfo_height() - tab.winfo_reqheight())
                            key = (f'{w}x{h}', theme)
                            old = REST.get(key, rest)
                            REST[key] = (min(old[0], rest[0]), min(old[1], rest[1]))
                            seen += 1
                    finally:
                        win.destroy_win()
        self.assertEqual(seen, len(all_langs()) * len(SIZES))
        self.assertEqual(rows, [], '\n'.join(str(r)[-200:] for r in rows))


def _walk(w):
    for c in w.winfo_children():
        yield c
        yield from _walk(c)


# only the test above (each_theme would run the inherited ones once per theme on a window built before the theme)
for _name in [n for n in dir(TestWindow) if n.startswith('test')]:
    setattr(HousekeepingTabFit, _name, None)
del TestWindow


def tearDownModule():
    if REST:
        print('A7 housekeeping part, smallest rest px (width, height): ' +
              ', '.join(f'{s} {t}: {v[0]}/{v[1]}' for (s, t), v in sorted(REST.items())), file=sys.stderr)


if __name__ == '__main__':
    unittest.main()
