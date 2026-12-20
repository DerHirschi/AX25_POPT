"""
DEV-FileTransfer S2 (F2.1-F2.4, PLAN_DATEI Anhang A1): #BIN# header variants, '#OK#' answers,
'#ABORT#' only as a frame of its own, 'SP\\-' chat, DOS date, success line switch.
"""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_ft import ft_bin
from ax25.ax25_ft.ft_bin import parse_bin_header, parse_ok_answer, build_bin_header, \
    dos_ftime_encode, dos_ftime_decode
from fnc.crc_fnc import get_crc
from ft_loopback import FtLoopback, ft_env

DATA = bytes(range(256)) * 8


class TestHeader(unittest.TestCase):
    def test_variants(self):
        p = parse_bin_header
        self.assertEqual(p(b'#BIN#123\r'), dict(size=123, crc=None, date=None, resume=False, name=b''))
        self.assertEqual(p(b'#BIN#123#|456')['crc'], 456)
        self.assertEqual(p(b'#BIN#123#|456#NAME.TXT')['name'], b'NAME.TXT')
        got = p(b'#BIN#123#|456#$1A2B3C4D#NAME.TXT\r')
        self.assertEqual((got['date'], got['resume'], got['name']), (0x1A2B3C4D, False, b'NAME.TXT'))
        got = p(b'#BIN#123#|456#$1A2B3C4D?#NAME.TXT')
        self.assertTrue(got['resume'])
        self.assertEqual(p(b'#BIN#123#$?#X')['date'], None)
        self.assertEqual(p(b'#BIN#123#NAME')['name'], b'NAME')        # name without CRC
        self.assertEqual(p(b'#BIN#5#|1#$0#A#B')['name'], b'A#B')       # name with '#'

    def test_invalid(self):
        for line in (b'#BIN#', b'#BIN#abc', b'#BIN#12#|70000#x', b'#BIN#12#|#x', b'#BIN#12#|1#$XYZ#x',
                     b'#BIN#12#crc#$0#x', b'#BIN#1234567890123456', b'BIN#12', b'#BIN#\xb2'):
            self.assertIsNone(parse_bin_header(line), line)

    def test_build_roundtrip(self):
        line = build_bin_header(10, 4711, 0x12345678, 'A.TXT')
        self.assertEqual(line, b'#BIN#10#|4711#$12345678#A.TXT\r')
        self.assertEqual(parse_bin_header(line)['name'], b'A.TXT')

    def test_ok_answers(self):
        self.assertEqual(parse_ok_answer(b'#OK#\r'), ('ok', 0, None))
        self.assertEqual(parse_ok_answer(b'#OK#NAME.TXT'), ('ok', 0, None))
        self.assertEqual(parse_ok_answer(b'#OK#NAME.TXT#$100#1234'), ('ok', 100, 1234))
        self.assertEqual(parse_ok_answer(b'#NO#Too big'), ('no', 'Too big', None))
        self.assertIsNone(parse_ok_answer(b'hello'))

    def test_dos_date(self):
        ts = time.mktime((2024, 5, 17, 13, 45, 22, 0, 0, -1))
        self.assertEqual(dos_ftime_decode(dos_ftime_encode(ts)), ts)
        self.assertIsNone(dos_ftime_decode(0))
        self.assertIsNone(dos_ftime_decode(0xFFFFFFFF))                # month 15
        self.assertIsNone(dos_ftime_decode(dos_ftime_encode(time.time() + 10 * 86400)))


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_bin_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def pump_rx(self, lb, n=4):
        out = b''
        for _ in range(n):
            lb.rx._ft_cron()
            out += bytes(lb.rx.tx_wire)
            lb.rx.tx_wire = bytearray()
        return out

    def send_frames(self, lb, frames):
        out = b''
        for frame in frames:
            lb.inject_rx(frame)
            out += self.pump_rx(lb, 2)
        return out + self.pump_rx(lb, 6)

    def frames(self, data, size=200):
        return [data[i:i + size] for i in range(0, len(data), size)]


