"""
PRP frame layer "auf Herz und Nieren" (DEV-Testwache, Protokolltests Gruppe PRP).

Spec: doc/protokolle/prp.md, chapter 2 (frame format), 2.1 (detection on receive), 2.2 (OPT-IDs).
Real classes: PRPremote with PRPProtocolHandler and PRP_RX_Processor (only port handler and connection are mocks).

K  conformance: frame layout, CRC-16/CCITT-FALSE check value, escaping order, F2 only if shorter, ABORT bytes
F  fuzz (fixed seed, tests/proto_helpers.py): random/truncated/too long/damaged frames, any block splitting,
   duplicates, reordering -> no exception out of the RX processor, bounded rest buffer, valid frames found
   exactly once, plain text kept in order
G  limits: LEN 65535 accepted, 65536 refused, a 64 KiB frame in 1-byte blocks, 0x8D at the block end
S  log flooding: damaged frames must not write unbounded ERROR lines
"""
import unittest
from unittest.mock import MagicMock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from fnc.crc_fnc import crc16_ccitt
from prp.prp_const import PRP_ABORT_FRAME, PRP_FLAG
from ax25.ax25Error import AX25DecodingERROR
from prp.prp_remote import PRPremote
from tests.proto_helpers import (FUZZ_CASES, SEED, LogCounter, ThreadGuard, long_fuzz, mutate, rng,
                                 split_random)

OPT_UNKNOWN = 29            # no handler: only a warning, no side effect (spec 2.2 "Unknown OPT-ID")
OPT_ESC_CLI = 62


def _prp():
    cfg = {'uid': 'MD1TWA:MD2TWB', 'remote_uid': 'MD2TWB:MD1TWA', 'to_call_str': 'MD2TWB',
           'own_call_str': 'MD1TWA', 'conn_typ': 'ax25_l3'}
    p = PRPremote(MagicMock(), cfg, MagicMock())
    seen = []
    real = p.prp_rx_process

    def record(frame):
        seen.append(bytes(frame))
        return real(frame)
    p.prp_rx_process = record          # the RX processor calls prp_root.prp_rx_process: real dispatch afterwards
    return p, seen


def _frame(p, opt, payload, tx=True, compress=False):
    return bytes(p.prp_protocol.encode_frame(opt, tx, payload, compress=compress))


def _payload_of(frame: bytes) -> bytes:
    """ unescaped payload of an uncompressed frame """
    return frame[5:-2].replace(b'\x8f\x92', b'\x8d').replace(b'\x8f\x9b', b'\x8f')


