"""
KOORDINATION>PRP-36: the Telnet BINARY gate (prp_remote.stream_ok, b4a6c3a0) also holds in the PRP TX buffer, so
log stream, batch (remote monitor) and control frames, which write to the buffer directly, cannot pass it - also
when the client switches BINARY off in the middle of a PRP session. A check that keeps failing logs throttled.
"""
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from classes.CLbuffers import ByteArrayBuffer
from prp.prp_const import PRP_OPT_PRP_BATCH, PRP_OPT_21, PRP_ABORT_FRAME
from prp.prp_remote import PRPremote
from prp.prp_tx_buffer import PrpTxBuffer

OPT_LOG = 0x30          # any stream OPT-ID: the buffer does not look at it


def _raw(text: bytes):
    buf = ByteArrayBuffer()
    buf.buffer_write(text)
    return buf


class _Collect(logging.Handler):
    def __init__(self, out):
        logging.Handler.__init__(self, logging.DEBUG)
        self.out = out

    def emit(self, record):
        self.out.append(record)


class _Base(unittest.TestCase):
    def setUp(self):
        self._orig = log_helpers._THROTTLE
        log_helpers._THROTTLE = log_helpers.Throttle()
        self.addCleanup(setattr, log_helpers, '_THROTTLE', self._orig)


class TestTxBufferGate(_Base):

    def test_no_gate_unchanged(self):
        buf = PrpTxBuffer()
        self.assertTrue(buf.write_to_buffer((OPT_LOG, b'\x8d\x81frame'), prio=False))
        self.assertEqual(bytes(buf.get_payload_fm_tx_buffer(256)), b'\x8d\x81frame')

    def test_closed_gate_refuses_every_writer(self):
        buf = PrpTxBuffer()
        buf.gate = lambda: False
        self.assertFalse(buf.write_to_buffer((OPT_LOG, b'stream'), prio=False))           # log stream
        self.assertFalse(buf.write_to_buffer((PRP_OPT_PRP_BATCH, b'batch'), prio=False))  # remote monitor
        self.assertFalse(buf.write_to_buffer((PRP_OPT_21, PRP_ABORT_FRAME), is_abort_frame=True))   # control
        self.assertFalse(buf.insert_to_buffer((OPT_LOG, b'front'), prio=True))
        self.assertFalse(buf.is_tx_buffer)
        self.assertEqual(buf.gate_dropped, len(b'stream') + len(b'batch') + len(PRP_ABORT_FRAME) + len(b'front'))

    def test_closed_gate_only_cli_text_goes_out(self):
        buf = PrpTxBuffer()
        buf.gate = lambda: False
        out = buf.get_payload_fm_tx_buffer(256, raw_buf=_raw(b'hello\r'))
        self.assertEqual(bytes(out), b'hello\r')
        self.assertEqual(bytes(buf.get_payload_fm_tx_buffer(256, raw_buf=_raw(b''))), b'')

    def test_binary_switched_off_mid_session_drops_queued_and_started(self):
        state = {'open': True}
        buf = PrpTxBuffer()
        buf.gate = lambda: state['open']
        buf.write_to_buffer((OPT_LOG, b'S' * 300), prio=False)             # a stream frame over 2 packets
        first = buf.get_payload_fm_tx_buffer(128)
        self.assertEqual(len(first), 128)                                  # started
        buf.write_to_buffer((PRP_OPT_PRP_BATCH, b'B' * 40), prio=False)
        buf.write_to_buffer((7, b'P' * 20), prio=True)
        state['open'] = False                                              # client sends WONT/DONT BINARY
        out = buf.get_payload_fm_tx_buffer(128, raw_buf=_raw(b'text\r'))
        self.assertEqual(bytes(out), b'text\r')                            # no rest of the frame, no queue
        self.assertFalse(buf.is_tx_buffer)
        self.assertGreater(buf.gate_dropped, 0)
        state['open'] = True                                               # BINARY again: new frames pass
        self.assertTrue(buf.write_to_buffer((OPT_LOG, b'new'), prio=False))
        self.assertEqual(bytes(buf.get_payload_fm_tx_buffer(128)), b'new')

    def test_gate_raising_fail_closed_throttled(self):
        buf = PrpTxBuffer()

        def broken():
            raise RuntimeError('x')
        buf.gate = broken
        with self.assertLogs('PoPT', level='WARNING') as logs:
            for _ in range(50):
                self.assertFalse(buf.write_to_buffer((OPT_LOG, b'x'), prio=False))
                buf.get_payload_fm_tx_buffer(64, raw_buf=_raw(b'a'))
        self.assertEqual(len([r for r in logs.output if 'gate check failed' in r]), 1, logs.output)


