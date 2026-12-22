"""
DIDADIT (DEV-FileTransfer S4, ax25/ax25_ft/ft_didadit.py): codec, loopback PoPT <-> PoPT (with lost and
doubled frames), a foreign sender/receiver with OpenBCM blocks, resume, gzip, timeouts.
Call signs MD<n>xxx, no data/ of the checkout, no ports.
"""
import gzip
import hashlib
import os
import random
import shutil
import struct
import tempfile
import threading
import time
import unittest
from unittest import mock

from ax25.ax25_ft import ft_didadit as dd
from ax25.ax25_ft import ft_rx_guard as guard
from ax25.ax25_ft import ax25FileTransfer as ftm
from ax25.ax25_ft.ax25FileTransfer import ft_rx_header_lookup
from ft_loopback import FtLoopback, ft_env, tree_files

_rnd = random.Random(4711)
DATA = bytes(_rnd.getrandbits(8) for _ in range(9000))          # does not pack
TEXT = b''.join(b'Zeile %05d: MD1TX de MD2RX - DIDADIT Test\r\n' % i for i in range(400))
MTIME = 1700000000


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def blocks(raw: bytes):
    p = dd.BlockParser()
    p.feed(raw)
    return p.blocks()


class TestCodec(unittest.TestCase):
    def test_crc_like_autobin(self):
        from fnc.crc_fnc import get_crc
        self.assertEqual(get_crc(b'123456789'), 0xBEEF)

    def test_stuffing_roundtrip(self):
        raw = b'\xc0a\xdbb\xdc\xdd\xc0\xdb'
        st = dd.stuff(raw)
        self.assertNotIn(b'\xc0', st)
        self.assertEqual(dd.unstuff(st), raw)
        self.assertIsNone(dd.unstuff(b'a\xdbx'))

    def test_block_layout(self):
        md5 = bytes(range(16))
        blk = dd.build_block(dd.DATA, dd.pack_data(5, b'ab'), md5)
        self.assertTrue(blk.startswith(b'\xc0\x04\x00') and blk.endswith(b'\xc0'))
        body = dd.unstuff(blk[1:-1])
        self.assertEqual(body[2:18], md5)
        self.assertEqual(body[18:24], struct.pack('<IH', 5, 2))
        self.assertEqual(blocks(blk), [(dd.DATA, md5, struct.pack('<IH', 5, 2) + b'ab')])

    def test_bad_crc_and_text_skipped(self):
        good = dd.build_block(dd.CHAT, b'hi')
        bad = bytearray(good)
        bad[3] ^= 1
        p = dd.BlockParser()
        p.feed(b'some text\r' + bytes(bad) + good[:5])
        self.assertEqual(p.blocks(), [])
        self.assertEqual(p.bad, 1)
        p.feed(good[5:])
        self.assertEqual(p.blocks(), [(dd.CHAT, None, b'hi')])

    def test_abort_with_and_without_md5(self):
        self.assertEqual(blocks(dd.build_block(dd.ABORT)), [(dd.ABORT, None, b'')])
        self.assertEqual(blocks(dd.build_block(dd.ABORT, md5=b'm' * 16)), [(dd.ABORT, b'm' * 16, b'')])

    def test_fin_req_numbers(self):
        self.assertEqual((dd.FIN, dd.REQ), (5, 6))      # as OpenBCM/LinKT (spec table: 5 FIN, 6 REQ)

    def test_text_and_req(self):
        t = dd.parse_text(b'FILENAME=a b.txt\rsize=12\rmuell\rPART_MD5=x\r')
        self.assertEqual(t, {'FILENAME': 'a b.txt', 'SIZE': '12', 'PART_MD5': 'x'})
        self.assertEqual(dd.unpack_req(dd.pack_req([(1, 2), (100, 5)])), [(1, 2), (100, 5)])
        self.assertIsNone(dd.unpack_req(b'1234567'))

    def test_ranges(self):
        r = dd.Ranges(100, 10)
        r.add(50, 10)
        r.add(20, 5)
        self.assertEqual(r.missing(), [(10, 10), (25, 25), (60, 40)])
        self.assertEqual(r.contiguous(), 10)
        r.add(10, 15)
        r.add(25, 25)
        r.add(25, 25)           # twice
        self.assertEqual(r.contiguous(), 60)

    def test_header_lookup(self):
        info = dd.build_block(dd.INFO, b'FILENAME=x\r')
        ft = ft_rx_header_lookup(b'\r#DIDADIT#\r' + info, b'')
        self.assertTrue(ft)
        self.assertEqual(ft.param_protocol, 'DIDADIT')
        self.assertEqual(ft.rx_start, info)
        self.assertFalse(ft_rx_header_lookup(b'text #DIDADIT#\r', b''))
        self.assertFalse(ft_rx_header_lookup(b'#DIDADIT#', b''))        # line not complete


class TestStationFlag(unittest.TestCase):
    def test_own_flag_follows_rx_enabled(self):
        from cli.cli_main.cliMain import DefaultCLI
        tmp = tempfile.mkdtemp(prefix='ft_dida_')
        self.addCleanup(shutil.rmtree, tmp, True)
        with ft_env(tmp):
            self.assertTrue(DefaultCLI._didadit_rx_ok())
        with ft_env(tmp, rx_enabled=False):
            self.assertFalse(DefaultCLI._didadit_rx_ok())

    def test_peer_flag_parsed(self):
        from cli.cliStationIdent import get_station_id_obj
        self.assertTrue(get_station_id_obj('{PoPT-2.1.0-4D}').didadit)
        self.assertFalse(get_station_id_obj('{PoPT-2.1.0-4}').didadit)
        self.assertFalse(get_station_id_obj('{PoPT-2.1.0-4D?}').knows_me)


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_dida_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def src(self, data=DATA, name='src.bin'):
        path = os.path.join(self.base, name)
        with open(path, 'wb') as fh:
            fh.write(data)
        os.utime(path, (time.time(), MTIME))
        return path

    def read(self, name='src.bin'):
        with open(os.path.join(self.dl, name), 'rb') as fh:
            return fh.read()

    def store(self):
        path = os.path.join(self.dl, guard.STORE_DIR)
        return sorted(os.listdir(path)) if os.path.isdir(path) else []

    def wire_types(self, lb, call):
        raw = b''.join(f for c, f in lb.wire_log if c == call)
        return [t for t, _m, _d in blocks(raw)]


def join_prep(conn):
    """ wait for the MD5/gzip worker of a sending DidaditMODE (it runs in a thread) """
    th = getattr(getattr(conn.ft_obj, 'class_protocol', None), '_info_thread', None)
    if th is not None:
        th.join(10)


