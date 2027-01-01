"""VOLLLAUF R83a (KOORDINATION>GUI-2-184, NETMAP-LEER R73: a query without an answer is 'unknown', asked again):
gui/UserDB/userdb_known.py (P149) took a timeout of userdb.stations as 'not in the user DB' for 20 s, and
gui/guiMain/pre_share.py (A12) never asked pre.get again after a timeout - the shared pre-write text stayed old
until the user changed channel. Now both ask again with gui/guiMain/ask_again (the wait growing 2 s .. 30 s); a
refusal that stays (role, local only; the channel rule) is not asked again, and a remote login without
userdb.stations (operator / viewer, GCV-31) never asks. Counter-check on the head: 4 red. Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.UserDB import userdb_known as uk
import test_gui_pre_share_a12 as P
import test_gui_userdb_known_p149_r83 as K


class TestUserDbKnown(K.Base):
    def answer_timeout(self):
        while self.core.waiting:
            done, _calls = self.core.waiting.pop(0)
            done(False, 'timeout', None)

    def test_timeout_asked_again_once_due_old_answer_stays(self):
        self.known(K.KNOWN)
        self.core.answer()
        self.t[0] += uk.MAX_AGE_S + 1
        self.assertTrue(self.known(K.KNOWN))
        self.answer_timeout()                               # the new ask came back without an answer
        self.assertTrue(self.known(K.KNOWN))                # the older answer stays, nothing 'not known'
        self.assertEqual(len(self.core.asked), 2)           # not asked again at once
        self.t[0] += 2.5
        self.known(K.KNOWN)
        self.assertEqual(len(self.core.asked), 3)           # once the wait is over
        self.core.answer()
        self.assertTrue(self.known(K.KNOWN))

    def test_lasting_refusal_not_asked_again(self):
        self.known(K.KNOWN)
        while self.core.waiting:
            done, _calls = self.core.waiting.pop(0)
            done(False, "userdb.stations: only from the local user interface", None)
        self.t[0] += 5
        self.assertFalse(self.known(K.KNOWN))
        self.assertEqual(len(self.core.asked), 1)

    def test_remote_login_without_the_query_never_asks(self):
        from gui.guiMain import ui_access
        with mock.patch.object(ui_access, '_MAIN_CLIENT', [NS(query_names=frozenset({'channels'}))]):
            self.assertFalse(self.known(K.KNOWN))
        self.assertEqual(self.core.asked, [])


class TestPreGetAgain(P._Base):
    def test_timeout_asked_again_at_the_tick_once_due(self):
        self.share._first = False             # the first fill is done
        self.share.show(1)
        self.assertEqual(self.core.gets, [1])
        self.core.held.clear()
        self.share._came(1, False, 'timeout', None)         # no answer
        self.later(0.5)
        self.assertEqual(self.core.gets, [1])               # waits
        self.later(2.0)
        self.assertEqual(self.core.gets, [1, 1])            # asked again
        self.core.texts[1] = {'text': 'hallo', 'sent': 0, 'rev': 3, 'by': 'net-2'}
        self.core.held.clear()
        self.share._getting.discard(1)
        self.share._came(1, True, '', dict(self.core.texts[1]))
        self.assertEqual(self.gui.applied[-1], (1, 'hallo', 0))
        self.assertNotIn(1, self.share._get_again)

    def test_refusal_for_the_session_not_asked_again(self):
        self.share._first = False             # the first fill is done
        self.share.show(2)
        self.core.held.clear()
        self.share._came(2, False, 'pre.get: channel not readable', None)
        self.later(60)
        self.assertEqual(self.core.gets, [2])
        self.assertIn(2, self.share.closed)


if __name__ == '__main__':
    unittest.main()
