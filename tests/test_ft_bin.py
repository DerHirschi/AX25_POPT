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
from ax25.ax25_ft import ft_rx_guard as guard
from ax25.ax25_ft.ft_bin import parse_bin_header, parse_ok_answer, build_bin_header, \
    dos_ftime_encode, dos_ftime_decode
from ax25.ax25_l3.fwd_connect import fwd_state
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
        self.assertTrue(header.startswith(b'#BIN#'), header)      # our link, nothing sent before: no CR needed
        info = parse_bin_header(header)
        self.assertEqual(info['size'], len(DATA))
        self.assertEqual(info['crc'], get_crc(DATA))
        self.assertEqual(dos_ftime_decode(info['date']), os.path.getmtime(self.src))

    # -- the CR before the header (FT bug hunt r42: FBB BPUT took the empty line as input and left the upload)
    def header_after(self, lb, text_before=b'', queued_text=b''):
        if text_before:
            fwd_state(lb.tx).note_tx(text_before, 0.0)          # what AX25Conn.send_data notes on our links
        ft = lb.start_tx(self.src, 'AutoBin')
        if queued_text:
            fwd_state(lb.tx).note_tx(queued_text, 0.0)          # sent after queueing, before the header goes
        self.tx_until(lb)
        return bytes(lb.tx.tx_wire)

    def test_header_after_our_command_line_no_cr(self):
        header = self.header_after(FtLoopback(), b'BPUT SRC.BIN\r')
        self.assertTrue(header.startswith(b'#BIN#'), header)

    def test_header_after_open_line_gets_cr(self):
        header = self.header_after(FtLoopback(), b'Datei kommt: ')
        self.assertTrue(header.startswith(b'\r#BIN#'), header)

    def test_header_cr_decided_when_it_goes(self):
        header = self.header_after(FtLoopback(), b'BPUT SRC.BIN\r', queued_text=b'prompt> ')
        self.assertTrue(header.startswith(b'\r#BIN#'), header)

    def test_header_on_a_link_the_peer_set_up_keeps_cr(self):
        lb = FtLoopback()
        lb.tx.is_incoming_conn = True                           # e.g. share download after the CLI prompt
        header = self.header_after(lb, b'cmd\r')
        self.assertTrue(header.startswith(b'\r#BIN#'), header)

    def test_receiver_abort_after_the_data_was_handed_over(self):
        """ FT bug hunt r42 (live B->A over two TNN): the whole file sits in the link buffer (state 9), the
            receiver aborts - the rest must not go out (it arrived as QSO text), the transfer ends as aborted """
        lb = FtLoopback()
        ft, _ = self.start(lb)
        lb.tx.rx_frame(b'#OK#\r')
        self.tx_until(lb)
        self.assertIn(DATA[-100:], bytes(lb.tx.tx_wire))         # handed over, not yet on the link
        self.assertFalse(ft.done)
        lb.tx.rx_frame(b'\r#ABORT#\r')
        self.tx_until(lb)
        self.assertEqual(bytes(lb.tx.tx_wire), b'')             # nothing more goes out, no BIN-TX OK either
        self.assertTrue(ft.done)
        self.assertNotIn(b'#ABORT#', lb.tx.qso_rx)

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