class PrepLoopback(FtLoopback):
    def step(self):
        ret = super().step()
        join_prep(self.tx)
        return ret


class LossyLoopback(PrepLoopback):
    """ drops / doubles frames by their number (counted per direction) """

    def __init__(self, drop=(), double=(), direction='MD1TX', **kw):
        super().__init__(**kw)
        self.drop, self.double, self.direction = set(drop), set(double), direction
        self.count = 0

    def _move(self, src, dst):
        moved = False
        while src.tx_wire:
            frame = bytes(src.tx_wire[:self.frame_cut])
            del src.tx_wire[:self.frame_cut]
            moved = True
            if src.my_call_str == self.direction:
                self.count += 1
                if self.count in self.drop:
                    continue
                if self.count in self.double:
                    dst.rx_frame(frame)
            self.wire_log.append((src.my_call_str, frame))
            dst.rx_frame(frame)
        return moved


class TestLoopback(_Base):
    def run_pair(self, data=DATA, lb=None, **cfg):
        path = self.src(data)
        with ft_env(self.dl, **cfg):
            lb = lb or PrepLoopback(pac_len=256, max_frame=3)
            ft = lb.start_tx(path, 'DIDADIT')
            self.assertTrue(lb.run(20000))
        return lb, ft

    def test_transfer_md5_date(self):
        lb, ft = self.run_pair()
        self.assertEqual(self.read(), DATA)
        self.assertEqual(int(os.path.getmtime(os.path.join(self.dl, 'src.bin'))), MTIME)
        self.assertFalse(ft.class_protocol.abort)
        self.assertTrue(ft.class_protocol.engine.ok)
        tx_types = self.wire_types(lb, 'MD1TX')
        self.assertEqual(tx_types[0], dd.INFO)
        self.assertEqual(tx_types.count(dd.DATA), 5)            # 9000 / 2048
        self.assertEqual(tx_types[-1], dd.FIN)
        self.assertEqual(self.wire_types(lb, 'MD2RX'), [dd.START, dd.FINACK])
        self.assertEqual(lb.rx.qso_rx, b'')
        self.assertEqual(tree_files(self.dl), ['src.bin'])

    def test_gzip(self):
        lb, ft = self.run_pair(TEXT)
        self.assertEqual(self.read(), TEXT)
        self.assertTrue(ft.class_protocol.engine.compressed)
        sent = sum(len(f) for c, f in lb.wire_log if c == 'MD1TX')
        self.assertLess(sent, len(TEXT) // 3)

    def test_gzip_off(self):
        lb, ft = self.run_pair(TEXT, didadit_compress=False)
        self.assertEqual(self.read(), TEXT)
        self.assertFalse(ft.class_protocol.engine.compressed)

    def test_lost_frames_req(self):
        lb = LossyLoopback(drop=(5, 14), pac_len=256, max_frame=3)
        lb, ft = self.run_pair(lb=lb)
        self.assertEqual(self.read(), DATA)
        rx_types = self.wire_types(lb, 'MD2RX')
        self.assertIn(dd.REQ, rx_types)
        self.assertEqual(rx_types[-1], dd.FINACK)
        self.assertEqual(tree_files(self.dl), ['src.bin'])

    def test_doubled_frames(self):
        lb = LossyLoopback(double=(3, 9, 20), pac_len=256, max_frame=3)
        lb, ft = self.run_pair(lb=lb)
        self.assertEqual(self.read(), DATA)

    def test_lost_gzip_frame(self):
        lb = LossyLoopback(drop=(3,), pac_len=128, max_frame=3)
        lb, ft = self.run_pair(TEXT, lb=lb)
        self.assertEqual(self.read(), TEXT)

    def test_refused_by_policy(self):
        lb, ft = self.run_pair(rx_policy='never')
        self.assertFalse(os.path.exists(os.path.join(self.dl, 'src.bin')))
        self.assertTrue(ft.class_protocol.engine.refused)
        self.assertNotIn(dd.START, self.wire_types(lb, 'MD2RX'))
        self.assertIn(b'#ABORT#', b''.join(f for c, f in lb.wire_log if c == 'MD2RX'))

    def test_too_big(self):
        lb, ft = self.run_pair(rx_max_size_kb=1)
        self.assertEqual(tree_files(self.dl), [])
        self.assertTrue(ft.class_protocol.abort)


class TestForeign(_Base):
    """ blocks as a foreign station (OpenBCM) sends them """

    def pump(self, lb, n=6):
        out = b''
        for _ in range(n):
            lb.rx._ft_cron()
            out += bytes(lb.rx.tx_wire)
            lb.rx.tx_wire = bytearray()
        return out

    def info(self, data, name='bcm.txt', **extra):
        tags = dict(FILENAME=name, PATH='/etc/', SIZE=len(data), MD5=hashlib.md5(data).hexdigest(),
                    TIME=MTIME, BLOCKSIZE=4096, VERSION='0.9.1')
        tags.update(extra)
        return dd.build_block(dd.INFO, dd.text_block_data(tags.items()))

    def test_openbcm_sender_with_gap(self):
        data = TEXT[:5000]
        md5 = hashlib.md5(data).digest()
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'\r#DIDADIT#\r' + self.info(data))
            ans = self.pump(lb)
            self.assertTrue(ans.startswith(dd.OK_LINE))
            (typ, _m, start), = blocks(ans)
            self.assertEqual(typ, dd.START)
            tags = dd.parse_text(start)
            # the sender offers 4096, the receiver takes at most its own (no port: radio, 2048; R39 WinSTOP (4))
            self.assertEqual((tags['OFFSET'], tags['BLOCKSIZE']), ('0', '2048'))
            # 0..2000 and 3000..5000, the middle block lost
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(0, data[:2000]), md5))
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(3000, data[3000:]), md5))
            lb.inject_rx(dd.build_block(dd.FIN, md5=md5))
            (typ, _m, req), = blocks(self.pump(lb))
            self.assertEqual((typ, dd.unpack_req(req)), (dd.REQ, [(2000, 1000)]))
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(2000, data[2000:3000]), md5))
            lb.inject_rx(dd.build_block(dd.FIN, md5=md5))
            (typ, _m, _d), = blocks(self.pump(lb))
            self.assertEqual(typ, dd.FINACK)
            self.pump(lb)
        self.assertEqual(self.read('bcm.txt'), data)
        self.assertEqual(tree_files(self.dl), ['bcm.txt'])      # PATH ignored

    def test_md5_mismatch_not_stored(self):
        data = TEXT[:3000]
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'\r#DIDADIT#\r' + self.info(data, MD5='0' * 32))
            self.pump(lb)
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(0, data), b'0' * 16))
            lb.inject_rx(dd.build_block(dd.FIN, md5=b'0' * 16))
            (typ, _m, err), = blocks(self.pump(lb))
            self.assertEqual(typ, dd.ERR)
            self.assertTrue(err.startswith(b'102'))
            self.pump(lb)
        self.assertNotIn('bcm.txt', tree_files(self.dl))

    def test_bad_info(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'\r#DIDADIT#\r' + dd.build_block(dd.INFO, b'FILENAME=x\rSIZE=3\r'))
            ans = self.pump(lb)
            (typ, _m, err), = blocks(ans)
            self.assertEqual(typ, dd.ERR)
            self.assertTrue(err.startswith(b'202'))
            self.assertIsNone(lb.rx.ft_obj)

    def test_data_out_of_range(self):
        data = b'x' * 100
        md5 = hashlib.md5(data).digest()
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'\r#DIDADIT#\r' + self.info(data))
            self.pump(lb)
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(90, b'y' * 20), md5))
            types = [t for t, _m, _d in blocks(self.pump(lb))]
            self.assertEqual(types, [dd.ERR])
        self.assertNotIn('bcm.txt', tree_files(self.dl))

    def test_echo_and_chat(self):
        data = b'x' * 100
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'\r#DIDADIT#\r' + self.info(data, FEATURES='CHAT'))
            tags = dd.parse_text(blocks(self.pump(lb))[0][2])
            self.assertEqual(tags.get('FEATURES'), 'CHAT')
            lb.inject_rx(dd.build_block(dd.ECHOREQ, b'ping'))
            self.assertEqual(blocks(self.pump(lb)), [(dd.ECHOREP, None, b'ping')])
            lb.inject_rx(dd.build_block(dd.CHAT, b'hallo'))
            self.assertEqual(self.pump(lb), b'')
            lb.rx.ft_obj.ft_abort()
            self.pump(lb)

    def test_peer_abort_keeps_fragment(self):
        data = DATA[:6000]
        md5 = hashlib.md5(data).digest()
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'\r#DIDADIT#\r' + self.info(data, name='frag.bin'))
            self.pump(lb)
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(0, data[:2000]), md5))
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(4000, data[4000:]), md5))
            lb.inject_rx(dd.build_block(dd.ABORT))
            self.pump(lb)
            self.assertIsNone(lb.rx.ft_obj)
            parts = [f for f in self.store() if f.endswith('.popt-part')]
            self.assertEqual(len(parts), 1)
            self.assertEqual(os.path.getsize(os.path.join(self.dl, guard.STORE_DIR, parts[0])), 2000)
            # the same file again: START offers OFFSET=2000 with PARTMD5
            lb.inject_rx(b'\r#DIDADIT#\r' + self.info(data, name='frag.bin'))
            tags = dd.parse_text(blocks(self.pump(lb))[0][2])
            self.assertEqual(tags['OFFSET'], '2000')
            self.assertEqual(tags['PARTMD5'], hashlib.md5(data[:2000]).hexdigest())
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(2000, data[2000:]), md5))
            lb.inject_rx(dd.build_block(dd.FIN, md5=md5))
            self.assertEqual(blocks(self.pump(lb))[0][0], dd.FINACK)
            self.pump(lb)
        self.assertEqual(self.read('frag.bin'), data)
        self.assertEqual(self.store(), [])


