"""
TESTWACHE>PRP-3: (a) a monitor frame (OPT 0-19) with a broken AX.25 part drops only itself, the rest of the block
(CLI text, later frames) still arrives; (b) CRC errors (normal resync, spec 2.1) write one throttled line, not
5 ERROR lines each.
"""
import logging
import unittest
from unittest import mock
from unittest.mock import MagicMock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from prp import prp_protocol_handler
from prp.prp_remote import PRPremote


def _prp():
    cfg = {'uid': 'MD1TWA:MD2TWB', 'remote_uid': 'MD2TWB:MD1TWA', 'to_call_str': 'MD2TWB',
           'own_call_str': 'MD1TWA', 'conn_typ': 'ax25_l3'}
    return PRPremote(MagicMock(), cfg, MagicMock())


class MonitorGarbageTest(unittest.TestCase):
    def test_broken_ax25_keeps_following_text(self):
        p = _prp()
        frame = bytes(p.prp_protocol.encode_frame(2, True, b'\x12\x00\x00' + b'\x01\x02\x03', compress=False))
        with mock.patch.object(prp_protocol_handler, 'log_throttled') as log:
            self.assertEqual(p.prp_rx(frame + b'after'), b'after')
        self.assertTrue(log.called)


class CrcLogTest(unittest.TestCase):
    def test_crc_error_one_throttled_line(self):
        p = _prp()
        good = bytes(p.prp_protocol.encode_frame(29, True, b'payload', compress=False))
        bad = good[:-1] + bytes([good[-1] ^ 0xFF])
        with mock.patch.object(prp_protocol_handler, 'log_throttled') as log, \
                mock.patch.object(prp_protocol_handler.logger, 'error') as err:
            for _ in range(50):
                p.prp_rx_processor.process(bad)
        self.assertFalse(err.called)
        self.assertEqual(log.call_count, 50)                  # throttling itself is log_throttled's job
        self.assertEqual(log.call_args[0][1], logging.WARNING)


if __name__ == '__main__':
    unittest.main()
