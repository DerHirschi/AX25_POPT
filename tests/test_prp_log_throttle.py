"""
LOGS>PRP-7: warnings a foreign station can trigger again and again (login refused, bad handshake identity)
are throttled per uid like the CRC error: 50 events of one uid -> 1 WARNING, a second uid gets its own line,
after the interval one line with the count of the suppressed ones.
"""
import logging
import unittest
from unittest.mock import MagicMock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from prp.prp_remote import PRPremote


def _prp(a='MD1SLA', b='MD2SLB'):
    cfg = {'uid': f'{a}:{b}', 'remote_uid': f'{b}:{a}', 'to_call_str': b, 'own_call_str': a, 'conn_typ': 'ax25_l3'}
    return PRPremote(MagicMock(), cfg, MagicMock())


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class _Base(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self._orig = log_helpers._THROTTLE
        log_helpers._THROTTLE = log_helpers.Throttle(clock=self.clock)
        self.addCleanup(setattr, log_helpers, '_THROTTLE', self._orig)

    def _warnings(self, fn, text):
        with self.assertLogs(level='WARNING') as logs:
            logging.getLogger().warning('marker')        # assertLogs needs one line in any case
            fn()
        return [r for r in logs.output if text in r]


class TestLoginRefusedThrottled(_Base):
    TEXT = 'login request refused'

    def _refuse(self, p, n):
        for _ in range(n):
            p._prp_auth._send_challenge()

    def test_fifty_refusals_one_warning(self):
        p = _prp()
        self.assertFalse(p.is_handshake)                 # refusal reason 'no handshake'
        lines = self._warnings(lambda: self._refuse(p, 50), self.TEXT)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('no handshake', lines[0])

    def test_second_uid_own_line(self):
        p1, p2 = _prp(), _prp('MD3SLC', 'MD4SLD')
        lines = self._warnings(lambda: (self._refuse(p1, 20), self._refuse(p2, 20)), self.TEXT)
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(any(p2.uid in ln for ln in lines))

    def test_after_interval_count_of_suppressed(self):
        p = _prp()
        self._warnings(lambda: self._refuse(p, 10), self.TEXT)
        self.clock.now += log_helpers.THROTTLE_SEC + 1
        lines = self._warnings(lambda: self._refuse(p, 1), self.TEXT)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('+9 suppressed', lines[0])


class TestHandshakeIdentityThrottled(_Base):

    def test_invalid_identity_short_and_long(self):
        p = _prp()
        hs = p.prp_handshake

        def bad():
            for _ in range(25):
                hs._handle_short_format(b'no identity at all')
                hs._handle_long_format(b'no identity at all\x00')
        lines = self._warnings(bad, 'invalid identity')
        self.assertEqual(len(lines), 1, lines)

    def test_not_ascii(self):
        p = _prp()
        hs = p.prp_handshake

        def bad():
            for _ in range(25):
                hs._handle_short_format(b'\xff\xfe')
                hs._handle_long_format(b'\xff\xfe\x00')
        lines = self._warnings(bad, 'not ASCII')
        self.assertEqual(len(lines), 1, lines)

    def test_second_uid_own_line(self):
        p1, p2 = _prp(), _prp('MD3SLC', 'MD4SLD')
        lines = self._warnings(lambda: [p.prp_handshake._handle_short_format(b'bad') for p in (p1, p2, p1, p2)],
                               'invalid identity')
        self.assertEqual(len(lines), 2, lines)


if __name__ == '__main__':
    unittest.main()