class TestRemoteWiring(_Base):

    def _remote(self, transparent):
        cfg = {'uid': 'MD1BGA:MD2BGB', 'remote_uid': 'MD2BGB:MD1BGA', 'to_call_str': 'MD2BGB',
               'own_call_str': 'MD1BGA', 'conn_typ': 'ax25_l3'}
        p = PRPremote(MagicMock(), cfg, MagicMock())
        p._connection = SimpleNamespace(own_port=SimpleNamespace(prp_transparent=transparent))
        return p

    def test_buffer_uses_stream_ok(self):
        state = {'binary': False}
        p = self._remote(lambda call: state['binary'])
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(p.prp_tx_buffer.write_to_buffer((OPT_LOG, b'log line'), prio=False))
        state['binary'] = True
        self.assertTrue(p.prp_tx_buffer.write_to_buffer((OPT_LOG, b'log line'), prio=False))

    def test_batch_tx_does_not_pass_closed_gate(self):
        p = self._remote(lambda call: False)
        with self.assertLogs('PoPT', level='WARNING'):
            p.prp_protocol.prp_batch_tx([b'\x8d\x81' + b'm' * 30, b'\x8d\x81' + b'n' * 30], max_frame_len=512)
        self.assertFalse(p.prp_tx_buffer.is_tx_buffer)

    def test_text_session_quiet(self):
        """ FILETRANSFER>PRP-6: the gate runs on every I-frame of a plain Telnet text session; asking it must not
        warn (69af72cd: only a real PRP attempt warns). Python 3.8 has no assertNoLogs: count by hand """
        p = self._remote(lambda call: False)
        seen = []
        handler = _Collect(seen)
        logging.getLogger('PoPT').addHandler(handler)
        self.addCleanup(logging.getLogger('PoPT').removeHandler, handler)
        for _ in range(20):
            out = p.prp_tx_buffer.get_payload_fm_tx_buffer(256, raw_buf=_raw(b'dir\r'))
            self.assertEqual(bytes(out), b'dir\r')
        self.assertEqual([r for r in seen if r.levelno >= logging.WARNING], [])

    def test_held_back_prp_warns_once_throttled(self):
        """ counter check: PRP data the closed gate holds back is a real attempt - one throttled warning """
        p = self._remote(lambda call: False)
        with self.assertLogs('PoPT', level='WARNING') as logs:
            for _ in range(10):
                p.prp_tx_buffer.write_to_buffer((OPT_LOG, b'log line'), prio=False)
        self.assertEqual(len([r for r in logs.output if 'not transparent' in r]), 1, logs.output)
        self.assertEqual(p.prp_tx_buffer.gate_dropped, 10 * len(b'log line'))

    def test_check_raising_throttled_per_uid(self):
        def broken(call):
            raise RuntimeError('x')
        p = self._remote(broken)
        with self.assertLogs('PoPT', level='WARNING') as logs:
            for _ in range(50):
                self.assertFalse(p.stream_ok())
        self.assertEqual(len([r for r in logs.output if 'BINARY check failed' in r]), 1, logs.output)


if __name__ == '__main__':
    unittest.main()
