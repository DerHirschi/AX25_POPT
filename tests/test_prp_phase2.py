"""
PRP-Admin Phase 2: Vorrang der normalen CLI (ROADMAP_PRP_ADMIN.md W1/W2).
TX-Reihenfolge: Rest > PRP-Prio > normale CLI > PRP-Stream, Preemption per ABORT,
Stream-Frames ≤ ein Sendefenster, begrenzte Stream-Queue, CLI-ESC-Reihenfolge.
"""
import random
from types import SimpleNamespace
from unittest.mock import Mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.

from classes.CLbuffers import ByteArrayBuffer
from fnc.crc_fnc import crc16_ccitt
from fnc.lzhuf import LZHUF_Comp
from prp.prp_const import (PRP_FLAG, PRP_ABORT_FRAME, PRP_OPT_ESC_CLI, PRP_OPT_PRP_BATCH,
                           PRP_OPT_PRP_ADMIN, PRP_FESC_TFEND, PRP_FESC_TFESC, PRP_FEND, PRP_FESC)
from prp.prp_dec_fnc import pack_6bit_int_and_bool, unpack_6bit_int_and_bool
from prp.prp_tx_buffer import PrpTxBuffer
from prp.prp_rx_processor import PRP_RX_Processor
from prp.prp_protocol_handler import PRPProtocolHandler
from prp.prp_remote import PRPremote

PACLEN = 32


def make_frame(opt_id: int, payload: bytes, tx=True) -> bytes:
    body = bytearray(pack_6bit_int_and_bool(opt_id, flag1=tx, flag2=False))
    body += len(payload).to_bytes(2, 'little')
    body += payload
    return bytes(PRP_FLAG + body + crc16_ccitt(body))


def raw(data: bytes):
    buf = ByteArrayBuffer()
    buf.buffer_write(data)
    return buf


def drain(buf: PrpTxBuffer, raw_buf=None, paclen=PACLEN, max_frames=200):
    """ Alle I-Frame-Payloads, bis nichts mehr zu senden ist """
    out = []
    for _ in range(max_frames):
        p = buf.get_payload_fm_tx_buffer(paclen, raw_buf=raw_buf)
        if not p:
            break
        out.append(bytes(p))
    return out


class _RxRoot:
    def __init__(self):
        self.frames = []
        self.prp_cli_esc = Mock()

    def prp_rx_process(self, frame):
        self.frames.append(bytes(frame))
        return b''


# ======================================================================
# Reihenfolge
# ======================================================================
def test_order_prio_then_cli_then_stream():
    buf = PrpTxBuffer()
    stream = make_frame(3, b's' * 10)
    prio   = make_frame(PRP_OPT_PRP_ADMIN, b'a' * 5)
    buf.write_to_buffer((3, stream))
    buf.write_to_buffer((PRP_OPT_PRP_ADMIN, prio), prio=True)
    out = b''.join(drain(buf, raw(b'CLI'), paclen=256))
    assert out == prio + b'CLI' + stream


def test_cli_never_splits_an_open_prio_frame():
    buf = PrpTxBuffer()
    prio = make_frame(PRP_OPT_ESC_CLI, b'x' * 60)
    buf.write_to_buffer((PRP_OPT_ESC_CLI, prio), prio=True)
    cli_buf = raw(b'hello')
    out = drain(buf, cli_buf)
    assert b''.join(out) == prio + b'hello'


def test_stream_has_lowest_priority_while_cli_waits():
    buf = PrpTxBuffer()
    buf.write_to_buffer((3, make_frame(3, b's' * 100)))
    cli_buf = raw(b'C' * 70)
    out = drain(buf, cli_buf)
    # Die ersten beiden I-Frames sind reine CLI, der Stream startet erst danach
    assert out[0] == b'C' * PACLEN and out[1] == b'C' * PACLEN
    assert b''.join(out).startswith(b'C' * 70)


def test_large_stream_frame_does_not_start_in_partially_filled_iframe():
    buf = PrpTxBuffer()
    stream = make_frame(3, b's' * 100)
    buf.write_to_buffer((3, stream))
    out = drain(buf, raw(b'C' * 10))
    assert out[0] == b'C' * 10                 # kein angefangenes Stream-Frame dahinter
    assert b''.join(out[1:]) == stream