class TestResume(_Base):
    """ #BIN# resume (Anhang A1.3 (3)) over the common store (PLAN_DATEI §3.2) """
    NAME = 'SRC.BIN'

    def header(self, date=0x5A2B3C4D, resume=True, crc=None):
        return build_bin_header(len(DATA), get_crc(DATA) if crc is None else crc, date, self.NAME, resume)

    def store(self):
        path = os.path.join(self.dl, guard.STORE_DIR)
        return sorted(os.listdir(path)) if os.path.isdir(path) else []

    def fragment(self, n=600, **kw):
        """ first transfer, aborted by the sender after n bytes """
        with ft_env(self.dl):
            lb = FtLoopback()
            self.send_frames(lb, [self.header(**kw)] + self.frames(DATA[:n]) + [b'\r#ABORT#\r'])
        return lb

    def test_fragment_waits_in_store(self):
        self.fragment()
        self.assertEqual(os.listdir(self.dl), [guard.STORE_DIR])
        files = self.store()
        self.assertEqual(len(files), 2)
        part = [f for f in files if f.endswith(guard.PART_EXT)][0]
        self.assertEqual(os.path.getsize(os.path.join(self.dl, guard.STORE_DIR, part)), 600)

    def test_rx_offers_resume_and_completes(self):
        self.fragment()
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(self.header())
            ans = self.pump_rx(lb)
            self.assertEqual(ans, b'#OK#SRC.BIN#$600#%d\r' % get_crc(DATA[:600]))
            self.send_frames(lb, self.frames(DATA[600:]))
        with open(os.path.join(self.dl, self.NAME), 'rb') as fh:
            self.assertEqual(fh.read(), DATA)
        self.assertEqual(os.listdir(self.dl), [self.NAME])     # store emptied and removed

    def test_no_resume_for_other_file_or_station(self):
        for kw, peer in ((dict(date=0x5A2B3C4E), 'MD1TX'), ({}, 'MD3XYZ')):
            shutil.rmtree(self.dl)
            os.makedirs(self.dl)
            self.fragment()
            with ft_env(self.dl):
                lb = FtLoopback()
                lb.rx.to_call_str = lb.rx.to_call_str_add = peer
                lb.inject_rx(self.header(**kw))
                self.assertEqual(self.pump_rx(lb), b'#OK#\r', (kw, peer))
                lb.rx.ft_obj.ft_abort()

    def test_no_resume_without_question_mark(self):
        self.fragment()
        with ft_env(self.dl):
            lb = FtLoopback()
            self.assertEqual(self.send_frames(lb, [self.header(resume=False)] + self.frames(DATA)), b'#OK#\r')
        self.assertIn(self.NAME, os.listdir(self.dl))

    def test_switched_off(self):
        self.fragment()
        with ft_env(self.dl, rx_resume=False):
            lb = FtLoopback()
            lb.inject_rx(self.header())
            self.assertEqual(self.pump_rx(lb), b'#OK#\r')
            lb.rx.ft_obj.ft_abort()

    def test_crc_mismatch_is_never_resumed(self):
        bad = bytearray(DATA)
        bad[5] ^= 0xFF
        with ft_env(self.dl):
            lb = FtLoopback()
            with self.assertLogs('PoPT', level='WARNING'):
                self.send_frames(lb, [self.header()] + self.frames(bytes(bad)))
        self.assertFalse(any(f.endswith(guard.META_EXT) for f in self.store()))
        self.assertNotIn(self.NAME, os.listdir(self.dl))

    def test_refused_offer_is_not_repeated(self):
        self.fragment()
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(self.header())
            self.assertIn(b'#$600#', self.pump_rx(lb))
            self.send_frames(lb, [b'\r#ABORT#\r'])        # sender: CRC does not match
            lb = FtLoopback()
            lb.inject_rx(self.header())
            self.assertEqual(self.pump_rx(lb), b'#OK#\r')
            lb.rx.ft_obj.ft_abort()

    def test_tx_continues_after_crc_check(self):
        lb = FtLoopback()
        ft = lb.start_tx(self.src, 'AutoBin')
        for _ in range(6):
            lb.tx._ft_cron()
        self.assertTrue(parse_bin_header(bytes(lb.tx.tx_wire))['resume'])
        lb.tx.tx_wire = bytearray()
        lb.tx.rx_frame(b'#OK#SRC.BIN#$1000#%d\r' % get_crc(DATA[:1000]))
        for _ in range(20):
            lb.tx._ft_cron()
        sent = bytes(lb.tx.tx_wire).split(b'\rBIN-TX OK')[0]
        self.assertEqual(sent, DATA[1000:])
        self.assertTrue(ft.time_start)

    def test_tx_refuses_wrong_offer(self):
        for offer in (b'#OK#X#$100#1\r', b'#OK#X#$%d#0\r' % len(DATA), b'#OK#X#$99999#0\r'):
            lb = FtLoopback()
            ft = lb.start_tx(self.src, 'AutoBin')
            for _ in range(6):
                lb.tx._ft_cron()
            lb.tx.tx_wire = bytearray()
            lb.tx.rx_frame(offer)
            with self.assertLogs('PoPT', level='WARNING'):
                for _ in range(6):
                    lb.tx._ft_cron()
            self.assertIn(b'#ABORT#', bytes(lb.tx.tx_wire), offer)
            self.assertNotIn(DATA[:100], bytes(lb.tx.tx_wire))

    def test_loopback_resume_end_to_end(self):
        mtime = time.mktime((2021, 3, 4, 5, 6, 8, 0, 0, -1))
        os.utime(self.src, (mtime, mtime))
        self.fragment(n=1000, date=dos_ftime_encode(mtime))
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64)
            lb.start_tx(self.src, 'AutoBin')
            self.assertTrue(lb.run())
        sent = b''.join(f for c, f in lb.wire_log if c == 'MD1TX')
        self.assertLess(len(sent), len(DATA))
        with open(os.path.join(self.dl, self.NAME), 'rb') as fh:
            self.assertEqual(fh.read(), DATA)
        self.assertEqual(os.listdir(self.dl), [self.NAME])

    def test_cleanup_store(self):
        self.fragment()
        store = os.path.join(self.dl, guard.STORE_DIR)
        for f in os.listdir(store):
            os.utime(os.path.join(store, f), (1, 1))
        with open(os.path.join(store, 'orphan' + guard.META_EXT), 'w') as fh:
            fh.write('{}')
        with open(os.path.join(store, 'foreign.txt'), 'w') as fh:
            fh.write('x')
        self.assertEqual(guard.cleanup_parts(self.dl, dict(rx_part_keep_days=14)), 1)
        self.assertEqual(os.listdir(store), ['foreign.txt'])

    def test_store_is_no_link(self):
        if not hasattr(os, 'symlink'):
            self.skipTest('no symlinks')
        outside = os.path.join(self.base, 'outside')
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.dl, guard.STORE_DIR))
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(self.header())
            with self.assertLogs('PoPT', level='WARNING'):
                ans = self.pump_rx(lb)
        self.assertTrue(ans.startswith(b'#NO#'), ans)
        self.assertEqual(os.listdir(outside), [])