class TestPrpFrameConformance(unittest.TestCase):
    """ K: doc/protokolle/prp.md chapter 2 """

    def setUp(self):
        self.p, self.seen = _prp()

    def test_crc_check_value(self):
        # 2: CRC-16/CCITT-FALSE, check value for "123456789" = 0x29B1, low byte first
        self.assertEqual(crc16_ccitt(b'123456789'), b'\xb1\x29')

    def test_layout_flag_opt_len_crc(self):
        f = _frame(self.p, OPT_UNKNOWN, b'hello', tx=True)
        self.assertEqual(f[:2], b'\x8d\x81')
        self.assertEqual(f[2], OPT_UNKNOWN | 0x40)                  # F1 = bit 6, F2 = 0 (not compressed)
        self.assertEqual(int.from_bytes(f[3:5], 'little'), len(f) - 7)
        self.assertEqual(f[-2:], crc16_ccitt(f[2:-2]))              # over OPT + LEN + payload, without flag

    def test_escaping_order_and_rule(self):
        # 2: first 0x8F -> 8F 9B, then 0x8D -> 8F 92; no raw 0x8D in the payload, 0x8F only before 92/9B
        raw = b'\x8f\x8d\x8f\x92\x8d\x9b'
        f = _frame(self.p, OPT_UNKNOWN, raw)
        body = f[5:-2]
        self.assertNotIn(b'\x8d', body)
        self.assertEqual(body, b'\x8f\x9b\x8f\x92\x8f\x9b\x92\x8f\x92\x9b')
        self.assertEqual(_payload_of(f), raw)

    def test_f2_only_if_shorter(self):
        r = rng('f2')
        noise = bytes(r.getrandbits(8) for _ in range(300))
        self.assertFalse(bytes(self.p.prp_protocol.encode_frame(OPT_UNKNOWN, True, noise))[2] & 0x80)
        self.assertTrue(bytes(self.p.prp_protocol.encode_frame(OPT_UNKNOWN, True, b'A' * 300))[2] & 0x80)

    def test_abort_frame_bytes(self):
        # 2: PRP-ABORT = 8D 81 15 00 00 0F 64 (OPT 21, F1 = 0, LEN 0)
        self.assertEqual(bytes(PRP_ABORT_FRAME), b'\x8d\x81\x15\x00\x00\x0f\x64')
        self.assertEqual(_frame(self.p, 21, b'', tx=False), bytes(PRP_ABORT_FRAME))

    def test_text_around_frames_keeps_order(self):
        # 2.1: non-PRP bytes between frames keep their order and go to the CLI
        f1, f2 = _frame(self.p, OPT_UNKNOWN, b'one'), _frame(self.p, OPT_UNKNOWN, b'two')
        out = self.p.prp_rx_processor.process(b'aa' + f1 + b'bb' + f2 + b'cc')
        self.assertEqual(out, b'aabbcc')
        self.assertEqual(self.seen, [f1, f2])

    def test_crc_error_resync_drops_nothing(self):
        # 2.1 step 4: CRC wrong -> the 0x8D is plain text, search continues at the next byte (nothing dropped)
        good = _frame(self.p, OPT_UNKNOWN, b'good')
        bad = _frame(self.p, OPT_UNKNOWN, b'bad!')
        bad = bad[:-1] + bytes([bad[-1] ^ 0x55])
        out = self.p.prp_rx_processor.process(b'one ' + bad + b' two ' + good + b' three')
        self.assertEqual(self.seen[-1:], [good])
        self.assertEqual(out, b'one ' + bad + b' two  three')

    def test_abort_inside_started_frame_drops_it(self):
        # 2.1: PRP-ABORT inside a started frame -> that frame is dropped, the next one still works
        f1, f2 = _frame(self.p, OPT_UNKNOWN, b'X' * 40), _frame(self.p, OPT_UNKNOWN, b'next')
        self.p.prp_rx_processor.process(f1[:20] + bytes(PRP_ABORT_FRAME) + f2)
        self.assertEqual(self.seen, [f2])


class TestPrpFrameLimits(unittest.TestCase):
    """ G: LEN field and buffering limits """

    def setUp(self):
        self.p, self.seen = _prp()

    def test_len_65535_ok_65536_refused(self):
        enc = self.p.prp_protocol.encode_frame
        self.assertIsNotNone(enc(OPT_UNKNOWN, True, b'a' * 65535, compress=False))
        self.assertIsNone(enc(OPT_UNKNOWN, True, b'a' * 65536, compress=False))
        # escaping counts: 32768 x 0x8D become 65536 bytes -> refused
        self.assertIsNone(enc(OPT_UNKNOWN, True, b'\x8d' * 32768, compress=False))

    def test_max_frame_in_small_blocks(self):
        f = _frame(self.p, OPT_UNKNOWN, b'b' * 65535)
        rxp = self.p.prp_rx_processor
        out = b''.join(rxp.process(f[i:i + 509]) for i in range(0, len(f), 509))
        self.assertEqual((out, self.seen, rxp.rest_buffer_len), (b'', [f], 0))

    def test_8d_at_block_end_is_held_back(self):
        f = _frame(self.p, OPT_UNKNOWN, b'z')
        rxp = self.p.prp_rx_processor
        out = rxp.process(b'text\x8d') + rxp.process(f[1:])       # flag split between two blocks
        self.assertEqual((out, self.seen), (b'text', [f]))


