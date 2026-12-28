"""A6 (R75, KOORDINATION>GUI-228): the side frame's BBS view, right click on a partner, 'Forward now' sent
bbs.action with action 'now' - bbs.action knows only block and unblock (bbs/bbs_ui_port.ACTIONS), so the core
refused it and nothing started. Now 'now' goes to bbs.fwd_start of that partner over StartWatch (as the forward
queue window), its answer shows as a note in the view for NOTE_S; block and release stay bbs.action.
Tk-free (the side frame by __new__, the view a stand-in; the note itself through the real view needs a display).
Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.bbs_gui import bbs_status_view as view
from gui.bbs_gui import guiBBS_fwd_start as fs
from gui.guiMain.frames import guiMain_TabbedSideFrame as side
from test_gui_bbs_fwd_start_async_r71 import UA, CallAsync

TEXTS = {fs.OK: 'started: {}', fs.FAILED: 'not started: {}', fs.NO_CORE: 'no core'}


class FakeView:
    def __init__(self):
        self.notes = []
        self.later = []

    def set_note(self, text):
        self.notes.append(text)

    def after(self, ms, fnc):
        self.later.append(fnc)


class FakeSub:
    def drain(self):
        pass


def side_frame():
    frame = side.SideTabbedFrame.__new__(side.SideTabbedFrame)
    frame._root_class = 'root'
    frame._bbs_status = FakeView()
    frame._update_bbs_status = mock.Mock()
    frame._getTabStr = lambda key: TEXTS.get(key, key)
    return frame


class FwdNow(unittest.TestCase):
    def setUp(self):
        self.ca = CallAsync()
        for p in (mock.patch(UA + '.client_of', return_value=NS(unsubscribe=lambda _s: None)),
                  mock.patch(UA + '.call_async_try', self.ca),
                  mock.patch(UA + '.core_call_try', side_effect=AssertionError('the old way')),
                  mock.patch.object(fs, 'subscribe_or_none', return_value=FakeSub()),
                  mock.patch.object(side, 'core_call_then')):
            started = p.start()
            self.addCleanup(p.stop)
        self.call_then = started
        self.frame = side_frame()

    def test_now_starts_the_forward_of_that_partner(self):
        self.frame._bbs_action(view.ACT_NOW, 'MD2BBS')
        self.assertEqual(self.ca.sent, [('bbs.fwd_start', {'call': 'MD2BBS'})])
        self.call_then.assert_not_called()                              # no bbs.action 'now' any more
        self.ca.done['MD2BBS'](True, '', None)
        self.frame._bbs_status.later.pop()()                            # the watch's poll in the Tk loop
        self.assertEqual(len(self.frame._bbs_status.notes), 1)
        self.assertIn('MD2BBS', self.frame._bbs_status.notes[0])
        self.assertIn('started', self.frame._bbs_status.notes[0])
        self.frame._update_bbs_status.assert_called_once_with()

    def test_refusal_says_why(self):
        self.frame._bbs_action(view.ACT_NOW, 'MD3BBS')
        self.ca.done['MD3BBS'](False, 'bbs_fwd_start_failed', None)
        self.frame._bbs_status.later.pop()()
        self.assertIn('not started', self.frame._bbs_status.notes[0])

    def test_block_and_release_stay_bbs_action(self):
        for action in (view.ACT_BLOCK, view.ACT_UNBLOCK):
            self.frame._bbs_action(action, 'MD4BBS')
        self.assertEqual([c.args[1] for c in self.call_then.call_args_list], ['bbs.action', 'bbs.action'])
        self.assertEqual([c.kwargs['action'] for c in self.call_then.call_args_list], ['block', 'unblock'])
        self.assertEqual(self.ca.sent, [])

    def test_one_watch_for_the_frame(self):
        self.frame._bbs_action(view.ACT_NOW, 'MD2BBS')
        watch = self.frame._bbs_start_watch
        self.ca.done['MD2BBS'](True, '', None)
        self.frame._bbs_status.later.pop()()
        self.frame._bbs_action(view.ACT_NOW, 'MD5BBS')
        self.assertIs(self.frame._bbs_start_watch, watch)
        self.assertEqual([a['call'] for _n, a in self.ca.sent], ['MD2BBS', 'MD5BBS'])


class Note(unittest.TestCase):
    """ the real view: the note leads for NOTE_S, then goes with the next snapshot """

    def test_note_first_line_then_gone(self):
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        root.withdraw()
        self.addCleanup(root.destroy)
        v = view.BBSStatusView(root)
        t = [500.0]
        v.set_note('started: MD2BBS', clock=lambda: t[0])
        self.assertEqual(v.text.get('1.0', '1.end'), 'started: MD2BBS')
        t[0] += view.NOTE_S + 1
        v.update_snapshot(None, clock=lambda: t[0])
        self.assertNotIn('MD2BBS', v.text.get('1.0', 'end'))


if __name__ == '__main__':
    unittest.main()