class TestSender(_Base):
    """ PoPT sends, the test plays the receiver """

    def start(self, data=DATA, **cfg):
        path = self.src(data)
        self.env = ft_env(self.dl, **cfg)
        self.env.__enter__()
        self.addCleanup(self.env.__exit__, None, None, None)
        lb = FtLoopback(pac_len=256)
        ft = lb.start_tx(path, 'DIDADIT')
        return lb, ft

    def pump(self, lb, n=8):
        out = b''
        for _ in range(n):
            lb.tx._ft_cron()
            join_prep(lb.tx)
            out += bytes(lb.tx.tx_wire)
            lb.tx.tx_wire = bytearray()
        return out

    def test_info_and_resume_offset(self):
        lb, ft = self.start()
        out = self.pump(lb)
        self.assertTrue(out.startswith(dd.START_LINE))
        (typ, _m, info), = blocks(out)
        tags = dd.parse_text(info)
        self.assertEqual((typ, tags['FILENAME'], tags['SIZE']), (dd.INFO, 'src.bin', str(len(DATA))))
        self.assertEqual(tags['MD5'], hashlib.md5(DATA).hexdigest())
        self.assertEqual(tags['TIME'], str(MTIME))
        self.assertNotIn('COMPRESS', tags)                  # random data does not pack
        part = hashlib.md5(DATA[:3000]).hexdigest()
        lb.tx.rx_frame(dd.OK_LINE + dd.build_block(dd.START, b'OFFSET=3000\rPART_MD5=%s\rBLOCKSIZE=1024\r'
                                                   % part.encode()))
        got = [(t, d) for t, _m, d in blocks(self.pump(lb, 20))]
        offsets = [struct.unpack('<IH', d[:6]) for t, d in got if t == dd.DATA]
        self.assertEqual(offsets[0], (3000, 1024))
        self.assertEqual(sum(n for _o, n in offsets), len(DATA) - 3000)
        self.assertEqual(got[-1][0], dd.FIN)
        lb.tx.rx_frame(dd.build_block(dd.REQ, dd.pack_req([(4000, 100)]), md5=b'm' * 16))
        got = [(t, d) for t, _m, d in blocks(self.pump(lb))]
        self.assertEqual([t for t, _d in got], [dd.DATA, dd.FIN])
        self.assertEqual(got[0][1], dd.pack_data(4000, DATA[4000:4100]))
        lb.tx.rx_frame(dd.build_block(dd.FINACK, md5=b'm' * 16))
        self.pump(lb)
        self.assertTrue(ft.class_protocol.engine.ok)

    def test_partmd5_differs_sends_all(self):
        lb, ft = self.start()
        self.pump(lb)
        lb.tx.rx_frame(dd.OK_LINE + dd.build_block(dd.START, b'OFFSET=3000\rPARTMD5=%s\r' % (b'0' * 32)))
        offsets = [struct.unpack('<I', d[:4])[0] for t, _m, d in blocks(self.pump(lb, 20)) if t == dd.DATA]
        self.assertEqual(offsets[0], 0)
        ft.ft_abort()

    def test_refused(self):
        lb, ft = self.start()
        self.pump(lb)
        lb.tx.rx_frame(dd.ABORT_LINE)
        self.pump(lb)
        self.assertTrue(ft.class_protocol.engine.refused)
        self.assertIsNone(lb.tx.ft_obj)

    def test_bad_req(self):
        lb, ft = self.start()
        self.pump(lb)
        lb.tx.rx_frame(dd.OK_LINE + dd.build_block(dd.START, b'OFFSET=0\r'))
        self.pump(lb, 20)
        lb.tx.rx_frame(dd.build_block(dd.REQ, dd.pack_req([(8000, 5000)]), md5=b'm' * 16))
        self.assertEqual(blocks(self.pump(lb))[0][0], dd.ERR)
        self.assertTrue(ft.class_protocol.abort)

    def test_fin_repeated_then_abort(self):
        clock = Clock()
        with mock.patch.object(dd, '_now', clock):
            lb, ft = self.start(didadit_timeout_s=30)
            self.pump(lb)
            lb.tx.rx_frame(dd.OK_LINE + dd.build_block(dd.START, b'OFFSET=0\r'))
            self.pump(lb, 20)
            seen = []
            for _ in range(6 * 32):
                clock.t += 1
                seen += [t for t, _m, _d in blocks(self.pump(lb, 1))]
            self.assertEqual(seen.count(dd.FIN), dd.RETRIES)
            self.assertEqual(seen[-1], dd.ABORT)
            self.assertTrue(ft.class_protocol.abort)

    def test_local_abort_sends_abort_block(self):
        lb, ft = self.start()
        self.pump(lb)
        lb.tx.rx_frame(dd.OK_LINE + dd.build_block(dd.START, b'OFFSET=0\r'))
        self.pump(lb, 2)
        ft.ft_abort()
        out = self.pump(lb)
        self.assertIn((dd.ABORT, hashlib.md5(DATA).digest(), b''), blocks(out))


