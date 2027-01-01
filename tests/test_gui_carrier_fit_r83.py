import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R83 N3 (KOORD-63): the dialog "carrier protection" (gui/settings/port_settings/carrier_views.py, button "State ..."
beside "Carrier max" on the AX.25 page) fits - 11 languages x 6 themes, 100 % and +10 % fonts, inside 1280x720 (a
desktop bar and the title bar off): nothing cut, no scroll bar. Worst case: MAX_PORTS (10) running ports (names of
10 letters), every one locked with its last trip (release button) and an error line; and the dialog without the
core. Counter-checks: the release button only on a locked port, the state as text. The tightest rest goes to the
log. xvfb."""
import sys
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk

from fit_themes import AWTHEMES, BUILT_IN, THEMES, ready
from settings_fit_base import all_langs
from tests.display_ok import display_ok
from cfg.constant import MAX_PORTS
from fnc.str_fnc import get_strTab

SCREEN = (1280, 720)
BAR = 60


def worst_rows() -> list:
    return [{'id': n, 'name': 'WWWWWWWWWW', 'state': 'locked', 'max_s': 600, 'source': 'gpio', 'trips': 3,
             'pause_s': 59.9, 'last': {'held_s': 600.1, 'age_s': 3599, 'result': 'failed'}} for n in range(MAX_PORTS)]


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestCarrierDialogFits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'Tk not available: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def settle(self, top):
        for _ in range(4):
            top.update_idletasks()
            top.update()

    def dialog(self, lang, rows=None):
        from gui.settings.port_settings.carrier_views import CarrierDialog
        parent = tk.Toplevel(self.root)
        self.addCleanup(parent.destroy)
        dialog = CarrierDialog(parent, lambda key: get_strTab(key, lang), None)
        if rows is not None:
            dialog._loading = False
            dialog.set_rows(rows)
        return dialog

    def test_fits(self):
        from gui.gui_classes import guiCL_fit
        self.assertEqual(THEMES, BUILT_IN + AWTHEMES, 'POPT_FUNK_AWTHEMES_DIR: the six themes')
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        self.assertEqual(ready(style), THEMES)
        old_theme = style.theme_use()
        rest, cut = {}, []

        def note(what, value, where):
            if what not in rest or value < rest[what][0]:
                rest[what] = (value, where)
        try:
            for scale in (1.0, 1.1):
                for theme in THEMES:
                    for name, size in sizes.items():
                        tkfont.nametofont(name).configure(size=size)
                    guiCL_fit.scale_fonts(self.root, scale)
                    style.theme_use(theme)
                    for lang in all_langs():
                        for case in ('worst', 'no core'):
                            where = (scale, theme, lang, case)
                            d = self.dialog(lang, worst_rows() if case == 'worst' else None)
                            if case == 'worst':
                                d._msg.configure(text=get_strTab('cg_refused', lang).format(
                                    'port 23: no carrier protection running') + ' ' + get_strTab('cg_no_core', lang))
                            self.settle(d.top)
                            w, h = d.top.winfo_reqwidth(), d.top.winfo_reqheight()
                            note('width', SCREEN[0] - w, where)
                            note('height', SCREEN[1] - BAR - h, where)
                            d.top.geometry(f'{w}x{h}')
                            self.settle(d.top)
                            cut += [(where, r) for r in guiCL_fit.overflow(d.top)]
                            d.close()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(old_theme)
        print('\nCarrier dialog, tightest rest (px): ' + ', '.join(
            f'{what} {value} {where}' for what, (value, where) in sorted(rest.items())), file=sys.stderr)
        self.assertEqual({what: v for what, (v, _w) in rest.items() if v < 0}, {})
        self.assertEqual(cut[:5], [], f'{len(cut)} cut')

    def buttons(self, d):
        return [w for w in d._list.winfo_children() if isinstance(w, ttk.Button)]

    def test_release_only_on_a_locked_port(self):
        rows = [{'id': 1, 'name': 'DW1', 'state': 'ok', 'max_s': 60, 'source': 'dw', 'trips': 0},
                {'id': 2, 'name': '6P', 'state': 'locked', 'max_s': 60, 'source': '6pack', 'trips': 3},
                {'id': 3, 'name': 'K', 'state': 'no_source', 'max_s': 60, 'source': '', 'trips': 0}]
        d = self.dialog(1, rows)
        self.addCleanup(d.close)
        self.settle(d.top)
        self.assertEqual(len(self.buttons(d)), 1)
        texts = [w.cget('text') for w in d._list.winfo_children() if isinstance(w, ttk.Label)]
        self.assertTrue(any(get_strTab('cg_st_locked', 1).format(trips=3) in t for t in texts), texts)
        self.assertTrue(any(get_strTab('cg_st_no_source', 1) in t for t in texts), texts)
        d.set_rows([dict(rows[1], state='ok')])
        self.assertEqual(self.buttons(d), [])                   # Gegenprobe: released, no button

    def test_without_core(self):
        d = self.dialog(0)
        self.addCleanup(d.close)
        self.settle(d.top)
        self.assertIn(get_strTab('cg_no_core', 0), d._msg.cget('text'))
        self.assertIn('disabled', d._reload.state())
        self.assertFalse(d.top.busy())

    def test_read_without_answer_is_asked_again(self):
        """ R73 NETMAP-LEER: a read of ext.carrier without answer is 'unknown', asked again after the wait of
            gui/guiMain/ask_again; a real answer ends it and shows the ports. Counter-check: once answered, nothing
            more is asked """
        from unittest import mock
        from gui.settings.port_settings import carrier_views as cv
        asked, waits = [], []
        answer = {'ports': [{'id': 1, 'name': 'MD1XXX', 'state': 'locked', 'max_s': 60, 'source': 'dw',
                             'trips': 3, 'pause_s': 0}], 'limits': {}}
        with mock.patch.object(cv.core_link, 'query_async', lambda _w, name, done, **_a: asked.append(done) or 1):
            d = self.dialog(0)
            self.addCleanup(d.close)
            with mock.patch.object(d.top, 'after', lambda ms, fnc: waits.append(ms) or fnc()):
                asked[-1](False, 'timeout', None)
                self.assertEqual((len(asked), waits), (2, [2000]))
                self.assertIn('timeout', d._msg.cget('text'))
                self.assertTrue(d._again.pending)
                asked[-1](True, None, answer)
                self.assertFalse(d._again.pending)
                self.assertEqual(len(asked), 2)
        self.assertEqual([row['id'] for row in d._rows], [1])


if __name__ == '__main__':
    unittest.main()
