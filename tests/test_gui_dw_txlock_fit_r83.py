import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R83 N2 (KOORD-63): the dialog "TX lock ..." of the Dire Wolf port settings (gui/settings/port_settings/
txlock_views.py) fits - 11 languages x 6 themes, 100 % and +10 % fonts, inside the screen of 1280x720 (the smaller
of 1280x720 and 1536x810, a desktop bar and the title bar off): nothing cut (overflow, also tab rows), no scroll bar.
The worst case: 16 rules, 20 Dire Wolf ports (names of 4 letters), a one-way rule shown (right of way active) and an
error line; and the dialog without the core (its note). The dialog's buttons work on the form (counter-checks: new,
delete, the right of way greyed with its text). The tightest rest goes to the log. Geometry under xvfb."""
import sys
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk

from fit_themes import AWTHEMES, BUILT_IN, THEMES, ready
from settings_fit_base import all_langs
from tests.display_ok import display_ok
from core.ext_process import tx_lock
from fnc.str_fnc import get_strTab
from gui.settings.port_settings import txlock_model as tm

SCREEN = (1280, 720)
BAR = 60            # px of the screen a desktop bar and the title bar of the window may take


def worst_answer() -> dict:
    ports = [{'id': n, 'name': 'WWWW'} for n in range(20)]
    rules = [tx_lock.new_rule(ports=list(range(n % 12, n % 12 + 8)), events='both', direction='one_way',
                              hold_ms=10000, max_ms=600000) for n in range(tx_lock.RULES_MAX)]
    state = {n: {'rules': 1, 'locked': True, 'by': [(n + 1, 'tx', 1.0, False)], 'waiting': True} for n in range(20)}
    return {'rules': rules, 'ports': ports, 'active': True, 'state': state}


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestTxLockDialogFits(unittest.TestCase):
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

    def dialog(self, lang, answer=None):
        from gui.settings.port_settings.txlock_views import TxLockDialog
        parent = tk.Toplevel(self.root)
        self.addCleanup(parent.destroy)
        dialog = TxLockDialog(parent, lambda key: get_strTab(key, lang), None)
        if answer is not None:
            dialog.set_form(tm.form_of(answer))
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
                            d = self.dialog(lang, worst_answer() if case == 'worst' else None)
                            if case == 'worst':
                                d._sel = 3
                                d._show()
                                d._save()                      # valid, no core: its note
                                d._msg.configure(text=get_strTab('dw_tl_err_num', lang).format(   # longest line
                                    16, '9999999', '1000–600000') + ' ' + get_strTab('dw_tl_no_core', lang))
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
        print('\nTX lock dialog, tightest rest (px): ' + ', '.join(
            f'{what} {value} {where}' for what, (value, where) in sorted(rest.items())), file=sys.stderr)
        self.assertEqual({what: v for what, (v, _w) in rest.items() if v < 0}, {})
        self.assertEqual(cut[:5], [], f'{len(cut)} cut')

    def test_buttons_on_the_form(self):
        d = self.dialog(1, {'rules': [], 'ports': [{'id': 1, 'name': 'DW1'}, {'id': 2, 'name': 'DW2'}],
                            'active': False, 'state': {}})
        self.addCleanup(d.close)
        self.settle(d.top)
        self.assertEqual(d._list.size(), 0)
        self.assertIn(get_strTab('dw_tl_none', 1), d._state.cget('text'))
        self.assertIn('disabled', d._del.state())                 # nothing to delete
        d._add()
        self.assertEqual(d._list.size(), 1)
        rule = d._form['rules'][0]
        self.assertEqual(rule['ports'], [1, 2])
        self.assertIn('disabled', d._first.state())                # mutual: no right of way ...
        self.assertTrue(d._first_note.winfo_manager())             # ... and that as text
        d._direction.set(d._direction.texts['one_way'])
        d._take()
        self.assertNotIn('disabled', d._first.state())
        self.assertFalse(d._first_note.winfo_manager())
        self.assertEqual(tm.rules_of_form(d._form)[0]['direction'], 'one_way')
        d._port_vars[2].set(False)
        d._take()
        self.assertEqual(d._form['rules'][0]['ports'], [1])
        d._save()                                                   # one port: refused before the core
        self.assertIn(get_strTab('dw_tl_err_ports', 1).format(1), d._msg.cget('text'))
        d._remove()
        self.assertEqual(d._list.size(), 0)

    def test_without_core(self):
        d = self.dialog(0)
        self.addCleanup(d.close)
        self.settle(d.top)
        self.assertIn(get_strTab('dw_tl_no_core', 0), d._msg.cget('text'))
        self.assertIn('disabled', d._ok.state())
        self.assertIn('disabled', d._new.state())

    def test_read_without_answer_is_asked_again(self):
        """ R73 NETMAP-LEER: a read of ext.txlock without answer (timeout, refusal) is 'unknown', asked again after
            the wait of gui/guiMain/ask_again; a real answer ends it and fills the form. Counter-check: once
            answered, nothing more is asked """
        from unittest import mock
        from gui.settings.port_settings import txlock_views as tv
        asked, waits = [], []
        with mock.patch.object(tv.core_link, 'query_async', lambda _w, name, done, **_a: asked.append(done) or 1):
            d = self.dialog(0)
            self.addCleanup(d.close)
            with mock.patch.object(d.top, 'after', lambda ms, fnc: waits.append(ms) or fnc()):
                asked[-1](False, 'timeout', None)
                self.assertEqual((len(asked), waits), (2, [2000]))
                self.assertIn('timeout', d._msg.cget('text'))
                self.assertIn('disabled', d._ok.state())
                self.assertTrue(d._again.pending)
                asked[-1](True, None, worst_answer())
                self.assertFalse(d._again.pending)
                self.assertNotIn('disabled', d._ok.state())
                self.assertEqual(len(asked), 2)
        self.assertEqual(len(d._form['rules']), tx_lock.RULES_MAX)


if __name__ == '__main__':
    unittest.main()
