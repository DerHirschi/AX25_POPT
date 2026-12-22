"""
S9 (spec check C, telnet_login.md 2.4/5): "Already connected." (busy), no NODE station (no_node) and a full user DB
(full) are no failed logins. They counted towards max_attempts of the connection: with max_attempts 1 the user
read "Too many failed logins. Bye." instead of "Already connected.".

Example values only: calls MD..., loopback, server port chosen by the OS.
"""
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.telnet_login import LoginMachine, CALL, CLOSED, NO_ATTEMPT_REASONS
from tests.test_telnet_hardening import _ServerCase


def _machine(max_attempts):
    lm = LoginMachine(cfg=dict(max_attempts=max_attempts), needs_password=lambda c: True)
    lm.start(0.0)
    return lm


def _answer(lm, ok, reason, message=''):
    lm.on_line(b'MD2XYZ', 1.0)
    lm.on_line(b'secret-test', 1.0)
    return lm.auth_result(ok, reason, 2.0, message=message)


class TestNoAttempt(unittest.TestCase):
    def test_reasons(self):
        self.assertEqual(set(NO_ATTEMPT_REASONS), {'busy', 'no_node', 'full'})

    def test_each_reason_shows_its_text_and_asks_again(self):
        for reason in NO_ATTEMPT_REASONS:
            with self.subTest(reason=reason):
                lm = _machine(1)
                out = _answer(lm, False, reason, message='Text for the user.')
                self.assertIn(b'Text for the user.', out)
                self.assertNotIn(b'Too many', out)
                self.assertTrue(out.endswith(b'Call: '))
                self.assertEqual((lm.state, lm.attempts), (CALL, 0))
                self.assertEqual(lm.pop_events(), [('login_fail', 'MD2XYZ', reason)])     # still in the access log

    def test_many_busy_answers_never_close(self):
        lm = _machine(3)
        for _ in range(10):
            _answer(lm, False, 'busy', message='Already connected.')
        self.assertEqual((lm.state, lm.attempts), (CALL, 0))

    def test_wrong_password_still_counts(self):
        lm = _machine(3)
        _answer(lm, False, 'busy', message='Already connected.')
        _answer(lm, False, 'bad_pw')
        _answer(lm, False, 'bad_pw')
        self.assertEqual(lm.attempts, 2)
        self.assertIn(b'Too many failed logins', _answer(lm, False, 'bad_pw'))
        self.assertEqual(lm.state, CLOSED)


class TestServerBusyWithOneAttempt(_ServerCase):
    def test_already_connected_with_max_attempts_one(self):
        self.start(max_attempts=1)
        first = self.client()
        first.read_until(b'Call: ')
        first.send(b'MD1CAL\r\n')
        self.assertIsNotNone(first.read_until(b'MD1NOD> '))
        second = self.client()
        second.read_until(b'Call: ')
        second.send(b'MD1CAL\r\n')
        out = second.read_until(b'Call: ', timeout=5)
        self.assertIsNotNone(out)
        self.assertIn(b'Already connected.', out)
        self.assertNotIn(b'Too many', out)
        self.assertFalse(second.closed(0.5))                  # the dialog goes on


if __name__ == '__main__':
    unittest.main()
