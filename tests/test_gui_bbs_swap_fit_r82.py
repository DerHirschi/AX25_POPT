"""
PRIO 185 SWAP S3 under the fit rule (user 29.12.): the Reject / Hold tab with the button 'SWAP rules ...' and the
dialog 'SWAP rules' (with rules in the list and the longest error in the note) must fit in every language (11) x
every theme (fit_themes) x 1280x720 and 1536x810, +10 % fonts: no cut widget, no scrolling of the main frame. The
smallest rest (px, width / height) is printed for the report. Calls MD<n>xxx. Needs a display (xvfb).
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
ERRORS = ('bbs_err_swap_new_to', 'bbs_err_swap_all', 'bbs_err_swap_pattern', 'bbs_err_swap_nothing',
          'bbs_err_swap_long', 'bbs_err_swap_none')


def _rest(name, theme, size, rest):
    key = (name, f'{size[0]}x{size[1]}', theme)
    old = REST.get(key, rest)
    REST[key] = (min(old[0], rest[0]), min(old[1], rest[1]))


@each_theme
class SwapFit(TestWindow):

    def _open(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        from test_bbs_settings_bs3 import open_settings_main
        root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                   toplevel_manager=SimpleNamespace(settings_win=None),
                                   sysMsg_to_monitor=lambda _m: None)
        return open_settings_main(BBSSettingsMain, root_win, self.bbs)

    def test_fit_all_langs(self):
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes.guiCL_fit import fit_report
        theme = ttk.Style(self.root).theme_use()
        if self.win.winfo_exists():
            self.win.destroy_win()
        rows, seen = [], 0
        with wider_fonts(self.root):
            for lang in all_langs():
                with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                    win = self._open()
                    try:
                        tab = win._tab_list['reject_settings']
                        win._tabControl.select(tab)
                        win.update()
                        mine = (win._tab_title('reject_settings').strip(),)
                        rows += [(lang, 'reject tab', r) for r in fit_report(win, SIZES) if r['tab'].startswith(mine)]
                        btn = tab._swap_btn
                        for w, h in SIZES:
                            win.geometry(f'{w}x{h}')
                            for _ in range(3):
                                win.update()
                            row = btn.master
                            _rest('reject tab', theme, (w, h), (row.winfo_width() - row.winfo_reqwidth(),
                                                                tab.winfo_height() - tab.winfo_reqheight()))
                            self.assertGreaterEqual(btn.winfo_width(), btn.winfo_reqwidth(), (lang, theme, w))
                            seen += 1
                        dlg = tab.open_swap()
                        for key, val in (('from_call', 'MD3ABC.#TST.DEU.EU'), ('to_call', 'MD5XYZ'),
                                         ('via', 'MD4BBS'), ('new_to', 'MD6AAA'), ('new_via', 'MD4BBS.#SAA.DEU.EU')):
                            dlg._vars[key].set(val)
                        dlg.add_rule()
                        longest = max(ERRORS, key=lambda k: len(dlg._tr(k)))
                        dlg._note.set(dlg._tr(longest))
                        dlg.update()
                        rows += [(lang, 'swap dialog', r) for r in fit_report(dlg, SIZES)]
                        for size in SIZES:
                            _rest('swap dialog', theme, size, (size[0] - dlg.winfo_reqwidth(),
                                                               size[1] - dlg.winfo_reqheight()))
                        dlg.close()
                    finally:
                        win.destroy_win()
        self.assertEqual(seen, len(all_langs()) * len(SIZES))
        self.assertEqual(rows, [], '\n'.join(str(r)[-220:] for r in rows))


for _name in [n for n in dir(TestWindow) if n.startswith('test')]:
    setattr(SwapFit, _name, None)
del TestWindow


def tearDownModule():
    if REST:
        print('PRIO 185 SWAP smallest rest px (width, height): ' +
              ', '.join(f'{n} {s} {t}: {v[0]}/{v[1]}' for (n, s, t), v in sorted(REST.items())), file=sys.stderr)


if __name__ == '__main__':
    unittest.main()