def test_small_stream_frame_fills_leftover_space():
    buf = PrpTxBuffer()
    small = make_frame(3, b's' * 5)           # 14 Byte, passt hinter 10 Byte CLI
    buf.write_to_buffer((3, small))
    out = drain(buf, raw(b'C' * 10))
    assert out == [b'C' * 10 + small]


# ======================================================================
# Preemption
# ======================================================================
def test_preemption_aborts_stream_frame_when_cli_arrives():
    buf = PrpTxBuffer()
    stream = make_frame(PRP_OPT_PRP_BATCH, b's' * 200)
    buf.write_to_buffer((PRP_OPT_PRP_BATCH, stream))
    first = buf.get_payload_fm_tx_buffer(PACLEN)           # Stream-Frame angefangen
    cli_buf = raw(b'urgent')
    second = buf.get_payload_fm_tx_buffer(PACLEN, raw_buf=cli_buf)
    assert second == PRP_ABORT_FRAME + b'urgent'
    assert buf.preempt_count == 1 and buf.preempt_bytes == PACLEN
    assert not buf.is_tx_buffer                            # Monitor-Daten verworfen

    # Empfänger: Teil-Frame verworfen, CLI-Text kommt an
    rx_root = _RxRoot()
    rxp = PRP_RX_Processor(rx_root)
    assert rxp.process(first) == b''
    assert rxp.process(second) == b'urgent'
    assert rx_root.frames == [] and rxp.rest_buffer_len == 0


def test_preemption_by_prio_frame():
    buf = PrpTxBuffer()
    buf.write_to_buffer((3, make_frame(3, b's' * 200)))
    buf.get_payload_fm_tx_buffer(PACLEN)
    admin = make_frame(PRP_OPT_PRP_ADMIN, b'a' * 4)
    buf.write_to_buffer((PRP_OPT_PRP_ADMIN, admin), prio=True)
    nxt = buf.get_payload_fm_tx_buffer(PACLEN)
    assert nxt.startswith(PRP_ABORT_FRAME + admin)


def test_no_preemption_if_only_one_packet_left():
    buf = PrpTxBuffer()
    stream = make_frame(3, b's' * 40)                     # 49 Byte -> Rest 17 nach 1. Paket
    buf.write_to_buffer((3, stream))
    first = buf.get_payload_fm_tx_buffer(PACLEN)
    second = buf.get_payload_fm_tx_buffer(PACLEN, raw_buf=raw(b'cli'))
    assert first + second == stream + b'cli'
    assert buf.preempt_count == 0


def test_no_preemption_of_prio_frames():
    buf = PrpTxBuffer()
    admin = make_frame(PRP_OPT_PRP_ADMIN, b'a' * 200)
    buf.write_to_buffer((PRP_OPT_PRP_ADMIN, admin), prio=True)
    out = drain(buf, raw(b'cli'))
    assert b''.join(out) == admin + b'cli'
    assert buf.preempt_count == 0


def test_requeue_after_preemption():
    buf = PrpTxBuffer()
    buf.requeue_opt_ids.add(28)
    stream = make_frame(28, b'L' * 200)
    buf.write_to_buffer((28, stream))
    buf.get_payload_fm_tx_buffer(PACLEN)
    out = drain(buf, raw(b'cli'))
    assert b''.join(out) == PRP_ABORT_FRAME + b'cli' + stream


def test_end_to_end_stream_survives_interleaved_cli():
    """ Stream + CLI über viele I-Frames: Empfänger bekommt CLI komplett und nur ganze Frames """
    random.seed(7)
    tx = PrpTxBuffer()
    tx.requeue_opt_ids.add(28)
    frames = [make_frame(28, bytes(random.choice(b'abcdef') for _ in range(random.randint(5, 120))))
              for _ in range(10)]
    for f in frames:
        tx.write_to_buffer((28, f))
    cli_buf = ByteArrayBuffer()
    rx_root = _RxRoot()
    rxp = PRP_RX_Processor(rx_root)
    cli_rx = b''
    cli_tx = b''
    for n in range(500):
        if n % 7 == 3 and n < 100:
            chunk = b'line %d\r' % n
            cli_tx += chunk
            cli_buf.buffer_write(chunk)
        p = tx.get_payload_fm_tx_buffer(PACLEN, raw_buf=cli_buf)
        if not p and n > 100:
            break
        cli_rx += rxp.process(bytes(p))
    assert cli_rx == cli_tx
    assert rx_root.frames == frames                        # alle Frames, in Reihenfolge, ganz


