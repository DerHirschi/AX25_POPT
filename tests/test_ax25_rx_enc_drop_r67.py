"""
CORE-114 MUSS (KOORDINATION>CORE-121/123): a heard frame that cannot be encoded again (empty sender, digi) never
reaches the port loop as an error, and a stream of them gives only a handful of log lines: one throttled WARNING
per port, place and cause; ERROR only for our own frames. Calls made up.
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25Error import AX25EncodingERROR
from ax25.ax25_l3 import ax25Digi
from ax25.ax25_ports.ax25Port import AX25Port
from cfg import log_helpers
from tests.test_proto_digi_short_src_tw import DIGI, heard

N = 1000


def fresh_throttle(case):
    p = mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())
    p.start()
    case.addCleanup(p.stop)


def port():
    p = AX25Port.__new__(AX25Port)
    p.port_id, p.portname = 3, 'P3'
    return p


def digi(sent):
    d = ax25Digi.AX25DigiConnection.__new__(ax25Digi.AX25DigiConnection)
    tx = SimpleNamespace(add_frame_to_digiBuff=lambda f: sent.append(f))
    d.__dict__.update(_conf_UI_short_via=False, _digi_call=DIGI, _digi_ssid=0, _tag='T ',
                      _port_handler=SimpleNamespace(port_manager=SimpleNamespace(get_port_by_id=lambda i: tx)))
    d._tx_port_id = lambda ui=False: 0
    d._ui_entry = lambda f: DIGI
    return d


class TestStream(unittest.TestCase):
    def setUp(self):
        fresh_throttle(self)

    def count_lines(self, fn):
        with self.assertLogs(level='DEBUG') as cm:
            logging.getLogger().debug('start')
            for _ in range(N):
                fn()
        return [r for r in cm.records if r.levelno >= logging.INFO]

    def test_ui_digi_stream_few_lines_nothing_sent(self):
        sent = []
        d = digi(sent)
        lines = self.count_lines(lambda: d._UI_digi(heard(b'')))
        self.assertEqual(sent, [])
        self.assertLessEqual(len(lines), 2, [r.getMessage() for r in lines])
        self.assertFalse([r for r in lines if r.levelno >= logging.ERROR])

    def test_port_guard_counts_and_never_raises(self):
        p = port()

        def handler(_f):
            raise AX25EncodingERROR(reason='no call set')
        lines = self.count_lines(lambda: p._rx_guarded(handler, object(), 'rx'))
        self.assertEqual(p.rx_enc_drops, N)
        self.assertLessEqual(len(lines), 2, [r.getMessage() for r in lines])
        self.assertFalse([r for r in lines if r.levelno >= logging.ERROR])

    def test_port_guard_lets_other_errors_through(self):
        """ only the encoding error is the channel's; anything else stays a loop error (D1) """
        def handler(_f):
            raise KeyError('bug')
        with self.assertRaises(KeyError):
            port()._rx_guarded(handler, object(), 'rx')

    def test_reason_is_short_and_constant(self):
        """ the throttle key holds the reason: it must not carry the call (one key per frame otherwise) """
        reasons = set()
        for six in (b'', b''):
            try:
                heard(six).encode_ax25frame()
            except AX25EncodingERROR as ex:
                reasons.add(ex.reason)
        self.assertEqual(reasons, {'no call set'})


if __name__ == '__main__':
    unittest.main()
