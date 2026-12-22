"""
DEV-FileTransfer S3 (F3.1-F3.4, PLAN_DATEI Anhang A2): YAPP state tables after the spec, Tc, CN/CA,
NR with reason, TX text, YappC (RT, 8-bit checksum), extended header (DOS date), resume (RE, -256 bytes,
common store), window up to MaxFrame.
"""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_ft import ft_rx_guard as guard
from ax25.ax25_ft import ft_yapp
from ax25.ax25_ft.ft_bin import dos_ftime_encode, dos_ftime_decode
from ax25.ax25_ft.ft_yapp import (YappParser, enc_hd, enc_dt, enc_nr, enc_re, enc_cn, parse_hd, parse_re,
                                  checksum, SI, EF, ET, RESUME_BACK)
from ft_loopback import FtLoopback, ft_env, yapp_frame

DATA = bytes((i * 7 + 3) & 0xFF for i in range(3000))
DATE = 0x52A4_6C33          # 2021-05-04 13:33:38 (DOS ftime)
RR, RF, RT, AF, AT, CA = b'\x06\x01', b'\x06\x02', b'\x06\x06', b'\x06\x03', b'\x06\x04', b'\x06\x05'


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TestCodec(unittest.TestCase):
    def test_header_roundtrip(self):
        pkt = enc_hd('a.bin', 1234, DATE)
        self.assertEqual(pkt[:2], b'\x01' + bytes([len(pkt) - 2]))
        self.assertEqual(pkt[2:], b'a.bin\x001234\x0052A46C33\x00')
        self.assertEqual(parse_hd(pkt[2:]), (b'a.bin', 1234, DATE, True))
        self.assertEqual(parse_hd(b'x\x0012\x00'), (b'x', 12, None, False))
        self.assertEqual(parse_hd(b'x\x00'), (b'x', None, None, False))
        self.assertEqual(parse_hd(b'x\x0012\x00zz\x00'), (b'x', 12, None, True))

    def test_resume_packet(self):
        self.assertEqual(enc_re(744, yappc=True), b'\x15\x08R\x00744\x00C\x00')
        self.assertEqual(parse_re(b'R\x00744\x00C\x00'), (744, True))
        self.assertEqual(parse_re(b'R\x00744\x00'), (744, False))
        self.assertEqual(parse_re(b'R\x00x\x00'), (None, False))

    def test_nr_reason_never_reads_as_resume(self):
        self.assertEqual(enc_nr('Refused'), b'\x15\x08 Refused')
        p = YappParser()
        p.feed(enc_nr('Refused'))
        self.assertEqual(p.packets(), [('NR', b' Refused')])

    def test_parser_stream(self):
        p = YappParser()
        stream = SI + RR + enc_hd('f', 3) + enc_dt(b'abc') + enc_dt(bytes(256)) + EF + ET + enc_cn('x') \
            + b'\x10\x02hi' + b'\x99\x99'
        got = []
        for i in range(0, len(stream), 5):          # any frame cut
            p.feed(stream[i:i + 5])
            got += p.packets()
        codes = [c for c, _ in got]
        self.assertEqual(codes, ['SI', 'RR', 'HD', 'DT', 'DT', 'EF', 'ET', 'CN', 'TX', 'BAD'])
        self.assertEqual(got[4][1], (bytes(256), True))       # len 0 = 256
        self.assertEqual(bytes(p.buf), b'\x99')                # a single byte waits for more

    def test_yappc_checksum(self):
        p = YappParser()
        p.yappc = True
        good = enc_dt(b'hello', yappc=True)
        self.assertEqual(good[-1], checksum(b'hello'))
        bad = good[:-1] + bytes([(good[-1] + 1) & 0xFF])
        p.feed(good + bad)
        self.assertEqual(p.packets(), [('DT', (b'hello', True)), ('DT', (b'hello', False))])


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_yapp_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)
        os.utime(self.src, (time.time(), dos_ftime_decode(DATE)))

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def read(self, name):
        with open(os.path.join(self.dl, name), 'rb') as fh:
            return fh.read()

    def store(self):
        path = os.path.join(self.dl, guard.STORE_DIR)
        return sorted(os.listdir(path)) if os.path.isdir(path) else []

    # a foreign sender against lb.rx, packet by packet
    def pump(self, lb, n=4):
        out = b''
        for _ in range(n):
            lb.rx._ft_cron()
            out += bytes(lb.rx.tx_wire)
            lb.rx.tx_wire = bytearray()
        return out

    def send(self, lb, *pkts):
        out = b''
        for pkt in pkts:
            lb.inject_rx(pkt)
            out += self.pump(lb, 2)
        return out + self.pump(lb, 4)

    def dts(self, data, yappc=False, size=200):
        return [enc_dt(data[i:i + size], yappc) for i in range(0, len(data), size)]


