"""
R78 MUSS (KOORDINATION>CORE-166, GUI-2>KOORDINATION-259): the secret mark of a query answer comes from the gate that
decided the answer (queries._mark), never from a second decision in the listener. A plain answer must never go out
unmarked - the remote GUI's query cache keeps what secret False marks. Fail-closed: no mark or an error is secret.
Calls MD<n>xxx, addresses RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from core.ui_port import leaks, queries, secret_gate
from core.ui_port.net import api as API
import test_remote_gui_admin_plain_p137 as P


class TestMarkFromTheGate(unittest.TestCase):
    def test_mark(self):
        for gate, want in ((None, False), (secret_gate.STANDING, True), (secret_gate.MASKED, True)):
            marks = {}
            queries._mark(marks, gate)
            self.assertIs(marks['secret'], want, gate)
        queries._mark(None, secret_gate.STANDING)          # no dict: nothing to do

    def test_gate_that_cannot_be_read_is_secret(self):
        class Odd:
            @property
            def secret(self):
                raise RuntimeError('core166')
        marks = {}
        queries._mark(marks, Odd())
        self.assertIs(marks['secret'], True)

    def test_listener_reads_fail_closed(self):
        self.assertIs(API._shown_plain({'secret': False}), False)
        self.assertIs(API._shown_plain({'secret': True}), True)
        for odd in ({}, None, {'secret': None}, 'x'):
            with self.subTest(odd):
                self.assertIs(API._shown_plain(odd), True)        # not set (an error before _mark) or odd: secret


class TestListenerOneDecision(P._ListenerPlain, P._N.LoopbackPlain):
    """ over the real listener (loopback: an admin gets plain answers) """

    def test_step_up_ends_between_the_decisions(self):
        """ the gate said plain; a second look (the step-up window ended in between) would say redacted - the
        answer went out plain, so it is marked secret """
        real = secret_gate.standing
        seen = []

        def standing(rec, origin, role):
            seen.append(origin)
            return real(rec, origin, role) if len(seen) == 1 else None
        c, a = self.admin()
        with mock.patch.object(secret_gate, 'standing', side_effect=standing):
            b = self.answer(c, a)
        self.assertEqual((b['value']['host'], b['secret']), ('mail.example.org', True))
        self.assertEqual(len(seen), 1)                      # decided once

    def test_redacted_answer_may_be_kept(self):
        c, a = self.admin()
        with mock.patch.object(secret_gate, 'standing', return_value=None):
            b = self.answer(c, a)
        self.assertEqual((b['value']['host'], b['secret']), (leaks.REDACTED, False))

    def test_mark_lost_counts_as_secret(self):
        """ an error between the query and the mark (here: _mark itself) never gives an unmarked plain answer """
        c, a = self.admin()
        with mock.patch.object(queries, '_mark', side_effect=lambda marks, gate: None):
            b = self.answer(c, a)
        self.assertEqual((b['value']['host'], b['secret']), ('mail.example.org', True))


if __name__ == '__main__':
    unittest.main()
