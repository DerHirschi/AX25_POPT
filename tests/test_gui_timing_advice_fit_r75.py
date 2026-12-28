import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R75 P99 (2): the frame "Timing proposal" on the AX.25 tab of a Dire Wolf port at its widest (one proposal with
"apply" and "+3" behind it) fits without scrolling - every language and theme at +10 %, the small room (settings without
scroll bars, user 22.12.). Geometry under xvfb, a fake answer of ext.timing_advice; "apply" fills the form only.
"""
import unittest
from unittest import mock

from test_gui_port_settings_scroll import _Tk, ROOMS
from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG


def tallest_answer():
    rows = []
    for key, field, cfg in (('txd', 'txd', 'parm_TXD'), ('t1_min', 't1_min', 'parm_T1_min'),
                            ('maxframe', 'maxframe', 'parm_MaxFrame'), ('kiss_txd', None, 'parm_kiss_TXD')):
        rows.append({'key': key, 'field': field, 'cfg_key': cfg, 'current': 30000, 'proposed': 30000,
                     'state': 'propose', 'why': 'adv_why_txd', 'basis': {'n': 99999, 'median': 1, 'p95': 2},
                     'auto': False})
    return {'rows': rows, 'txc': True, 'links': True}


class TimingFrameFits(_Tk):
    def test_tallest_frame_fits(self):
        import tkinter.font as tkfont
        from tkinter import ttk
        from gui.gui_classes import guiCL_fit
        from gui.settings import core_link
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        old_theme = style.theme_use()
        real = core_link.query

        def fake(win, name, **args):
            return tallest_answer() if name == 'ext.timing_advice' else real(win, name, **args)
        cut = []
        try:
            for theme in ('default', 'clam', 'alt', 'classic'):
                for name, size in sizes.items():
                    tkfont.nametofont(name).configure(size=size)
                guiCL_fit.scale_fonts(self.root, 1.1)
                style.theme_use(theme)
                for lang in sorted(set(LANG_IND.values())):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang), \
                            mock.patch.object(core_link, 'query', fake):
                        top = self.window(*ROOMS[0])
                        tab = self.tab_in(top, 'DIREWOLF')
                        view = tab._timing_view
                        view._last = None
                        view._render(tallest_answer())
                        self.settle(top)
                        nb = tab._inner_nb
                        nb.select(tab._inner_pages['pset_grp_ax25'])
                        self.settle(top)
                        cut += [(theme, lang, r) for r in guiCL_fit.overflow(top)]
                        buttons = [w for w in view._lines.winfo_children() if isinstance(w, ttk.Button)]
                        self.assertEqual(len(buttons), 1)       # one line: the first proposal, the rest behind '+3'
                        buttons[0].invoke()
                        self.assertEqual(tab._vars['txd'].get(), '30000')
                        view._render(tallest_answer())          # txd is in the form now: t1_min comes next
                        texts = [str(w.cget('text')) for w in view._lines.winfo_children()]
                        self.assertIn('+2', texts)
                        top.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(old_theme)
        self.maxDiff = None
        worst = {}
        for theme, lang, (where, dx, dy) in cut:
            worst[theme] = max(worst.get(theme, (0, 0, '')), (dy, dx, str(where)[-60:]))
        self.assertEqual(worst, {})


if __name__ == '__main__':
    unittest.main()