class TestLoopback(_Base):
    def run_pair(self, proto='Yapp', **cfg):
        with ft_env(self.dl, **cfg):
            lb = FtLoopback(pac_len=128, max_frame=3)
            ft = lb.start_tx(self.src, proto)
            self.assertTrue(lb.run())
        return lb, ft

    def test_yappc_negotiated_and_date_set(self):
        lb, ft = self.run_pair()
        self.assertEqual(self.read('src.bin'), DATA)
        self.assertEqual(os.path.getmtime(os.path.join(self.dl, 'src.bin')), dos_ftime_decode(DATE))
        rx_wire = b''.join(f for c, f in lb.wire_log if c == 'MD2RX')
        self.assertEqual(rx_wire, RR + RT + AF + AT)
        self.assertFalse(ft.abort)

    def test_plain_yapp_when_yappc_off(self):
        lb, _ft = self.run_pair(yappc=False)
        self.assertEqual(self.read('src.bin'), DATA)
        self.assertEqual(b''.join(f for c, f in lb.wire_log if c == 'MD2RX'), RR + RF + AF + AT)

    def test_window_up_to_maxframe(self):
        with ft_env(self.dl, yappc=False):
            lb = FtLoopback(pac_len=128, max_frame=3)
            lb.start_tx(self.src, 'Yapp')
            for _ in range(4):
                lb.tx._ft_cron()
            lb.tx.tx_wire = bytearray()
            lb.tx.rx_frame(RR)
            lb.tx._ft_cron()
            lb.tx.tx_wire = bytearray()
            lb.tx.rx_frame(RF)
            lb.tx._ft_cron()
            burst = bytes(lb.tx.tx_wire)
            lb.tx.ft_obj.ft_abort()
        self.assertEqual(len(burst), 3 * 128)               # 3 DT packets of PacLen
        self.assertEqual(burst[:2], b'\x02\x7e')

    def test_refused_by_receiver(self):
        lb, ft = self.run_pair(rx_policy='never')
        self.assertTrue(ft.class_protocol is None or ft.abort or ft.done)
        self.assertEqual(os.listdir(self.dl), [])
        rx_wire = b''.join(f for c, f in lb.wire_log if c == 'MD2RX')
        self.assertTrue(rx_wire.startswith(b'\x15'), rx_wire)