class TestPrpFrameFuzz(unittest.TestCase):
    """ F: fixed seed (POPT_PROTO_SEED), case number in every failure message """

    def _run_stream(self, name, cases):
        r = rng(name)
        p, seen = _prp()
        rxp = p.prp_rx_processor
        good = [_frame(p, OPT_UNKNOWN, bytes(r.getrandbits(8) for _ in range(r.randint(0, 300))))
                for _ in range(20)]
        with ThreadGuard(self):
            for case in range(cases):
                frame = r.choice(good)
                kind = r.randrange(4)
                if kind == 0:
                    blob = mutate(r, frame, keep_head=r.choice((0, 2)))
                elif kind == 1:
                    blob = bytes(r.getrandbits(8) for _ in range(r.randint(0, 200)))
                elif kind == 2:                     # random header: any OPT, any LEN
                    blob = PRP_FLAG + bytes(r.getrandbits(8) for _ in range(r.randint(0, 12)))
                else:
                    blob = frame
                for part in split_random(r, blob):
                    try:
                        rxp.process(part)
                    except Exception as ex:          # the processor must catch everything per frame
                        self.fail('seed %d case %d kind %d: %r on %s' % (SEED, case, kind, ex, blob.hex()))
                # bound: one frame at most (header 5 + LEN 65535 + CRC 2) is ever held back
                self.assertLessEqual(rxp.rest_buffer_len, 65542, 'seed %d case %d' % (SEED, case))
        return p, seen, rxp

    def test_random_damage_never_escapes(self):
        self._run_stream('damage', FUZZ_CASES)

    def test_valid_frames_found_once_in_any_split(self):
        r = rng('split')
        for case in range(max(20, FUZZ_CASES // 10)):
            p, seen = _prp()
            frames = [_frame(p, OPT_UNKNOWN, bytes(r.getrandbits(8) for _ in range(r.randint(0, 200))))
                      for _ in range(r.randint(1, 6))]
            texts = [bytes(r.choice(b'abcdefgh \r') for _ in range(r.randint(0, 20))) for _ in frames]
            stream = b''.join(t + f for t, f in zip(texts, frames))
            out = b''.join(p.prp_rx_processor.process(part) for part in split_random(r, stream, 20))
            self.assertEqual(seen, frames, 'seed %d case %d' % (SEED, case))
            self.assertEqual(out, b''.join(texts), 'seed %d case %d' % (SEED, case))

    def test_valid_crc_garbage_payload_every_opt(self):
        # well-formed frames (correct LEN and CRC) with garbage payload for every OPT-ID of the code:
        # each handler must reject or ignore it - nothing may leave the RX processor
        r = rng('opt-garbage')
        opts = list(range(0, 30)) + [40, 62, 63]
        with ThreadGuard(self):
            for case in range(max(2 * len(opts), FUZZ_CASES // 5)):
                p, _seen = _prp()
                opt = opts[case % len(opts)]
                body = bytes(r.getrandbits(8) for _ in range(r.choice((0, 1, 2, 3, 16, 32, r.randint(0, 600)))))
                for tx in (True, False):
                    for comp in (False, True):
                        frame = p.prp_protocol.encode_frame(opt, tx, body, compress=comp)
                        if not frame:
                            continue
                        if comp and not bytes(frame)[2] & 0x80:   # not shorter: also try a forged F2 flag
                            # declared LZHUF size (first 4 payload bytes) kept small here; the unbounded
                            # case is TestPrpLzhufBomb (it would hang this loop)
                            forged = (r.randint(1, 512)).to_bytes(4, 'little') + body
                            frame = bytearray(p.prp_protocol.encode_frame(opt, tx, forged, compress=False))
                            frame[2] |= 0x80
                            frame[-2:] = crc16_ccitt(bytes(frame[2:-2]))
                        try:
                            p.prp_rx_processor.process(bytes(frame) + b'tail')
                        except AX25DecodingERROR:
                            if opt >= 20:
                                raise
                            # known, TestPrpMonitorGarbage (reported): monitor frame with a broken AX.25 part
                        except Exception as ex:
                            self.fail('seed %d case %d OPT %d tx %s F2 %s: %r on %s' % (
                                SEED, case, opt, tx, comp, ex, bytes(frame).hex()))

    def test_duplicates_and_reordering(self):
        # the frame layer has no sequence: duplicated / swapped frames are each delivered once per copy
        r = rng('dup')
        p, seen = _prp()
        fs = [_frame(p, OPT_UNKNOWN, b'%d' % i) for i in range(5)]
        order = [fs[1], fs[0], fs[0], fs[4], fs[2], fs[2], fs[3]]
        for part in split_random(r, b''.join(order), 12):
            p.prp_rx_processor.process(part)
        self.assertEqual(seen, order)

    def test_stream_recovers_after_damage(self):
        # after any damage a clean frame followed by text must come through (no stuck rest buffer)
        p, seen, rxp = self._run_stream('recover', max(50, FUZZ_CASES // 3))
        # a pending incomplete phantom frame may swallow up to its LEN: flush with plain text first
        rxp.process(b'\x00' * 65542)
        seen.clear()
        good = _frame(p, OPT_UNKNOWN, b'clean')
        self.assertEqual(rxp.process(good + b'after'), b'after')
        self.assertEqual(seen, [good])

    @long_fuzz
    def test_long_random_damage(self):
        self._run_stream('long', FUZZ_CASES)


_BOMB = r"""
import sys, time
sys.path.insert(0, %(root)r)
import logging; logging.disable(logging.CRITICAL)
from tests.test_proto_prp_frame import _prp
from fnc.crc_fnc import crc16_ccitt
p, seen = _prp()
# OPT 29, F2 set, payload: LZHUF size header claims %(size)d bytes, followed by 4 bytes of data
frame = bytearray(p.prp_protocol.encode_frame(29, True, (%(size)d).to_bytes(4, 'little') + b'\xaa' * 4,
                                              compress=False))
frame[2] |= 0x80
frame[-2:] = crc16_ccitt(bytes(frame[2:-2]))
t = time.time()
p.prp_rx_processor.process(bytes(frame))
print('%%.2f' %% (time.time() - t))
"""


class TestPrpLzhufBomb(unittest.TestCase):
    """ F/S: a compressed frame whose LZHUF size header lies (decompression bomb). Spec 2: F2 = LZHUF payload.
        Any station that speaks PRP to us can send it before the login; the RX runs in the port thread.
        Expectation: inconsistent data is refused at once (size limit / input exhausted), no CPU or memory burn. """

    def _time(self, size, limit):
        import os
        import subprocess
        import sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        try:
            r = subprocess.run([sys.executable, '-c', _BOMB % {'root': root, 'size': size}], cwd=root,
                               capture_output=True, text=True, timeout=limit)
        except subprocess.TimeoutExpired:
            return None
        return float(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else -1.0

    @unittest.expectedFailure   # TESTWACHE: LZHUF decode trusts the size header (8 byte payload -> 256 KiB loop ~6 s, 1 MiB ~25 s, 2 GiB alloc possible)
    def test_lying_size_header_is_refused_fast(self):
        took = self._time(1 << 18, limit=3)
        self.assertIsNotNone(took, '8-byte payload claiming 256 KiB: still decoding after 3 s (port thread)')
        self.assertLess(took, 1.0)


class TestPrpMonitorGarbage(unittest.TestCase):
    """ F: monitor frame (OPT 0-19) whose AX.25 part is broken. Spec 2.3: 3 byte BCD time + raw AX.25 frame.
        Expectation (spec 2.1, prp_remote prp_rx "a PRP error must never end the port"): the frame is dropped,
        following frames and CLI text of the same block still arrive. """

    @unittest.expectedFailure   # TESTWACHE: AX25DecodingERROR leaves the RX processor, prp_rx drops the whole block
    def test_broken_ax25_in_monitor_frame_keeps_following_text(self):
        p, _seen = _prp()
        f = _frame(p, 2, b'\x12\x00\x00' + b'\x01\x02\x03')     # port 2, time 12:00:00, 3 bytes "AX.25"
        self.assertEqual(p.prp_rx(f + b'after'), b'after')


class TestPrpFrameLogFlood(unittest.TestCase):
    """ S: damaged frames (bad CRC) must not flood the log """

    @unittest.expectedFailure   # TESTWACHE>PLAN-PROTOKOLL / DEV-PRP: 5 unthrottled ERROR lines per CRC error
    def test_crc_errors_logged_throttled(self):
        p, _seen = _prp()
        good = _frame(p, OPT_UNKNOWN, b'payload')
        bad = good[:-1] + bytes([good[-1] ^ 0xFF])
        with LogCounter('PoPT') as log:
            for _ in range(200):
                p.prp_rx_processor.process(bad)
        self.assertLessEqual(log.count, 20, '%d ERROR lines for 200 damaged frames' % log.count)


if __name__ == '__main__':
    unittest.main()