class TestReceive(_Base):
    def test_name_without_crc(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            ans = self.send_frames(lb, [b'#BIN#%d#PLAIN.TXT\r' % len(DATA)] + self.frames(DATA))
        self.assertIn(b'#OK#', ans)
        with open(os.path.join(self.dl, 'PLAIN.TXT'), 'rb') as fh:
            self.assertEqual(fh.read(), DATA)

    def test_date_is_set(self):
        ts = time.mktime((2023, 1, 2, 3, 4, 6, 0, 0, -1))
        header = build_bin_header(len(DATA), get_crc(DATA), dos_ftime_encode(ts), 'D.BIN')
        with ft_env(self.dl):
            self.send_frames(FtLoopback(), [header] + self.frames(DATA))
        self.assertEqual(os.path.getmtime(os.path.join(self.dl, 'D.BIN')), ts)

    def test_abort_inside_data_is_data(self):
        data = b'x' * 50 + b'\r#ABORT#\r' + b'y' * 50
        header = build_bin_header(len(data), get_crc(data), 0, 'A.TXT')
        with ft_env(self.dl):
            lb = FtLoopback()
            ans = self.send_frames(lb, [header, data])
        self.assertNotIn(b'#ABORT#', ans)
        with open(os.path.join(self.dl, 'A.TXT'), 'rb') as fh:
            self.assertEqual(fh.read(), data)

    def test_abort_frame_from_sender(self):
        header = build_bin_header(len(DATA), get_crc(DATA), 0, 'A.TXT')
        with ft_env(self.dl):
            lb = FtLoopback()
            ans = self.send_frames(lb, [header, DATA[:200], b'\r#ABORT#\r'])
        self.assertNotIn(b'#ABORT#', ans)                  # no echo
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(os.listdir(self.dl), ['A.TXT.popt-part'])

    def test_chat_frame_is_qso(self):
        header = build_bin_header(len(DATA), get_crc(DATA), 0, 'C.TXT')
        frames = self.frames(DATA)
        with ft_env(self.dl):
            lb = FtLoopback()
            self.send_frames(lb, [header, frames[0], b'SP\\-Hallo, gleich fertig\r'] + frames[1:])
        self.assertIn(b'SP\\-Hallo, gleich fertig\r', lb.rx.qso_rx)
        with open(os.path.join(self.dl, 'C.TXT'), 'rb') as fh:
            self.assertEqual(fh.read(), DATA)


class TestSend(_Base):
    def tx_until(self, lb, n=6):
        for _ in range(n):
            lb.tx._ft_cron()

    def start(self, lb):
        ft = lb.start_tx(self.src, 'AutoBin')
        self.tx_until(lb)
        header = bytes(lb.tx.tx_wire)
        lb.tx.tx_wire = bytearray()
        return ft, header

    def test_header_has_date(self):
        os.utime(self.src, (time.time(), time.mktime((2022, 7, 8, 9, 10, 12, 0, 0, -1))))
        lb = FtLoopback()
        _ft, header = self.start(lb)
        info = parse_bin_header(header)
        self.assertEqual(info['size'], len(DATA))
        self.assertEqual(info['crc'], get_crc(DATA))
        self.assertEqual(dos_ftime_decode(info['date']), os.path.getmtime(self.src))

    def test_ok_with_name(self):
        lb = FtLoopback()
        ft, _ = self.start(lb)
        lb.tx.rx_frame(b'#OK#SRC.BIN\r')
        self.tx_until(lb)
        self.assertTrue(ft.time_start)
        self.assertIn(DATA[:100], bytes(lb.tx.tx_wire))

    def test_peer_text_is_qso_and_does_not_abort(self):
        lb = FtLoopback()
        ft, _ = self.start(lb)
        lb.tx.rx_frame(b'Moment, ich schaue nach\r')
        lb.tx.rx_frame(b'#OK#\r')
        self.tx_until(lb)
        self.assertIn(b'Moment, ich schaue nach', lb.tx.qso_rx)
        self.assertFalse(ft.abort)
        self.assertTrue(ft.time_start)

    def test_receiver_abort_no_echo(self):
        lb = FtLoopback()
        ft, _ = self.start(lb)
        lb.tx.rx_frame(b'\r#ABORT#\r')
        self.tx_until(lb)
        self.assertTrue(ft.done or ft.class_protocol.abort)
        self.assertNotIn(b'#ABORT#', bytes(lb.tx.tx_wire))
        self.assertNotIn(DATA[:100], bytes(lb.tx.tx_wire))

    def test_unasked_resume_offer_aborts(self):
        lb = FtLoopback()
        ft, _ = self.start(lb)
        lb.tx.rx_frame(b'#OK#SRC.BIN#$100#1234\r')
        with self.assertLogs('PoPT', level='WARNING'):
            self.tx_until(lb)
        self.assertTrue(ft.done or ft.class_protocol.abort)
        self.assertIn(b'#ABORT#', bytes(lb.tx.tx_wire))
        self.assertNotIn(DATA[:100], bytes(lb.tx.tx_wire))

    def test_success_line_switch(self):
        for mode, typ, expect in (('on', 'BBS', True), ('off', 'SYSOP', False),
                                  ('auto', 'BBS', False), ('auto', 'NODE', False), ('auto', 'SYSOP', True)):
            with ft_env(self.dl, bin_tx_ok_line=mode):
                lb = FtLoopback(pac_len=64)
                lb.tx.user_db_ent = mock.Mock(TYP=typ)
                lb.start_tx(self.src, 'AutoBin')
                self.assertTrue(lb.run())
            sent = b''.join(f for c, f in lb.wire_log if c == 'MD1TX')
            self.assertEqual(b'BIN-TX OK' in sent, expect, (mode, typ))
            os.remove(os.path.join(self.dl, 'SRC.BIN'))


if __name__ == '__main__':
    unittest.main()