class TestReceive(_Base):
    def test_rt_and_checksums(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            ans = self.send(lb, SI, enc_hd('c.bin', len(DATA), DATE), *self.dts(DATA, yappc=True), EF, ET)
        self.assertEqual(ans, RR + RT + AF + AT)
        self.assertEqual(self.read('c.bin'), DATA)

    def test_bad_checksum_cancels(self):
        pkts = self.dts(DATA, yappc=True)
        pkts[2] = pkts[2][:-1] + bytes([(pkts[2][-1] + 1) & 0xFF])
        with ft_env(self.dl):
            lb = FtLoopback()
            with self.assertLogs('PoPT', level='WARNING'):
                ans = self.send(lb, SI, enc_hd('c.bin', len(DATA), DATE), *pkts[:4])
            self.assertIn(enc_cn('Checksum error'), ans)
            self.send(lb, CA)
        self.assertIsNone(lb.rx.ft_obj)
        self.assertNotIn('c.bin', os.listdir(self.dl))

    def test_old_popt_placeholder_gets_rf(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            hd = yapp_frame(0x01, b'o.bin\x00%d\x004e4e4e4e\x00' % len(DATA))
            ans = self.send(lb, SI, hd, *self.dts(DATA), EF, ET)
        self.assertEqual(ans, RR + RF + AF + AT)
        self.assertEqual(self.read('o.bin'), DATA)

    def test_text_packet_shown(self):
        with ft_env(self.dl, yappc=False):
            lb = FtLoopback()
            with self.assertLogs('PoPT', level='INFO') as log:
                ans = self.send(lb, SI, enc_hd('t.bin', len(DATA)), *self.dts(DATA)[:2], b'\x10\x05Hallo',
                                *self.dts(DATA)[2:], EF, ET)
        self.assertEqual(ans, RR + RF + AF + AT)
        self.assertTrue(any('Hallo' in m for m in log.output))
        self.assertEqual(self.read('t.bin'), DATA)

    def test_peer_cancel(self):
        with ft_env(self.dl, yappc=False):
            lb = FtLoopback()
            ans = self.send(lb, SI, enc_hd('x.bin', len(DATA)), *self.dts(DATA)[:3], enc_cn('Abbruch'))
        self.assertTrue(ans.endswith(CA))
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(os.listdir(self.dl), ['x.bin.popt-part'])

    def test_timeout_in_header_state(self):
        clock = Clock()
        with ft_env(self.dl, yapp_timeout_s=60), mock.patch.object(ft_yapp, '_now', clock):
            lb = FtLoopback()
            ans = self.send(lb, SI)
            self.assertEqual(ans, RR)
            for _ in range(70):                             # one tick per second
                clock.t += 1
                lb.rx._ft_cron()
            self.assertIn(enc_cn('Timeout'), bytes(lb.rx.tx_wire))
            self.assertIsNotNone(lb.rx.ft_obj)              # CW: waits for CA
            lb.rx.tx_wire = bytearray()                     # the link sent our CN
            for _ in range(40):
                clock.t += 1
                lb.rx._ft_cron()
            lb.rx._ft_cron()
        self.assertIsNone(lb.rx.ft_obj)

    def test_pause_gap_does_not_time_out(self):
        clock = Clock()
        with ft_env(self.dl, yapp_timeout_s=60), mock.patch.object(ft_yapp, '_now', clock):
            lb = FtLoopback()
            self.send(lb, SI)
            clock.t += 3600                                 # no ticks for an hour (paused / busy)
            lb.rx._ft_cron()
            self.assertEqual(bytes(lb.rx.tx_wire), b'')
            lb.rx.ft_obj.ft_abort()


class TestSlowLink(_Base):
    """ FT-F2: over a lossy digi the peer's L2 polls and repeats for minutes without a DT getting through;
        L2 frames of the peer and our unacknowledged frames hold Tc, at most HEARD_MAX Tc without YAPP bytes """
    def ticks(self, lb, clock, n, heard=False):
        for _ in range(n):
            clock.t += 1
            if heard:
                lb.rx.rx_frame_count = getattr(lb.rx, 'rx_frame_count', 0) + 1
            lb.rx._ft_cron()
        return bytes(lb.rx.tx_wire)

    def test_peer_l2_frames_hold_tc(self):
        clock = Clock()
        with ft_env(self.dl, yapp_timeout_s=60), mock.patch.object(ft_yapp, '_now', clock):
            lb = FtLoopback()
            self.send(lb, SI)
            lb.rx.tx_wire = bytearray()
            self.assertEqual(self.ticks(lb, clock, 150, heard=True), b'')
            self.send(lb, enc_hd('s.bin', len(DATA)), *self.dts(DATA)[:2])    # YAPP bytes again
            lb.rx.tx_wire = bytearray()
            self.assertEqual(self.ticks(lb, clock, 50), b'')
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertIn(enc_cn('Timeout'), self.ticks(lb, clock, 20))
            self.assertEqual(lb.rx.ft_obj.class_protocol.engine.error, 'local: Timeout')

    def test_l2_frames_hold_tc_at_most_heard_max(self):
        clock = Clock()
        cap = 60 * ft_yapp.HEARD_MAX
        with ft_env(self.dl, yapp_timeout_s=60), mock.patch.object(ft_yapp, '_now', clock):
            lb = FtLoopback()
            self.send(lb, SI)
            lb.rx.tx_wire = bytearray()
            self.assertEqual(self.ticks(lb, clock, cap + 50, heard=True), b'')
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertIn(enc_cn('Timeout'), self.ticks(lb, clock, 20, heard=True))

    def test_own_unacked_frames_hold_tc(self):
        clock = Clock()
        with ft_env(self.dl, yapp_timeout_s=60), mock.patch.object(ft_yapp, '_now', clock):
            lb = FtLoopback()
            self.send(lb, SI)
            lb.rx.tx_wire = bytearray()
            lb.rx.get_unACK_buff_len = 1                    # our RR is out, the peer has not acked it yet
            self.assertEqual(self.ticks(lb, clock, 150), b'')
            lb.rx.get_unACK_buff_len = 0
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertIn(enc_cn('Timeout'), self.ticks(lb, clock, 70))

    def test_own_unacked_l4_frames_hold_tc(self):
        clock = Clock()
        with ft_env(self.dl, yapp_timeout_s=60), mock.patch.object(ft_yapp, '_now', clock):
            lb = FtLoopback()
            self.send(lb, SI)
            lb.rx.tx_wire = bytearray()
            lb.rx.l4_unacked = 1                            # NET/ROM session: our frame not L4-acked yet
            self.assertEqual(self.ticks(lb, clock, 150), b'')
            lb.rx.l4_unacked = 0
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertIn(enc_cn('Timeout'), self.ticks(lb, clock, 70))

    def test_unacked_forever_holds_tc_at_most_heard_max(self):
        """ Security review FT-F2 S1: the peer answers RNR forever or never acknowledges (unACK stays 1):
            before, Tc never ran; now the hold ends after HEARD_MAX Tc without YAPP bytes """
        clock = Clock()
        cap = 60 * ft_yapp.HEARD_MAX
        with ft_env(self.dl, yapp_timeout_s=60), mock.patch.object(ft_yapp, '_now', clock):
            lb = FtLoopback()
            self.send(lb, SI)
            lb.rx.tx_wire = bytearray()
            lb.rx.get_unACK_buff_len = 1
            self.assertEqual(self.ticks(lb, clock, cap - 10), b'')
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertIn(enc_cn('Timeout'), self.ticks(lb, clock, 80))

    def test_acknowledged_frames_count_as_progress(self):
        """ the link moves (unACK goes down): no limit, a slow but working link holds Tc as long as it moves """
        clock = Clock()
        with ft_env(self.dl, yapp_timeout_s=60), mock.patch.object(ft_yapp, '_now', clock):
            lb = FtLoopback()
            self.send(lb, SI)
            lb.rx.tx_wire = bytearray()
            for _ in range(8):                              # 8 x 50 s, far over HEARD_MAX Tc
                lb.rx.get_unACK_buff_len = 2
                self.assertEqual(self.ticks(lb, clock, 25), b'')
                lb.rx.get_unACK_buff_len = 1
                self.assertEqual(self.ticks(lb, clock, 25), b'')

    def test_error_names_the_peer_cancel(self):
        with ft_env(self.dl, yappc=False):
            lb = FtLoopback()
            self.send(lb, SI, enc_hd('x.bin', len(DATA)))
            eng = lb.rx.ft_obj.class_protocol.engine
            self.send(lb, enc_cn('Timeout'))
            self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(eng.error, 'peer: Timeout')

    def test_error_empty_when_done(self):
        eng = ft_yapp.YappEngine(host=None)
        self.assertEqual(eng.error, '')
        eng.refused = 'Busy'
        self.assertEqual(eng.error, 'refused: Busy')
        eng.cancelled = 'peer: Timeout'
        self.assertEqual(eng.error, 'peer: Timeout')


class TestSend(_Base):
    def start(self, lb, proto='Yapp'):
        ft = lb.start_tx(self.src, proto)
        for _ in range(4):
            lb.tx._ft_cron()
        self.assertEqual(bytes(lb.tx.tx_wire), SI)
        lb.tx.tx_wire = bytearray()
        return ft

    def drain(self, lb, n=4):
        for _ in range(n):
            lb.tx.tx_wire = bytearray()
            lb.tx._ft_cron()

    def answer(self, lb, pkt, n=4):
        lb.tx.rx_frame(pkt)
        for _ in range(n):
            lb.tx._ft_cron()
        out = bytes(lb.tx.tx_wire)
        lb.tx.tx_wire = bytearray()
        return out

    def test_header_has_date(self):
        lb = FtLoopback()
        ft = self.start(lb)
        hd = self.answer(lb, RR)
        self.assertEqual(parse_hd(hd[2:]), (b'src.bin', len(DATA), DATE, True))
        ft.ft_abort()

    def test_resume_from_offset_with_yappc(self):
        lb = FtLoopback(pac_len=128, max_frame=100)
        ft = self.start(lb)
        self.answer(lb, RR)
        out = self.answer(lb, enc_re(1000, yappc=True), n=40)
        p = YappParser()
        p.yappc = True
        p.feed(out)
        pkts = p.packets()
        data = b''.join(pl[0] for c, pl in pkts if c == 'DT' and pl[1])
        self.assertEqual(data, DATA[1000:])
        self.assertEqual(pkts[-1][0], 'EF')
        ft.ft_abort()

    def test_bad_resume_offset_cancels(self):
        lb = FtLoopback()
        ft = self.start(lb)
        self.answer(lb, RR)
        with self.assertLogs('PoPT', level='WARNING'):
            out = self.answer(lb, enc_re(len(DATA) + 5))
        self.assertTrue(out.startswith(b'\x18'), out)
        ft.ft_abort()

    def test_nr_ends_transfer(self):
        lb = FtLoopback()
        ft = self.start(lb)
        with self.assertLogs('PoPT', level='WARNING') as log:
            self.answer(lb, enc_nr('No room'), n=2)
        self.assertTrue(any('No room' in m for m in log.output))
        self.assertTrue(ft.class_protocol.abort)            # FT manager: ABORT
        self.drain(lb)
        self.assertTrue(ft.done)

    def test_peer_cancel_while_sending(self):
        lb = FtLoopback(pac_len=64, max_frame=1)
        ft = self.start(lb)
        self.answer(lb, RF)
        out = self.answer(lb, enc_cn(''), n=3)
        self.assertIn(CA, out)
        self.drain(lb)
        self.assertTrue(ft.done)

    def test_si_repeated_then_cancel(self):
        clock = Clock()
        with ft_env(self.dl, yapp_timeout_s=30), mock.patch.object(ft_yapp, '_now', clock):
            lb = FtLoopback()
            ft = self.start(lb)
            sent = b''
            for _ in range(200):
                clock.t += 1
                lb.tx._ft_cron()
                sent += bytes(lb.tx.tx_wire)
                lb.tx.tx_wire = bytearray()
        self.assertEqual(sent.count(SI), ft_yapp.SI_RETRIES)
        self.assertIn(enc_cn('Timeout'), sent)
        self.assertTrue(ft.done)


class TestResume(_Base):
    """ YAPP resume over the common store: same station, name, size and date; 256 bytes back (fbb) """

    def fragment(self, n=1200, date=DATE):
        with ft_env(self.dl, yappc=False):
            lb = FtLoopback()
            self.send(lb, SI, enc_hd('r.bin', len(DATA), date), *self.dts(DATA[:n]), enc_cn('weg'))
        self.assertIsNone(lb.rx.ft_obj)

    def test_fragment_and_resume(self):
        self.fragment()
        self.assertEqual(len(self.store()), 2)
        with ft_env(self.dl):
            lb = FtLoopback()
            ans = self.send(lb, SI, enc_hd('r.bin', len(DATA), DATE))
            self.assertEqual(ans, RR + enc_re(1200 - RESUME_BACK, yappc=True))
            ans = self.send(lb, *self.dts(DATA[1200 - RESUME_BACK:], yappc=True), EF, ET)
        self.assertEqual(ans, AF + AT)
        self.assertEqual(self.read('r.bin'), DATA)
        self.assertEqual(os.listdir(self.dl), ['r.bin'])

    def test_resume_not_taken_is_not_offered_again(self):
        self.fragment()
        with ft_env(self.dl):
            lb = FtLoopback()
            self.assertIn(b'\x15', self.send(lb, SI, enc_hd('r.bin', len(DATA), DATE)))    # RE
            self.send(lb, enc_cn('no resume'))              # sender without resume (spec example 1)
            lb = FtLoopback()
            self.assertEqual(self.send(lb, SI, enc_hd('r.bin', len(DATA), DATE)), RR + RT)
            lb.rx.ft_obj.ft_abort()

    def test_no_resume_without_date_or_other_date(self):
        self.fragment()
        for hd in (enc_hd('r.bin', len(DATA)), enc_hd('r.bin', len(DATA), DATE + 2)):
            with ft_env(self.dl, yappc=False):
                lb = FtLoopback()
                self.assertEqual(self.send(lb, SI, hd), RR + RF)
                lb.rx.ft_obj.ft_abort()

    def test_short_fragment_starts_new(self):
        self.fragment(n=200)            # less than 256 bytes: nothing to continue
        with ft_env(self.dl, yappc=False):
            lb = FtLoopback()
            self.assertEqual(self.send(lb, SI, enc_hd('r.bin', len(DATA), DATE)), RR + RF)
            lb.rx.ft_obj.ft_abort()

    def test_end_to_end_popt_pair(self):
        self.fragment(n=2000)
        os.rename(self.src, os.path.join(self.base, 'r.bin'))
        self.src = os.path.join(self.base, 'r.bin')
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=128)
            lb.start_tx(self.src, 'Yapp')
            self.assertTrue(lb.run())
        sent = b''.join(f for c, f in lb.wire_log if c == 'MD1TX')
        self.assertLess(len(sent), len(DATA) - 1000)
        self.assertEqual(self.read('r.bin'), DATA)



class _Host:
    """ engine host for the hold limits (Security review FT-F2): the link state is set by the test """
    def __init__(self, busy=False, heard=False):
        self.out = []
        self.busy, self.heard = busy, heard

    def send(self, data):
        self.out.append(bytes(data))

    def link_idle(self):
        return not self.busy

    def link_busy(self):
        return self.busy

    def link_heard(self):
        return self.heard

    def link_moved(self):
        return False

    def log_prefix(self):
        return 'T'

    def peer_text(self, text):
        pass

    def tx_header(self):
        return 'a.bin', 100, None

    def rx_close(self, *args):
        pass


class TestHoldLimits(unittest.TestCase):
    """ Security review FT-F2 (SECURITY>FILETRANSFER-10): S2 our repeats do not reset the time without YAPP bytes,
        S3 CW_TIMEOUT counts from our CN, no hold stretches it """
    def run_until_done(self, eng, clock, limit):
        """ seconds until the engine is done, None if not within limit """
        for n in range(1, limit + 1):
            clock.t += 1
            eng.tick()
            if eng.done:
                return n
        return None

    def test_si_repeats_do_not_reset_the_quiet_time(self):
        clock = Clock()
        host = _Host(busy=True, heard=True)                 # our SI never acknowledged, the peer's L2 polls
        with mock.patch.object(ft_yapp, '_now', clock):
            eng = ft_yapp.YappEngine(host, timeout_s=60)
            eng.start_tx()
            with self.assertLogs('PoPT', level='WARNING'):
                end = self.run_until_done(eng, clock, 2000)
        tries = 1 + ft_yapp.SI_RETRIES
        self.assertEqual(host.out.count(SI), tries)
        self.assertIsNotNone(end)
        # holds for HEARD_MAX Tc, then SI repeats and the abort each after Tc, then CW (<= CW_TIMEOUT)
        bound = 60 * (ft_yapp.HEARD_MAX + tries) + ft_yapp.CW_TIMEOUT + 5
        self.assertLessEqual(end, bound)

    def test_cw_timeout_is_absolute(self):
        clock = Clock()
        host = _Host(busy=True, heard=True)                 # our CN not acknowledged, the peer still sends frames
        with mock.patch.object(ft_yapp, '_now', clock):
            eng = ft_yapp.YappEngine(host, timeout_s=600)
            eng.start_rx()
            eng.tick()
            eng.abort('test')
            with self.assertLogs('PoPT', level='WARNING'):
                end = self.run_until_done(eng, clock, 1000)
        self.assertIsNotNone(end)
        self.assertLessEqual(end, ft_yapp.CW_TIMEOUT + 2)


if __name__ == '__main__':
    unittest.main()