class TestChatSend(_Base):
    """ operator text while sending #BIN#: 'SP\\-' frames of their own (Anhang A1.4) """

    def chat_frames(self, lb):
        return [f for c, f in lb.wire_log if c == 'MD1TX' and f.startswith(b'SP\\-')]

    def test_chat_between_data_in_step_mode(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, max_frame=2)
            ft = lb.start_tx(self.src, 'AutoBin')
            ft.param_wait = 0.0001          # step mode (send pause), without real waiting
            for _ in range(12):
                lb.step()
            self.assertTrue(lb.tx.send_data(b'Gleich fertig\r'))
            self.assertTrue(lb.run())
        self.assertEqual(self.chat_frames(lb), [b'SP\\-Gleich fertig\r'])
        data_frames = [f for c, f in lb.wire_log if c == 'MD1TX']
        idx = data_frames.index(b'SP\\-Gleich fertig\r')
        self.assertLess(idx, len(data_frames) - 2, 'chat went out between the file data')
        self.assertIn(b'SP\\-Gleich fertig\r', lb.rx.qso_rx)
        with open(os.path.join(self.dl, 'SRC.BIN'), 'rb') as fh:
            self.assertEqual(fh.read(), DATA)
        self.assertEqual(lb.tx.sent_blocked, b'')

    def test_chat_after_bulk_data_is_not_lost(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=1)
            lb.start_tx(self.src, 'AutoBin')
            for _ in range(8):
                lb.step()
            self.assertTrue(lb.tx.send_data(b'Hallo\r\nzweite Zeile'))
            self.assertTrue(lb.run())
        self.assertEqual(self.chat_frames(lb), [b'SP\\-Hallo\r', b'SP\\-zweite Zeile\r'])
        with open(os.path.join(self.dl, 'SRC.BIN'), 'rb') as fh:
            self.assertEqual(fh.read(), DATA)

    def test_long_line_is_split(self):
        lb = FtLoopback(pac_len=40)
        ft = lb.start_tx(self.src, 'AutoBin')
        self.assertTrue(ft.send_chat(b'x' * 100))
        self.assertTrue(all(len(f) <= 40 and f.startswith(b'SP\\-') for f in ft.tx_chat))
        self.assertEqual(b''.join(f[4:-1] for f in ft.tx_chat), b'x' * 100)
        ft.ft_abort()

    def test_no_chat_for_yapp_and_rx(self):
        lb = FtLoopback()
        ft = lb.start_tx(self.src, 'Yapp')
        self.assertFalse(ft.send_chat(b'hi'))
        ft.ft_abort()
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(build_bin_header(len(DATA), get_crc(DATA), 0, 'R.BIN'))
            self.pump_rx(lb)
            self.assertFalse(lb.rx.ft_obj.send_chat(b'hi'))
            lb.rx.ft_obj.ft_abort()


if __name__ == '__main__':
    unittest.main()