# ======================================================================
# Stream-Queue begrenzen / Freigabe
# ======================================================================
def test_stream_queue_is_bounded_and_drops_oldest():
    buf = PrpTxBuffer()
    buf.stream_max_bytes = 100
    frames = [make_frame(3, bytes([65 + i]) * 30) for i in range(5)]   # je 39 Byte
    for f in frames:
        buf.write_to_buffer((3, f))
    st = buf.get_stats()
    assert st['stream_bytes'] <= 100
    assert st['dropped_frames'] == 3
    assert b''.join(drain(buf, paclen=256)) == frames[3] + frames[4]


def test_can_send_stream():
    buf = PrpTxBuffer()
    assert buf.can_send_stream()
    assert not buf.can_send_stream(raw_waiting=True)
    buf.write_to_buffer((PRP_OPT_PRP_ADMIN, b'x'), prio=True)
    assert not buf.can_send_stream()


# ======================================================================
# Batch-Frames ≤ Budget
# ======================================================================
def _split_frames(data: bytes):
    out, i = [], 0
    while i < len(data):
        assert data[i:i + 2] == PRP_FLAG
        ln = int.from_bytes(data[i + 3:i + 5], 'little')
        out.append(data[i:i + 5 + ln + 2])
        i += 5 + ln + 2
    return out


def test_batch_frames_respect_budget_and_roundtrip():
    random.seed(3)
    tx = PrpTxBuffer()
    rxp = PRP_RX_Processor(_RxRoot())
    root = SimpleNamespace(prp_rx_processor=rxp, prp_state_manager=Mock(), prp_tx_buffer=tx,
                           prp_handshake=Mock(), prp_auth=Mock(), prp_cli_esc=Mock(),
                           prp_admin=Mock(), prp_transport=Mock())
    proto = PRPProtocolHandler(root)
    mon = [make_frame(3, b'DE DL1ABC test %d ' % i + bytes(random.randrange(256) for _ in range(20))
                      .replace(PRP_FESC, b'_').replace(PRP_FEND, b'_'), tx=False) for i in range(40)]
    budget = 300
    proto.prp_batch_tx(mon, max_frame_len=budget)
    batches = [f for _, f in tx.get_TEST_payload_fm_tx_buffer()]
    assert len(batches) > 1
    assert all(len(b) <= budget for b in batches)
    inner = []
    for b in batches:
        opt_id, _, compressed = unpack_6bit_int_and_bool(b[2:3])
        assert opt_id == PRP_OPT_PRP_BATCH
        payload = b[5:-2].replace(PRP_FESC_TFEND, PRP_FEND).replace(PRP_FESC_TFESC, PRP_FESC)
        if compressed:
            payload = LZHUF_Comp().decode(payload)
        inner += _split_frames(bytes(payload))
    assert inner == mon


# ======================================================================
# CLI-ESC wahrt die Reihenfolge der CLI-Ausgabe
# ======================================================================
def test_cli_esc_falls_back_to_raw_while_raw_cli_waits():
    remote = PRPremote.__new__(PRPremote)
    remote._connection = SimpleNamespace(tx_buf_rawData=raw(b'pending'))
    remote._handshake = SimpleNamespace(is_completed=True)
    remote._state_manager = SimpleNamespace(own={'cli_esc': True})
    remote._rights = SimpleNamespace(get_prp_cli_esc_always=lambda c: True)
    remote._to_call_str = 'DL1ABC'
    remote._cli_esc = Mock()
    remote._cli_esc.send_cli_data = Mock(return_value=True)
    assert remote.prp_tx_esc_cli(b'compressible ' * 20) is False
    remote._cli_esc.send_cli_data.assert_not_called()
    remote._connection.tx_buf_rawData.buffer_clear()
    assert remote.prp_tx_esc_cli(b'compressible ' * 20) is True


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
