"""R65 GUI-2 (bug hunt 162): the reroute dialog keeps the keyboard - focus on the partner choice when it opens (the
close button without choices), Enter = 'reroute', Enter on a button presses that button, Esc = close. Before,
the focus stayed in the message center and Enter did nothing. Calls MD<n>xxx only; needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

import test_gui_msgcenter_reroute as _rr


class RerouteKeysTest(_rr._Why):
    def _dlg(self, **kw):
        self.writer = _rr.FakeWriter()
        win = self._queue_win(writer=self.writer, **kw)
        dlg = win.open_reroute()
        dlg.focus_force()
        self.pump(win, until=lambda: dlg.focus_get() is not None and str(dlg.focus_get()).startswith(str(dlg)))
        return win, dlg

    def key(self, win, widget, seq):
        widget.focus_force()
        win.update()
        widget.event_generate(seq)
        self.pump(win)

    def test_focus_on_the_partner_choice(self):
        _win, dlg = self._dlg()
        self.assertIs(dlg.focus_get(), dlg._box)

    def test_focus_on_close_without_choices(self):
        _win, dlg = self._dlg(why=dict(_rr.WHY, candidates=[]))
        self.assertIs(dlg.focus_get(), dlg._close_btn)

    def test_return_reroutes_the_chosen_partner(self):
        win, dlg = self._dlg()
        dlg._box.current(1)
        self.key(win, dlg._box, '<Return>')
        self.pump(win, until=lambda: dlg.result is not None)
        self.assertEqual(self.writer.calls, [(9, 'MD6BBS')])

    def test_kp_enter_too_and_no_second_move(self):
        win, dlg = self._dlg()
        self.key(win, dlg._box, '<KP_Enter>')
        self.pump(win, until=lambda: dlg.result is not None)
        self.key(win, dlg._box, '<Return>')                  # done: the button is off, no second move
        self.assertEqual(self.writer.calls, [(9, 'MD4BBS')])

    def test_return_on_close_closes(self):
        win, dlg = self._dlg()
        self.key(win, dlg._close_btn, '<Return>')
        self.assertFalse(dlg.winfo_exists())
        self.assertEqual(self.writer.calls, [])

    def test_return_without_choices_does_nothing(self):
        win, dlg = self._dlg(why=dict(_rr.WHY, candidates=[]))
        self.key(win, dlg, '<Return>')
        self.assertTrue(dlg.winfo_exists())
        self.assertEqual(self.writer.calls, [])

    def test_escape_closes(self):
        win, dlg = self._dlg()
        self.key(win, dlg._box, '<Escape>')
        self.assertFalse(dlg.winfo_exists())


if __name__ == '__main__':
    unittest.main()