class TestReviewR19(_Base):
    """ R19 review (REVIEW_R19B_SEC): M1, M2, S1-S5 """

    def pump_rx(self, lb, n=6):
        out = b''
        for _ in range(n):
            lb.rx._ft_cron()
            out += bytes(lb.rx.tx_wire)
            lb.rx.tx_wire = bytearray()
        return out

    def pump_rx_answer(self, lb, timeout=10.0):
        """ pump until the receiver answers: the check runs in a worker, which is slow on a busy machine """
        out = b''
        end = time.monotonic() + timeout
        while not blocks(out) and time.monotonic() < end:
            out += self.pump_rx(lb, n=1)
            if not blocks(out):
                time.sleep(0.005)
        return out

    def info_block(self, **tags):
        base = dict(FILENAME='a.bin', SIZE='100', MD5='0' * 32)
        base.update(tags)
        return dd.build_block(dd.INFO, dd.text_block_data(base.items()))

    def test_m1_superscript_digits(self):
        self.assertIsNone(dd.uint('\u00b2'))
        self.assertIsNone(dd.uint('12345678901'))
        self.assertIsNone(dd.uint(str(2 ** 32)))
        self.assertEqual(dd.uint('4294967295'), 2 ** 32 - 1)
        for tags in (dict(COMPRESS='gzip,\u00b2'), dict(SIZE='\u00b3'), dict(BLOCKSIZE='\u00b9'),
                     dict(TIME='\u00b2'), dict(SIZE=str(2 ** 32)), dict(COMPRESS='gzip,' + '9' * 30)):
            with ft_env(self.dl):
                lb = FtLoopback()
                lb.inject_rx(b'\r#DIDADIT#\r' + self.info_block(**tags))
                self.pump_rx(lb)            # no exception may leave the port thread
                if lb.rx.ft_obj is not None:
                    lb.rx.ft_obj.ft_abort()
                    self.pump_rx(lb)

    def test_m1_engine_error_never_leaves_mode(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'\r#DIDADIT#\r' + self.info_block())
            self.pump_rx(lb)
            ft = lb.rx.ft_obj
            with mock.patch.object(ft.class_protocol.engine, '_on_block', side_effect=RuntimeError('boom')):
                lb.inject_rx(dd.build_block(dd.FIN, md5=bytes(16)))
                self.pump_rx(lb)            # caught in DidaditMODE.mode_run
            self.assertIsNone(lb.rx.ft_obj)

    def test_m2_req_bounded(self):
        path = self.src(DATA)
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=256)
            ft = lb.start_tx(path, 'DIDADIT')
            pump = TestSender.pump
            pump(self, lb)
            lb.tx.rx_frame(dd.OK_LINE + dd.build_block(dd.START, b'OFFSET=0\rBLOCKSIZE=64\r'))
            pump(self, lb, 4)
            eng = ft.class_protocol.engine
            whole = [(0, len(DATA))] * dd.MAX_REQ
            for _ in range(3):              # the same REQ again and again: never adds up
                lb.tx.rx_frame(dd.build_block(dd.REQ, dd.pack_req(whole), md5=bytes(16)))
                pump(self, lb, 1)
                self.assertEqual(len(eng._queue), 1)
                self.assertLessEqual(sum(n for _o, n in eng._queue), len(DATA))
            many = [(i, 1) for i in range(dd.MAX_REQ + 1)]
            lb.tx.rx_frame(dd.build_block(dd.REQ, dd.pack_req(many), md5=bytes(16)))
            pump(self, lb, 1)
            self.assertTrue(eng.done)
            self.assertEqual(eng.error, 'bad REQ')

    def test_m2_req_rounds_limited(self):
        path = self.src(DATA)
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=256)
            ft = lb.start_tx(path, 'DIDADIT')
            TestSender.pump(self, lb)
            lb.tx.rx_frame(dd.OK_LINE + dd.build_block(dd.START, b'OFFSET=0\r'))
            eng = ft.class_protocol.engine
            for _ in range(dd.MAX_REQ_ROUNDS + 1):
                TestSender.pump(self, lb, 20)
                lb.tx.rx_frame(dd.build_block(dd.REQ, dd.pack_req([(0, 10)]), md5=bytes(16)))
            TestSender.pump(self, lb, 1)
            self.assertTrue(eng.done)
            self.assertEqual(eng.error, 'REQ rounds')

    def test_s1_parser_bounded(self):
        p = dd.BlockParser()
        p.feed(dd.FEND + b'\x01' * (dd.MAX_RAW + 10))
        self.assertEqual(p.blocks(), [])
        self.assertLessEqual(len(p.buf), dd.MAX_RAW)
        p.feed(b'\x02' * 100 + dd.FEND + dd.build_block(dd.CHAT, b'ok'))
        self.assertEqual(p.blocks(), [(dd.CHAT, None, b'ok')])       # rest of the long one dropped
        p.feed(b'text without any FEND' * 1000)
        p.blocks()
        self.assertEqual(len(p.buf), 0)
        # many small feeds of one block: linear (no search from the start each time)
        p = dd.BlockParser()
        blk = dd.build_block(dd.DATA, dd.pack_data(0, b'z' * 4000), bytes(16))
        for i in range(0, len(blk) - 1):
            p.feed(blk[i:i + 1])
            self.assertEqual(p.blocks(), [])
        p.feed(blk[-1:])
        self.assertEqual(len(p.blocks()), 1)

    def test_s1_ok_text_bounded(self):
        eng = dd.DidaditEngine(mock.Mock(log_prefix=lambda: 'T'))
        eng.state = 'WAIT_OK'
        eng.tx = True
        for _ in range(100):
            eng.feed(b'x' * 1000)
        self.assertLessEqual(len(eng._text), dd.MAX_TEXT)
        self.assertEqual(eng._idle, 0.0)

    def test_s1_bytes_do_not_reset_timer(self):
        eng = dd.DidaditEngine(mock.Mock(log_prefix=lambda: 'T'))
        eng.start_rx()
        eng._idle = 50.0
        eng.feed(b'junk' * 10)
        self.assertEqual(eng._idle, 50.0)

    def test_s2_ranges_gaps_limited(self):
        r = dd.Ranges(10 ** 6)
        for i in range(dd.MAX_GAPS):
            self.assertTrue(r.add(i * 10, 1))
        self.assertFalse(r.add(dd.MAX_GAPS * 10 + 5, 1))
        self.assertTrue(r.add(1, 9))                    # merging is always possible
        self.assertEqual(r.have[0], (0, 11))

    def test_s3_req_offsets_32bit(self):
        self.assertIsNone(dd.merge_ranges([(2 ** 32 - 1, 2)], 2 ** 32 - 1))
        self.assertIsNone(dd.merge_ranges([(5, 0)], 100))
        self.assertEqual(dd.merge_ranges([(10, 5), (0, 4), (3, 9)], 100), [(0, 15)])

    def test_s4_gzip_bomb_and_tail(self):
        data = b'A' * 50000
        packed = gzip.compress(data, 9, mtime=0)
        md5 = hashlib.md5(data).digest()
        for announced, extra, ok in ((len(data), b'', True), (1000, b'', False), (len(data), b'garbage', False)):
            shutil.rmtree(self.dl)
            os.makedirs(self.dl)
            stream = packed + extra
            with ft_env(self.dl):
                lb = FtLoopback()
                tags = dict(FILENAME='bomb.txt', SIZE=announced, MD5=hashlib.md5(data).hexdigest(),
                            COMPRESS=f"gzip,{len(stream)}")
                lb.inject_rx(b'\r#DIDADIT#\r' + dd.build_block(dd.INFO, dd.text_block_data(tags.items())))
                self.pump_rx(lb)
                for o in range(0, len(stream), 2048):
                    lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(o, stream[o:o + 2048]), md5))
                lb.inject_rx(dd.build_block(dd.FIN, md5=md5))
                ans = [t for t, _m, _d in blocks(self.pump_rx_answer(lb))]
                self.pump_rx(lb)
            self.assertEqual(ans, [dd.FINACK] if ok else [dd.ERR], (announced, extra))
            self.assertEqual(os.path.exists(os.path.join(self.dl, 'bomb.txt')), ok)
            if ok:
                self.assertEqual(self.read('bomb.txt'), data)

    def test_fuzz_all_block_types(self):
        rnd = random.Random(1234)
        types = list(range(0, 16)) + [0xFFFF]
        for state_maker in ('rx_info', 'rx_recv', 'tx_wait_start', 'tx_send'):
            for n in range(60):
                shutil.rmtree(self.dl)
                os.makedirs(self.dl)
                with ft_env(self.dl):
                    lb = FtLoopback(pac_len=256)
                    if state_maker.startswith('rx'):
                        lb.inject_rx(b'\r#DIDADIT#\r' + (self.info_block() if state_maker == 'rx_recv' else b''))
                        self.pump_rx(lb)
                        side, feed = lb.rx, lb.inject_rx
                    else:
                        ft = lb.start_tx(self.src(DATA[:3000]), 'DIDADIT')
                        TestSender.pump(self, lb)
                        if state_maker == 'tx_send':
                            lb.tx.rx_frame(dd.OK_LINE + dd.build_block(dd.START, b'OFFSET=0\r'))
                        side, feed = lb.tx, lb.tx.rx_frame
                    for _ in range(8):
                        typ = rnd.choice(types)
                        body = bytes(rnd.getrandbits(8) for _ in range(rnd.choice((0, 1, 6, 8, 16, 40, 300))))
                        if rnd.random() < 0.3:
                            body = dd.text_block_data([(rnd.choice(('SIZE', 'OFFSET', 'BLOCKSIZE', 'COMPRESS',
                                                                    'MD5', 'PARTMD5', 'TIME')),
                                                        rnd.choice(('\u00b2', '-1', '99999999999', 'gzip,\u00b3',
                                                                    'x' * 40, '0', '4294967296')))])
                        md5 = bytes(16) if rnd.random() < 0.7 else None
                        feed(dd.build_block(typ, body, md5))
                        if side is lb.rx:
                            self.pump_rx(lb, 2)
                        else:
                            TestSender.pump(self, lb, 2)
                    if side.ft_obj is not None:
                        side.ft_obj.ft_abort()
                        self.pump_rx(lb, 2) if side is lb.rx else TestSender.pump(self, lb, 2)


