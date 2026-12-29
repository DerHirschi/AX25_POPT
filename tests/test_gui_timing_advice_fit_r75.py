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


def _same_call(test, core_link, fake):
    """ KOORDINATION>DIREWOLF-62: a fake of core_link.query takes its arguments as the real one (name positional
        only: the views pass name= as an argument of the query) - else the views' refresh logs a TypeError while
        the test stays green. Returns the patched logger.error of the views, checked empty at the end """
    import inspect
    from gui.settings.port_settings import direwolf_views
    kinds = [p.kind for p in inspect.signature(core_link.query).parameters.values()]
    test.assertEqual([p.kind for p in inspect.signature(fake).parameters.values()], kinds)
    patch = mock.patch.object(direwolf_views.logger, 'error')
    log_error = patch.start()
    test.addCleanup(patch.stop)
    test.addCleanup(lambda: test.assertEqual([str(c)[:200] for c in log_error.call_args_list], []))
    return log_error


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
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        old_theme = style.theme_use()
        real = core_link.query

        def fake(win, name, /, **args):     # positional only as core_link.query: the views pass name=
            return tallest_answer() if name == 'ext.timing_advice' else real(win, name, **args)
        log_error = _same_call(self, core_link, fake)
        cut = []
        try:
            for theme in __import__('fit_themes').ready(style):      # TESTWACHE-174: all 6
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


class AutoDialogFits(_Tk):
    """ the dialog "Automatic..." (P99 (2) step 2) fits into the small room in every language and theme at +10 %;
        OK puts the checked values into the port's settings only, wrong limits keep the dialog open """
    def test_dialog(self):
        import tkinter.font as tkfont
        from tkinter import ttk
        from gui.gui_classes import guiCL_fit
        from gui.settings import core_link
        from gui.settings.port_settings.timing_auto_dialog import TimingAutoDialog
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        old_theme = style.theme_use()
        log = [{'t': 0, 'key': k, 'old': 30000, 'new': 30000, 'undo': False, 'undone': False}
               for k in ('txd', 't1_min', 'maxframe') * 3]

        def fake(win, name, /, **args):     # positional only as core_link.query: the views pass name=
            return log if name == 'ext.timing_auto_log' else None
        log_error = _same_call(self, core_link, fake)
        too_big = []
        try:
            for theme in __import__('fit_themes').ready(style):      # TESTWACHE-174: all 6
                for name, size in sizes.items():
                    tkfont.nametofont(name).configure(size=size)
                guiCL_fit.scale_fonts(self.root, 1.1)
                style.theme_use(theme)
                for lang in sorted(set(LANG_IND.values())):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang), \
                            mock.patch.object(core_link, 'query', fake):
                        top = self.window(*ROOMS[0])
                        tab = self.tab_in(top, 'DIREWOLF')
                        dlg = TimingAutoDialog(top, tab)
                        self.settle(dlg.win)
                        w, h = dlg.win.winfo_reqwidth(), dlg.win.winfo_reqheight()
                        if w > ROOMS[0][0] or h > ROOMS[0][1]:
                            too_big.append((theme, lang, w, h))
                        too_big += [(theme, lang, r) for r in guiCL_fit.overflow(dlg.win)]
                        dlg._vars['txd_min'].set('900')
                        dlg._vars['txd_max'].set('800')
                        self.assertFalse(dlg.ok())                  # lowest > highest: stays open
                        self.assertNotIn('parm_timing_auto_txd_min', {k: v for k, v in tab.port_setting.items()
                                                                       if v != -1})
                        dlg._vars['txd_min'].set('200')
                        dlg._on.set(True)
                        self.assertTrue(dlg.ok())
                        self.assertEqual(tab.port_setting['parm_timing_auto_txd_min'], 200)
                        self.assertIs(tab.port_setting['parm_timing_auto'], True)
                        top.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(old_theme)
        self.assertEqual(too_big, [])



class FakeSignature(unittest.TestCase):
    def test_old_fake_is_caught(self):
        """ Gegenprobe (KOORDINATION>DIREWOLF-62): the fake without '/' (the old one) fails the check, and the
            call of the views (name= as a query argument) really breaks it """
        from gui.settings import core_link

        def old(win, name, **args):
            return None
        with self.assertRaises(TypeError):
            old(None, 'ext.instance', name='dw1')
        with self.assertRaises(AssertionError):
            _same_call(self, core_link, old)


if __name__ == '__main__':
    unittest.main()
