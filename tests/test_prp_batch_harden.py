"""
SECURITY>PRP-38 (hardening review R40), batch frames (OPT 63) before the login:
MUSS-1 bytes without PRP flag / broken inner frames: one throttled line per UID with short hex, jump to the
       next flag (before: 3 WARNING lines with the whole batch as hex per byte).
MUSS-2 a batch inside a batch is dropped (no depth limit before: ~350 levels, RecursionError).
CRC-16/CCITT by table, same values as bit by bit.
Real classes: PRPremote with PRPProtocolHandler (port handler and connection are mocks).
"""
import logging
import random
import time
import unittest
from unittest import mock
from unittest.mock import MagicMock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from fnc.crc_fnc import crc16_ccitt
from prp import prp_rx_budget
from prp.prp_const import PRP_OPT_PRP_BATCH
from prp.prp_remote import PRPremote

OPT_UNKNOWN = 29


def _prp():
    cfg = {'uid': 'MD1HBA:MD2HBB', 'remote_uid': 'MD2HBB:MD1HBA', 'to_call_str': 'MD2HBB',
           'own_call_str': 'MD1HBA', 'conn_typ': 'ax25_l3'}
    return PRPremote(MagicMock(), cfg, MagicMock())


def _batch(p, payload):
    return bytes(p.prp_protocol.encode_frame(PRP_OPT_PRP_BATCH, True, payload, compress=False))


def _crc_bitwise(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc.to_bytes(2, 'little')


class _Base(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()
        prp_rx_budget.GLOBAL_PRE_LOGIN.reset()
        self.p = _prp()
        self.h = self.p.prp_protocol


class TestBatchWithoutFlags(_Base):

    def test_garbage_batch_one_short_line_and_fast(self):
        garbage = b'\x00' * 60000
        with self.assertLogs(level='WARNING') as logs:
            t = time.monotonic()
            self.assertEqual(self.h.decode_and_dispatch(_batch(self.p, garbage)), b'')
            took = time.monotonic() - t
        self.assertEqual(len(logs.output), 1)
        self.assertLess(len(logs.output[0]), 400)            # no 60 KB hex in the log
        self.assertLess(took, 2.0)

    def test_garbage_between_frames_keeps_the_frames(self):
        inner = bytes(self.h.encode_frame(OPT_UNKNOWN, True, b'hello', compress=False))
        seen = []
        real = self.h.decode_and_dispatch

        def spy(frame):
            seen.append(bytes(frame[2:3]))
            return real(frame)
        payload = b'xyz' + inner + b'\x01\x02' + inner
        frame = _batch(self.p, payload)
        with mock.patch.object(self.h, 'decode_and_dispatch', side_effect=spy), self.assertLogs(level='WARNING'):
            real(frame)
        self.assertEqual(len(seen), 2)                        # both inner frames dispatched

    def test_many_broken_inner_frames_log_throttled(self):
        good = bytes(self.h.encode_frame(OPT_UNKNOWN, True, b'abc', compress=False))
        bad = good[:-1] + bytes([good[-1] ^ 1])
        with self.assertLogs(level='WARNING') as logs:
            self.h.decode_and_dispatch(_batch(self.p, bad * 3000))
        batch_lines = [r for r in logs.output if 'PRP-Batch' in r]
        self.assertEqual(len(batch_lines), 1)
        crc_lines = [r for r in logs.output if 'checksum error' in r]
        self.assertLessEqual(len(crc_lines), 1)


class TestNestedBatch(_Base):

    def test_batch_inside_a_batch_is_dropped(self):
        inner = bytes(self.h.encode_frame(OPT_UNKNOWN, True, b'x', compress=False))
        nested = _batch(self.p, _batch(self.p, inner))
        calls = []
        real = self.h._prp_rx_batch

        def spy(payload):
            calls.append(len(payload))
            return real(payload)
        with mock.patch.object(self.h, '_prp_rx_batch', side_effect=spy), \
                self.assertLogs(level='WARNING') as logs:
            self.assertEqual(self.h.decode_and_dispatch(nested), b'')
        self.assertEqual(len(calls), 1)                       # only the outer batch is unpacked
        self.assertTrue(any('batch inside a batch' in r for r in logs.output))

    def test_deep_nesting_no_recursion_error(self):
        data = bytes(self.h.encode_frame(OPT_UNKNOWN, True, b'x', compress=False))
        for _ in range(300):
            nxt = _batch(self.p, data)
            if len(nxt) > 65000:
                break
            data = nxt
        t = time.monotonic()
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.p.prp_rx(data), b'')
        self.assertLess(time.monotonic() - t, 2.0)

    def test_budget_reset_after_dropped_nested_batch(self):
        nested = _batch(self.p, _batch(self.p, b''))
        with self.assertLogs(level='WARNING'):
            self.h.decode_and_dispatch(nested)
        self.assertIsNone(self.h._rx_budget.batch)


class TestCrcTable(unittest.TestCase):

    def test_check_value(self):
        self.assertEqual(crc16_ccitt(b'123456789'), b'\xb1\x29')

    def test_same_as_bitwise(self):
        r = random.Random(38)
        for _ in range(500):
            data = bytes(r.getrandbits(8) for _ in range(r.randint(0, 200)))
            self.assertEqual(crc16_ccitt(data), _crc_bitwise(data))
        self.assertEqual(crc16_ccitt(b''), _crc_bitwise(b''))


if __name__ == '__main__':
    logging.basicConfig()
    unittest.main()
