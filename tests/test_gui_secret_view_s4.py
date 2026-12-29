"""Fern-GUI S4 secret_read, GUI side (doc/protokolle/fern_gui.md 5.1 / 8, SKIZZE_FERN_ADMIN_TRANSPORT 5): a revealed
secret lives in the window's SecretHold only - masked again after HOLD_S, on closing and when the focus leaves the
window, never in repr / str / a log line; MaskedValue shows '***' and "show" over the network only, locally the
value as before. Values invented (no real password, calls MD<n>xxx). Tk part needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import os
import tkinter as tk
import unittest

from gui.gui_classes import secret_view as sv
from tests.display_ok import display_ok

SECRET = 'Zx9-test-only-q7'      # an invented value; it must appear nowhere but in the hold and the label


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class TestHold(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.masked = []
        self.hold = sv.SecretHold(self.clock, hold_s=60, on_mask=self.masked.append)

    def test_shown_until_hold_s_then_masked(self):
        self.hold.put('pw', SECRET)
        self.assertEqual((self.hold.get('pw'), self.hold.shown('pw')), (SECRET, True))
        self.clock.now += 59.9
        self.assertEqual(self.hold.get('pw'), SECRET)
        self.clock.now += 0.2
        self.assertEqual((self.hold.get('pw'), self.hold.shown('pw'), len(self.hold)), ('***', False, 0))
        self.assertEqual(self.masked, [['pw']])

    def test_mask_all_and_forget(self):
        self.hold.put('a', SECRET)
        self.hold.put('b', SECRET)
        self.hold.forget('a')
        self.assertEqual(self.masked, [['a']])
        self.hold.mask_all()
        self.assertEqual(self.masked[-1], ['b'])
        self.assertEqual(len(self.hold), 0)
        self.hold.mask_all()                                         # nothing shown: no callback
        self.assertEqual(len(self.masked), 2)

    def test_never_in_repr_or_str(self):
        self.hold.put('pw', SECRET)
        self.assertNotIn(SECRET, repr(self.hold) + str(self.hold) + f'{self.hold}')

    def test_error_kinds(self):
        self.assertEqual(sv.error_kind('StepUpRequired: password again'), 'step_up')
        self.assertEqual(sv.error_kind('QueryRefused: role'), 'refused')
        self.assertEqual(sv.error_kind('QueryRefused: more than 30 reveals'), 'refused')
        self.assertEqual(sv.error_kind('no connection'), 'failed')
        self.assertEqual(sv.error_kind(None), 'failed')
        self.assertEqual(sv.error_kind('QueryRefused: x: StepUpRequired: quoted'), 'refused')   # the class first


class _Logs(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(self.format(record))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestMaskedValue(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.win = tk.Toplevel(self.root)
        self.clock = Clock()
        self.hold = sv.SecretHold(self.clock)
        self.asked, self.refused = [], []
        self.logs = _Logs()
        logging.getLogger().addHandler(self.logs)
        self.addCleanup(logging.getLogger().removeHandler, self.logs)

    def field(self, remote=True, **kw):
        kw.setdefault('fetch', self.asked.append)
        mv = sv.MaskedValue(self.win, self.hold, 'pw', lambda k: k, remote, value=kw.pop('value', '***'),
                            on_refused=self.refused.append, **kw)
        mv.pack()
        self.hold.on_mask = lambda _keys: mv.refresh()
        self.root.update()
        return mv

    def shown(self, mv) -> str:
        return mv._var.get()

    def test_local_shows_the_value_no_button(self):
        mv = self.field(remote=False, value=SECRET)
        self.assertEqual(self.shown(mv), SECRET)
        self.assertIsNone(mv._btn)
        self.assertFalse(mv.masked)

    def test_remote_masked_show_hide(self):
        mv = self.field()
        self.assertEqual((self.shown(mv), mv._btn.cget('text')), ('***', 'secret_show'))
        mv.toggle()
        mv.toggle()                                                  # one question at a time
        self.assertEqual(len(self.asked), 1)
        self.asked[0](True, '', SECRET)
        self.assertEqual((self.shown(mv), mv._btn.cget('text')), (SECRET, 'secret_hide'))
        mv.toggle()                                                  # hide: no question
        self.assertEqual((self.shown(mv), len(self.asked)), ('***', 1))
        self.assertFalse(any(SECRET in line for line in self.logs.lines))

    def test_below_admin_no_button(self):
        """ R71: may_reveal False (below admin over the network) - masked, no button """
        mv = self.field(may_reveal=False)
        self.assertEqual((self.shown(mv), mv._btn), ('***', None))

    def test_masked_again_after_hold_s(self):
        mv = self.field()
        mv.toggle()
        self.asked[0](True, '', SECRET)
        self.clock.now += sv.HOLD_S + 1
        self.hold.expire()
        self.assertEqual(self.shown(mv), '***')

    def test_refused_says_why_stays_masked(self):
        mv = self.field()
        for error, kind in (('StepUpRequired: again', 'step_up'), ('QueryRefused: limit', 'refused'), ('', 'failed')):
            mv.toggle()
            self.asked[-1](False, error, None)
            self.assertEqual((self.refused[-1], self.shown(mv)), (kind, '***'))

    def test_answer_after_close_dropped(self):
        mv = self.field()
        mv.toggle()
        self.win.destroy()
        self.asked[0](True, '', SECRET)                              # no TclError, nothing held
        self.assertEqual(len(self.hold), 0)

    def test_new_answer_masks_the_old_reveal(self):
        mv = self.field()
        mv.toggle()
        self.asked[0](True, '', SECRET)
        mv.set_value('***')
        self.assertEqual((self.shown(mv), len(self.hold)), ('***', 0))

    def test_bind_mask_close_and_focus(self):
        mv = self.field()
        sv.bind_mask(self.win, self.hold, tick_ms=50)
        mv.toggle()
        self.asked[0](True, '', SECRET)
        other = tk.Toplevel(self.root)
        other.focus_force()
        self.win.event_generate('<FocusOut>')
        self.root.update()
        self.assertEqual((len(self.hold), self.shown(mv)), (0, '***'))
        mv.toggle()
        self.asked[-1](True, '', SECRET)
        self.assertEqual(len(self.hold), 1)
        self.win.destroy()
        self.assertEqual(len(self.hold), 0)


if __name__ == '__main__':
    unittest.main()