class TestReviewR19e(_Base):
    def test_echo_does_not_reset_timer(self):
        eng = dd.DidaditEngine(mock.Mock(log_prefix=lambda: 'T'))
        eng.start_rx()
        eng._idle = 50.0
        eng.feed(dd.build_block(dd.ECHOREQ, b'ping'))
        self.assertEqual(eng._idle, 50.0)

    def test_rnr_pause_armed_on_data(self):
        data = DATA[:3000]
        md5 = hashlib.md5(data).digest()
        with ft_env(self.dl):
            lb = FtLoopback()
            tags = dict(FILENAME='r.bin', SIZE=len(data), MD5=hashlib.md5(data).hexdigest())
            lb.inject_rx(b'\r#DIDADIT#\r' + dd.build_block(dd.INFO, dd.text_block_data(tags.items())))
            for _ in range(3):
                lb.rx._ft_cron()
            ft = lb.rx.ft_obj
            self.assertFalse(ft.can_rnr)
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(0, data[:1000]), md5))
            lb.rx._ft_cron()
            self.assertTrue(ft.can_rnr)
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(1000, data[1000:]), md5))
            lb.inject_rx(dd.build_block(dd.FIN, md5=md5))
            for _ in range(3):
                lb.rx._ft_cron()
            self.assertFalse(ft.can_rnr)


