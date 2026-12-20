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
import time
import unittest
from unittest import mock

from ax25.ax25_ft import ft_didadit as dd
from ax25.ax25_ft import ft_rx_guard as guard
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
            self.assertEqual((tags['OFFSET'], tags['BLOCKSIZE']), ('0', '4096'))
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


if __name__ == '__main__':
    unittest.main()