class TestReviewR19f(_Base):
    """ FT-S10: an RNR pause set by ft_rnr is taken back when the transfer ends """

    def start(self, lb, data):
        tags = dict(FILENAME='r.bin', SIZE=len(data), MD5=hashlib.md5(data).hexdigest())
        lb.inject_rx(b'\r#DIDADIT#\r' + dd.build_block(dd.INFO, dd.text_block_data(tags.items())))
        for _ in range(3):
            lb.rx._ft_cron()
        ft = lb.rx.ft_obj
        ft.param_wait = 5
        ft.last_tx = time.time() + 100      # another station is sending: ft_rnr pauses
        return ft

    def test_end_in_same_pass_releases_rnr(self):
        data = DATA[:3000]
        md5 = hashlib.md5(data).digest()
        with ft_env(self.dl):
            lb = FtLoopback()
            ft = self.start(lb, data)
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(0, data[:1000]), md5))
            lb.rx._ft_cron()                # can_rnr armed
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(1000, data[1000:]), md5)
                         + dd.build_block(dd.FIN, md5=md5))
            lb.rx._ft_cron()                # RNR set, the engine is done in the same pass
            self.assertTrue(lb.rx.is_RNR)
            for _ in range(10):
                if ft.done:
                    break
                lb.step()                   # FINACK leaves the TX buffer, then the transfer ends
            self.assertTrue(ft.done)
            self.assertFalse(lb.rx.is_RNR)  # nobody else would take it back
            lb.rx._ft_cron()
            self.assertIsNone(lb.rx.ft_obj)
            self.assertFalse(lb.rx.is_RNR)

    def test_rnr_of_the_operator_stays(self):
        data = DATA[:3000]
        md5 = hashlib.md5(data).digest()
        with ft_env(self.dl):
            lb = FtLoopback()
            ft = self.start(lb, data)
            ft.can_rnr = True
            lb.rx.is_RNR = True             # set by hand before: not ours
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(0, data), md5) + dd.build_block(dd.FIN, md5=md5))
            ft.ft_crone()
            ft.ft_end()
            self.assertTrue(lb.rx.is_RNR)

    def test_abort_releases_rnr(self):
        data = DATA[:3000]
        md5 = hashlib.md5(data).digest()
        with ft_env(self.dl):
            lb = FtLoopback()
            ft = self.start(lb, data)
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(0, data[:1000]), md5))
            lb.rx._ft_cron()
            lb.rx._ft_cron()
            self.assertTrue(lb.rx.is_RNR)
            ft.ft_abort()
            self.assertFalse(lb.rx.is_RNR)


class TestCheckThread(_Base):
    """ NIT R19: MD5 and gunzip at the end of a DIDADIT RX run in a worker thread, not in the port thread """

    def setUp(self):
        super().setUp()
        self.release = threading.Event()
        self.threads = []
        real = ftm.DidaditMODE._rx_check
        test = self

        def gated(mode, rx_file, info, compressed):
            test.threads.append(threading.current_thread())
            while not test.release.wait(0.01):
                mode._check_point()             # what the real loops do between two pieces
            return real(mode, rx_file, info, compressed)
        for patch in (mock.patch.object(ftm.DidaditMODE, '_rx_check', gated),
                      mock.patch.object(ftm, 'CHECK_WAIT_S', 0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.release.set)

    def start(self, lb, data, gz=False):
        payload = gzip.compress(data, 9, mtime=0) if gz else data
        tags = dict(FILENAME='c.bin', SIZE=len(data), MD5=hashlib.md5(data).hexdigest())
        if gz:
            tags['COMPRESS'] = f"gzip,{len(payload)}"
        lb.inject_rx(b'\r#DIDADIT#\r' + dd.build_block(dd.INFO, dd.text_block_data(tags.items())))
        for _ in range(3):
            lb.rx._ft_cron()
        md5 = hashlib.md5(data).digest()
        for off in range(0, len(payload), 1024):
            lb.inject_rx(dd.build_block(dd.DATA, dd.pack_data(off, payload[off:off + 1024]), md5))
        lb.inject_rx(dd.build_block(dd.FIN, md5=md5))
        for _ in range(3):
            lb.rx._ft_cron()
            if lb.rx.ft_obj.class_protocol.engine.state != 'RECV':
                break
        return lb.rx.ft_obj, md5

    def rx_types(self, lb):
        return [t for t, _m, _d in blocks(bytes(lb.rx.tx_wire))]

    def test_check_in_worker_then_finack(self):
        for gz in (False, True):
            with ft_env(self.dl):
                lb = FtLoopback()
                ft, md5 = self.start(lb, TEXT, gz)
                eng = ft.class_protocol.engine
                self.assertEqual(eng.compressed, gz)
                self.assertEqual(eng.state, 'CHECK')
                self.assertIsNot(self.threads[-1], threading.main_thread())
                self.assertNotIn(dd.FINACK, self.rx_types(lb))
                lb.inject_rx(dd.build_block(dd.FIN, md5=md5))       # sender repeats FIN: no error
                ft._activity_at = 0
                lb.rx._ft_cron()
                self.assertEqual(eng.state, 'CHECK')
                self.assertGreater(ft._activity_at, 0)               # checking counts as progress
                self.release.set()
                for _ in range(200):
                    lb.rx._ft_cron()
                    if eng.done:
                        break
                    time.sleep(0.005)
                self.assertTrue(eng.ok, gz)
                self.assertEqual(self.rx_types(lb)[-1], dd.FINACK)
                self.assertNotIn(dd.ERR, self.rx_types(lb))
            self.assertEqual(self.read('c.bin'), TEXT)
            os.remove(os.path.join(self.dl, 'c.bin'))
            self.release.clear()

    def test_local_abort_stops_worker(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            ft, _md5 = self.start(lb, TEXT, gz=True)
            mode = ft.class_protocol
            thread = mode._check_thread
            self.assertTrue(thread.is_alive())
            ft.ft_abort()
            self.assertFalse(thread.is_alive())
            self.assertIsNone(mode._check_thread)
            self.assertEqual(mode._check_result, 'cancelled')
        self.assertFalse(os.path.exists(os.path.join(self.dl, 'c.bin')))
        self.assertEqual([n for n in self.store() if n.endswith('.json')], [])    # half unpacked: no resume

    def test_worker_that_does_not_stop_in_time(self):
        # R22c NIT-4: the port thread waits only CHECK_STOP_S; the worker keeps the file and forgets it itself
        hold = threading.Event()
        self.addCleanup(hold.set)

        def stuck(mode, rx_file, info, compressed):
            hold.wait(5)                    # a long piece without a check point
            mode._check_point()
            return ''
        with mock.patch.object(ftm.DidaditMODE, '_rx_check', stuck), ft_env(self.dl):
            lb = FtLoopback()
            ft, _md5 = self.start(lb, TEXT, gz=True)
            mode = ft.class_protocol
            thread, rx_file = mode._check_thread, mode.file
            began = time.monotonic()
            ft.ft_abort()
            self.assertLess(time.monotonic() - began, 2.0)
            self.assertTrue(thread.is_alive())
            self.assertIsNone(mode.file)                        # nothing in the port thread touches it now
            self.assertIsNotNone(rx_file._fh)
            hold.set()
            thread.join(5)
            self.assertEqual(mode._check_result, 'cancelled')
            self.assertIsNone(rx_file._fh)                      # closed by the worker
        self.assertFalse(os.path.exists(os.path.join(self.dl, 'c.bin')))
        self.assertEqual([n for n in self.store() if n.endswith('.json')], [])    # never continued

    def test_peer_abort_stops_worker(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            ft, md5 = self.start(lb, TEXT)
            thread = ft.class_protocol._check_thread
            lb.inject_rx(dd.build_block(dd.ABORT, md5=md5))
            lb.rx._ft_cron()
            self.assertFalse(thread.is_alive())
            self.assertTrue(ft.class_protocol.engine.done)
        self.assertFalse(os.path.exists(os.path.join(self.dl, 'c.bin')))

    def test_small_file_without_check_state(self):
        self.release.set()
        with mock.patch.object(ftm, 'CHECK_WAIT_S', 5):
            with ft_env(self.dl):
                lb = FtLoopback()
                ft, _md5 = self.start(lb, DATA[:500])
                self.assertTrue(ft.class_protocol.engine.ok)     # done within CHECK_WAIT_S, same pass
        self.assertEqual(self.read('c.bin'), DATA[:500])


class TestFtF1(_Base):
    """ Testwache FT-F1 (radio channel, 1200 Bd): one DATA block takes longer than the timeout; before, the
        receiver repeated its START in the middle of the block and the sender ended with ERR 100 """
    pump = TestForeign.pump
    info = TestForeign.info

    def test_growing_block_keeps_the_receiver_waiting(self):
        data = TEXT[:2000]
        md5 = hashlib.md5(data).digest()
        clock = Clock()
        with mock.patch.object(dd, '_now', clock), ft_env(self.dl, didadit_timeout_s=30):
            lb = FtLoopback()
            lb.inject_rx(b'\r#DIDADIT#\r' + self.info(data))
            self.pump(lb)
            blk = dd.build_block(dd.DATA, dd.pack_data(0, data), md5)
            out = b''
            for i in range(0, len(blk), 128):               # 128 bytes every 10 s: the block takes > 150 s
                lb.inject_rx(blk[i:i + 128])
                for _ in range(10):
                    clock.t += 1
                    out += self.pump(lb, 1)
            self.assertEqual(blocks(out), [])               # no START repeated, no ERR
            lb.inject_rx(dd.build_block(dd.FIN, md5=md5))
            (typ, _m, _d), = blocks(self.pump(lb))
            self.assertEqual(typ, dd.FINACK)
            self.pump(lb)
        self.assertEqual(self.read('bcm.txt'), data)

    def test_text_does_not_keep_the_receiver_waiting(self):
        """ only a block in progress counts: plain text (no FEND) does not stop the timeout """
        data = TEXT[:2000]
        clock = Clock()
        with mock.patch.object(dd, '_now', clock), ft_env(self.dl, didadit_timeout_s=30):
            lb = FtLoopback()
            lb.inject_rx(b'\r#DIDADIT#\r' + self.info(data))
            self.pump(lb)
            out = b''
            for _ in range(5):
                lb.inject_rx(b'73 de MD2RX\r')
                for _ in range(10):
                    clock.t += 1
                    out += self.pump(lb, 1)
            self.assertIn(dd.START, [t for t, _m, _d in blocks(out)])   # repeated after 30 s

    def test_engine_counts_only_growth_in_recv(self):
        eng = dd.DidaditEngine(mock.Mock(log_prefix=lambda: 'T'))
        eng.start_rx()
        eng._idle = 50.0
        eng.feed(dd.FEND + b'\x04\x00abc')                   # WAIT_INFO: a block in progress is no answer
        self.assertEqual(eng._idle, 50.0)
        eng.state = 'RECV'
        eng.feed(b'def')
        self.assertEqual(eng._idle, 0.0)
        eng._idle = 50.0
        eng.feed(b'')                                       # no growth
        self.assertEqual(eng._idle, 50.0)

    def _stuck_in_block(self, lb, clock, n, heard=False, unacked=0):
        """ n s with no byte of the block in progress; heard: a frame of the peer's L2 every second """
        lb.rx.get_unACK_buff_len = unacked
        out = b''
        for _ in range(n):
            clock.t += 1
            if heard:
                lb.rx.rx_frame_count = getattr(lb.rx, 'rx_frame_count', 0) + 1
            out += self.pump(lb, 1)
        return [t for t, _m, _d in blocks(out)]

    def _in_block(self, lb, data):
        lb.inject_rx(b'\r#DIDADIT#\r' + self.info(data))
        self.pump(lb)
        blk = dd.build_block(dd.DATA, dd.pack_data(0, data), hashlib.md5(data).digest())
        lb.inject_rx(blk[:300])                             # the block has started, the rest is on the way
        self.pump(lb)

    def test_peer_l2_frames_hold_the_timer(self):
        """ FT-F2 for DIDADIT (Testwache long run r41, digi seeds 8/10/11): over the lossy digi no I frame for up
            to ~120 s while the sender's L2 polls and repeats; the receiver ended in RECV, 4096 of 6000 byte """
        data = TEXT[:2000]
        clock = Clock()
        with mock.patch.object(dd, '_now', clock), ft_env(self.dl, didadit_timeout_s=30):
            lb = FtLoopback()
            self._in_block(lb, data)
            self.assertEqual(self._stuck_in_block(lb, clock, 80, heard=True), [])
            self.assertIn(dd.START, self._stuck_in_block(lb, clock, 40))       # quiet link: repeated as before
            lb.rx.ft_obj.ft_abort()

    def test_l2_frames_hold_the_timer_at_most_heard_max(self):
        data = TEXT[:2000]
        clock = Clock()
        with mock.patch.object(dd, '_now', clock), ft_env(self.dl, didadit_timeout_s=30):
            lb = FtLoopback()
            self._in_block(lb, data)
            cap = 30 * dd.HEARD_MAX
            self.assertEqual(self._stuck_in_block(lb, clock, cap - 5, heard=True), [])
            self.assertIn(dd.START, self._stuck_in_block(lb, clock, 45, heard=True))
            lb.rx.ft_obj.ft_abort()

    def test_own_unacked_frames_hold_the_timer(self):
        data = TEXT[:2000]
        clock = Clock()
        with mock.patch.object(dd, '_now', clock), ft_env(self.dl, didadit_timeout_s=30):
            lb = FtLoopback()
            self._in_block(lb, data)
            self.assertEqual(self._stuck_in_block(lb, clock, 80, unacked=1), [])
            self.assertIn(dd.START, self._stuck_in_block(lb, clock, 40))
            lb.rx.ft_obj.ft_abort()

    def test_unacked_forever_holds_at_most_heard_max(self):
        """ Security review FT-F2 S1: RNR or no N(R) forever (unACK stays 1): the hold ends after HEARD_MAX
            timeouts without DIDADIT bytes, then START is repeated as on a quiet link """
        data = TEXT[:2000]
        clock = Clock()
        with mock.patch.object(dd, '_now', clock), ft_env(self.dl, didadit_timeout_s=30):
            lb = FtLoopback()
            self._in_block(lb, data)
            cap = 30 * dd.HEARD_MAX
            self.assertEqual(self._stuck_in_block(lb, clock, cap - 5, unacked=1), [])
            self.assertIn(dd.START, self._stuck_in_block(lb, clock, 40, unacked=1))
            lb.rx.ft_obj.ft_abort()

    def test_repeats_do_not_stretch_the_holds(self):
        """ S2: our START repeats do not reset the time without bytes: holds, five repeats, abort; before, each
            repeat started HEARD_MAX timeouts of hold again (24 timeouts) """
        data = TEXT[:2000]
        clock = Clock()
        with mock.patch.object(dd, '_now', clock), ft_env(self.dl, didadit_timeout_s=30):
            lb = FtLoopback()
            self._in_block(lb, data)
            bound = 30 * dd.HEARD_MAX + 31 * (dd.RETRIES + 1) + 5     # a timeout fires after Tc + 1 tick
            with self.assertLogs('PoPT', level='WARNING'):
                typs = self._stuck_in_block(lb, clock, bound, heard=True, unacked=1)
        self.assertEqual(typs.count(dd.START), dd.RETRIES)
        self.assertEqual(typs[-1], dd.ABORT)

    def test_repeated_block_is_no_progress(self):
        """ S1 (last point): a peer that repeats the same valid DATA block keeps the timer going (the block grows)
            but makes no progress: after STALL_MAX timeouts the transfer ends """
        data = TEXT[:2000]
        clock = Clock()
        with mock.patch.object(dd, '_now', clock), ft_env(self.dl, didadit_timeout_s=30):
            lb = FtLoopback()
            lb.inject_rx(b'\r#DIDADIT#\r' + self.info(data))
            self.pump(lb)
            blk = dd.build_block(dd.DATA, dd.pack_data(0, data), hashlib.md5(data).digest())
            typs = []
            with self.assertLogs('PoPT', level='WARNING'):
                for _ in range(dd.STALL_MAX * 30 // 20 + 3):
                    lb.inject_rx(blk)                       # the whole file, again and again, never FIN
                    typs += self._stuck_in_block(lb, clock, 20)
                    if dd.ABORT in typs:
                        break
            self.assertEqual(typs[-1], dd.ABORT)
            self.assertGreaterEqual(clock.t - 1000.0, 30 * (dd.STALL_MAX - 1))

    def test_parser_pending_needs_the_type(self):
        p = dd.BlockParser()
        p.feed(dd.build_block(dd.START, b'OFFSET=0\r') + b'73 de MD2RX')     # text after the closing FEND
        self.assertEqual(len(p.blocks()), 1)
        self.assertEqual(p.pending(dd.DATA), 0)
        p.feed(dd.FEND + b'\x04\x00xyz')
        p.blocks()
        self.assertEqual(p.pending(dd.DATA), 6)
        self.assertEqual(p.pending(dd.FIN), 0)


class TestFtF1Sender(_Base):
    start = TestSender.start
    pump = TestSender.pump

    def test_start_repeated_while_sending_is_ignored(self):
        lb, ft = self.start()
        self.pump(lb)
        lb.tx.rx_frame(dd.OK_LINE + dd.build_block(dd.START, b'OFFSET=0\r'))
        self.pump(lb, 2)
        self.assertEqual(ft.class_protocol.engine.state, 'SEND')
        lb.tx.rx_frame(dd.build_block(dd.START, b'OFFSET=0\r'))      # the receiver's timeout ran out
        got = [t for t, _m, _d in blocks(self.pump(lb, 20))]
        self.assertNotIn(dd.ERR, got)
        self.assertEqual(got[-1], dd.FIN)
        lb.tx.rx_frame(dd.build_block(dd.FINACK, md5=b'm' * 16))
        self.pump(lb)
        self.assertTrue(ft.class_protocol.engine.ok)


class TestYappEarlyEnd(_Base):
    """ R19 S5: YAPP EF before all announced bytes -> CN, no AF, the partial file stays """

    def test_early_ef(self):
        from ax25.ax25_ft.ft_yapp import enc_hd, enc_dt, enc_ack, enc_cn
        from ft_loopback import yapp_frame
        with ft_env(self.dl):
            lb = FtLoopback()
            out = b''
            for pkt in (b'\x05\x01', enc_hd('e.bin', 500, None), enc_dt(b'x' * 100, False), b'\x03\x01'):
                lb.inject_rx(pkt)
                for _ in range(3):
                    lb.rx._ft_cron()
                    out += bytes(lb.rx.tx_wire)
                    lb.rx.tx_wire = bytearray()
            self.assertNotIn(enc_ack('AF'), out)
            self.assertIn(enc_cn('Incomplete file'), out)
            self.assertFalse(os.path.exists(os.path.join(self.dl, 'e.bin')))


if __name__ == '__main__':
    unittest.main()
