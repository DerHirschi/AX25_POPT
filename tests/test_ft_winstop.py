"""
WinSTOP points of the file transfer (planung/WINSTOP_ANALYSE.md, DEV-FileTransfer R39):
(1) DIDADIT compression types (ft_compress: gzip, LZH, LZMA; unknown names ignored).
(2) DIDADIT continues an AutoBIN fragment, the last bytes again (reconnect text).
(3) YAPP resume only for the same file: the 256 bytes sent again must match the fragment.
(4) DIDADIT block size and timeout per port kind (radio/IP; 'Port counts as' sets it per port).
Call signs MD<n>xxx, no data/ of the checkout, no ports.
"""
import hashlib
import os
import random
import shutil
import tempfile
import time
import unittest

from ax25.ax25_ft import ft_compress as fc
from ax25.ax25_ft import ft_didadit as dd
from ax25.ax25_ft import ft_rx_guard as guard
from ax25.ax25_ft.ft_bin import build_bin_header
from ax25.ax25_ft.ft_yapp import enc_hd, enc_dt, enc_cn, enc_re, SI, EF, ET, RESUME_BACK
from fnc.crc_fnc import get_crc
from cfg.ft_cfg import didadit_link_cfg, normalize_ft_cfg
from ft_loopback import FtLoopback, ft_env

_rnd = random.Random(815)
DATA = bytes(_rnd.getrandbits(8) for _ in range(9000))
TEXT = b''.join(b'Zeile %05d: MD1TX de MD2RX - WinSTOP Test\r\n' % i for i in range(400))
MTIME = 1700000000


def blocks(raw: bytes):
    p = dd.BlockParser()
    p.feed(raw)
    return p.blocks()


class PrepLoopback(FtLoopback):
    """ waits for the worker threads of DidaditMODE: MD5/gzip of the sender, and the file check (unpacking) of the
        receiver. The port thread waits only CHECK_WAIT_S for the check; without this join run() turned over idle
        steps while it ran - under load more than 20000 (flake LZH, KOORDINATION>TESTWACHE-52) """

    def step(self):
        ret = super().step()
        for side, name in ((self.tx, '_info_thread'), (self.rx, '_check_thread')):
            th = getattr(getattr(side.ft_obj, 'class_protocol', None), name, None)
            if th is not None:
                th.join(10)
        return ret


class FakePort:
    def __init__(self, typ, nr=1, **extra):
        self._cfg = dict(parm_PortTyp=typ, parm_PortNr=nr, **extra)

    def port_get_port_cfg(self):
        return dict(self._cfg)


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_winstop_')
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

    def env(self, **cfg):
        env = ft_env(self.dl, **cfg)
        env.__enter__()
        self.addCleanup(env.__exit__, None, None, None)


class TestLinkCfg(unittest.TestCase):
    """ (4) WinSTOP: DIDADIT block size / timeout for Afu and CB apart - here radio / IP / per port """

    def test_defaults_by_port_kind(self):
        cfg = normalize_ft_cfg({})
        self.assertEqual(didadit_link_cfg(cfg, dict(parm_PortTyp='KISSSER', parm_PortNr=0)), (2048, 120))
        self.assertEqual(didadit_link_cfg(cfg, dict(parm_PortTyp='AXIP', parm_PortNr=1)), (4096, 60))
        self.assertEqual(didadit_link_cfg(cfg, None), (2048, 120))          # no port: radio

    def test_port_counts_as_wins_over_type(self):
        cfg = normalize_ft_cfg({})
        self.assertEqual(didadit_link_cfg(cfg, dict(parm_PortTyp='KISSTCP', parm_PortNr=2, parm_port_kind='ip')),
                         (4096, 60))

    def test_bad_values_fall_back(self):
        cfg = normalize_ft_cfg(dict(didadit_blocksize=10, didadit_blocksize_ip='x', didadit_timeout_ip_s=-1))
        self.assertEqual((cfg['didadit_blocksize'], cfg['didadit_blocksize_ip'], cfg['didadit_timeout_ip_s']),
                         (2048, 4096, 60))


class TestLinkTransfer(_Base):
    def start(self, port, **cfg):
        self.env(**cfg)
        lb = FtLoopback(pac_len=256)
        lb.tx.own_port = port
        ft = lb.start_tx(self.src(), 'DIDADIT')
        out = b''
        for _ in range(8):
            lb.tx._ft_cron()
            th = getattr(ft.class_protocol, '_info_thread', None)
            if th is not None:
                th.join(10)
            out += bytes(lb.tx.tx_wire)
            lb.tx.tx_wire = bytearray()
        (typ, _m, info), = blocks(out)
        return ft, dd.parse_text(info)

    def test_sender_offers_ip_values(self):
        ft, tags = self.start(FakePort('AXIP'))
        self.assertEqual(tags['BLOCKSIZE'], '4096')
        self.assertEqual(ft.class_protocol.engine.timeout_s, 60)
        ft.ft_abort()

    def test_sender_offers_radio_values(self):
        ft, tags = self.start(FakePort('KISSSER'), didadit_blocksize=1024, didadit_timeout_s=200)
        self.assertEqual(tags['BLOCKSIZE'], '1024')
        self.assertEqual(ft.class_protocol.engine.timeout_s, 200)
        ft.ft_abort()

    def test_receiver_caps_block_size(self):
        """ the receiver on a radio port takes at most its own block size, whatever the sender offers """
        self.env(didadit_blocksize=512)
        lb = PrepLoopback(pac_len=256)
        lb.rx.own_port = FakePort('KISSSER')
        lb.tx.own_port = FakePort('AXIP')
        lb.start_tx(self.src(), 'DIDADIT')
        self.assertTrue(lb.run(20000))
        rx_raw = b''.join(f for c, f in lb.wire_log if c == 'MD2RX')
        start = [d for t, _m, d in blocks(rx_raw) if t == dd.START]
        self.assertEqual(dd.parse_text(start[0])['BLOCKSIZE'], '512')
        tx_raw = b''.join(f for c, f in lb.wire_log if c == 'MD1TX')
        lens = [len(d) - 6 for t, _m, d in blocks(tx_raw) if t == dd.DATA]
        self.assertEqual(max(lens), 512)
        with open(os.path.join(self.dl, 'src.bin'), 'rb') as fh:
            self.assertEqual(fh.read(), DATA)



def unpack(name, packed, size):
    u = fc.unpacker(name, size)
    out = b''.join(u.feed(packed[:100]) + u.feed(packed[100:]))
    return out + u.end()


class TestCompressTypes(unittest.TestCase):
    """ (1) the frame for further DIDADIT compression types (WinSTOP: LZH, 7-Zip LZMA/PPMd) """

    def test_round_trip_each_type(self):
        packed = fc.pack_all(TEXT, ['gzip', 'LZH', 'LZMA'])
        self.assertEqual(set(packed), set(fc.TYPES))
        for name, data in packed.items():
            self.assertLess(len(data), len(TEXT), name)
            self.assertEqual(unpack(name, data, len(TEXT)), TEXT, name)

    def test_lzh_is_fbb_format(self):
        """ 4-byte length head, 2048 ring buffer: FBB's decoder (bbs.bbs_fnc.FBB_LZHUF) reads it """
        from bbs.bbs_fnc import FBB_LZHUF
        data = fc.pack_all(TEXT, ['LZH'])['LZH']
        self.assertEqual(int.from_bytes(data[:4], 'little'), len(TEXT))
        self.assertEqual(bytes(FBB_LZHUF().decode(data)), TEXT)
        self.assertEqual(unpack('lzh', bytes(FBB_LZHUF().encode(TEXT)), len(TEXT)), TEXT)

    def test_damaged_streams(self):
        packed = fc.pack_all(TEXT, ['gzip', 'LZH', 'LZMA'])
        with self.assertRaises(fc.CompressError):
            unpack('LZH', packed['LZH'], len(TEXT) + 1)             # length head differs from SIZE
        for name in ('gzip', 'LZMA'):
            with self.assertRaises(fc.CompressError, msg=name):
                unpack(name, packed[name][:-8], len(TEXT))          # cut
            with self.assertRaises(fc.CompressError, msg=name):
                unpack(name, packed[name] + b'xx', len(TEXT))       # trailing bytes
        self.assertIsNone(fc.unpacker('LZH', fc.LZH_MAX + 1))       # too large for pure Python
        self.assertIsNone(fc.unpacker('PPMd', 10))

    def test_offers_and_choice(self):
        offers = fc.parse_offers('PPMd,100,lzh,300,gzip,400,LZMA,x,Foo,1')
        self.assertEqual(offers, {'LZH': 300, 'gzip': 400})         # unknown names and bad lengths ignored
        self.assertEqual(fc.choose(offers, ['gzip'], 1000), 'gzip')
        self.assertEqual(fc.choose(offers, ['gzip', 'LZH'], 1000), 'LZH')
        self.assertEqual(fc.choose(offers, ['gzip', 'LZH'], 350), 'LZH')
        self.assertEqual(fc.choose(offers, ['gzip'], 400), '')        # not smaller than the file
        self.assertEqual(fc.choose(offers, [], 1000), '')

    def test_unpack_bounded_per_feed(self):
        """ FT-C1 (TESTWACHE): one rx block of a bomb never hands out more than SIZE + 1; then feed/end refuse """
        import gzip
        types = ['gzip'] + (['LZMA'] if 'LZMA' in fc.TYPES else [])
        for name in types:
            with self.subTest(name):
                bomb = fc.TYPES[name][0](b'\0' * (4 << 20))
                u = fc.unpacker(name, 4096)
                self.assertEqual(sum(len(p) for p in u.feed(bomb)), 4097)
                with self.assertRaises(fc.CompressError):
                    u.feed(b'x')
                with self.assertRaises(fc.CompressError):
                    u.end()
        raw = bytes(range(256)) * 300                   # exactly SIZE, fed in small pieces: still fine
        for name in types:
            with self.subTest(name + ' exact'):
                packed = fc.TYPES[name][0](raw)
                u = fc.unpacker(name, len(raw))
                out = b''.join(b''.join(u.feed(packed[i:i + 97])) for i in range(0, len(packed), 97))
                self.assertEqual(out + u.end(), raw)
        u = fc.unpacker('gzip', 10)                     # one byte too many: handed out, then end() refuses
        self.assertEqual(sum(len(p) for p in u.feed(gzip.compress(b'y' * 11))), 11)
        with self.assertRaises(fc.CompressError):
            u.end()

    def test_offer_length_ascii_digits_only(self):
        """ FT-C2 (TESTWACHE) """
        self.assertEqual(fc.parse_offers('gzip,\u0661\u0662\u0663,LZH,\u00b2'), {})
        self.assertEqual(fc.parse_offers('gzip,123'), {'gzip': 123})

    def test_cfg_default_gzip_only(self):
        self.assertEqual(normalize_ft_cfg({})['didadit_compress_types'], ['gzip'])
        self.assertEqual(normalize_ft_cfg(dict(didadit_compress_types=['LZMA', 'PPMd', 'gzip']))
                         ['didadit_compress_types'], ['gzip', 'LZMA'])


class TestCompressTransfer(_Base):
    def run_pair(self, data=TEXT, **cfg):
        self.env(**cfg)
        lb = PrepLoopback(pac_len=256)
        ft = lb.start_tx(self.src(data), 'DIDADIT')
        self.assertTrue(lb.run(20000))
        with open(os.path.join(self.dl, 'src.bin'), 'rb') as fh:
            self.assertEqual(fh.read(), data)
        return lb, ft

    def info_tags(self, lb):
        raw = b''.join(f for c, f in lb.wire_log if c == 'MD1TX')
        return dd.parse_text([d for t, _m, d in blocks(raw) if t == dd.INFO][0])

    def test_each_type_loopback(self):
        for name in fc.TYPES:
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                lb, ft = self.run_pair(didadit_compress_types=[name])
                self.assertEqual(ft.class_protocol.engine.comp_type, name)
                self.assertTrue(self.info_tags(lb)['COMPRESS'].startswith(name + ','))

    def test_smallest_offered_type_taken(self):
        lb, ft = self.run_pair(didadit_compress_types=['gzip', 'LZH', 'LZMA'])
        offers = fc.parse_offers(self.info_tags(lb)['COMPRESS'])
        self.assertEqual(set(offers), set(fc.TYPES), offers)
        self.assertEqual(ft.class_protocol.engine.comp_type, min(offers, key=offers.get), offers)

    def test_foreign_offer_unknown_type_ignored(self):
        """ a WinSTOP INFO with types we do not take: START without COMPRESS, the file comes uncompressed """
        self.env()
        lb = FtLoopback()
        md5 = hashlib.md5(TEXT).hexdigest()
        info = dd.build_block(dd.INFO, dd.text_block_data(dict(
            FILENAME='w.txt', SIZE=len(TEXT), MD5=md5, TIME=MTIME, BLOCKSIZE=1024,
            COMPRESS='PPMd,100,LZH,200').items()))
        lb.inject_rx(b'\r#DIDADIT#\r' + info)
        out = b''
        for _ in range(4):
            lb.rx._ft_cron()
            out += bytes(lb.rx.tx_wire)
            lb.rx.tx_wire = bytearray()
        (typ, _m, start), = blocks(out)
        self.assertEqual(typ, dd.START)
        self.assertNotIn('COMPRESS', dd.parse_text(start))
        lb.rx.ft_obj.ft_abort()

    def test_sender_refuses_type_not_offered(self):
        self.env()
        lb = FtLoopback(pac_len=256)
        ft = lb.start_tx(self.src(), 'DIDADIT')
        for _ in range(6):
            lb.tx._ft_cron()
            th = getattr(ft.class_protocol, '_info_thread', None)
            if th is not None:
                th.join(10)
        lb.tx.tx_wire = bytearray()
        lb.tx.rx_frame(dd.OK_LINE + dd.build_block(dd.START, b'OFFSET=0\rCOMPRESS=LZH\r'))
        lb.tx._ft_cron()
        self.assertEqual(ft.class_protocol.engine.error, 'compression')
        (typ, _m, err), = blocks(bytes(lb.tx.tx_wire))
        self.assertEqual((typ, err[:3]), (dd.ERR, b'208'))



RECONNECT = b'\r*** reconnected to MD3NOD\r'


class TestAutobinToDidadit(_Base):
    """ (2) WinSTOP: an aborted AutoBIN is continued by DIDADIT; the last bytes come again """
    NAME = 'SRC.BIN'

    def pump_rx(self, lb, n=4):
        for _ in range(n):
            lb.rx._ft_cron()
            lb.rx.tx_wire = bytearray()

    def autobin_fragment(self, data, n, resume=True, tail=RECONNECT):
        """ a foreign AutoBIN sender (with or without '?') stops after n bytes; tail lands in the file too """
        lb = FtLoopback()
        frames = [build_bin_header(len(data), get_crc(data), 0x5A2B3C4D, self.NAME, resume)]
        frames += [data[i:i + 200] for i in range(0, n, 200)] + [tail, b'\r#ABORT#\r']
        for frame in frames:
            lb.inject_rx(frame)
            self.pump_rx(lb, 2)
        self.pump_rx(lb, 6)
        return n + len(tail)

    def store(self):
        path = os.path.join(self.dl, guard.STORE_DIR)
        return sorted(os.listdir(path)) if os.path.isdir(path) else []

    def didadit(self, data):
        lb = PrepLoopback(pac_len=256)
        ft = lb.start_tx(self.src(data, self.NAME), 'DIDADIT')
        self.assertTrue(lb.run(20000))
        with open(os.path.join(self.dl, self.NAME), 'rb') as fh:
            self.assertEqual(fh.read(), data)
        rx = [(t, d) for t, _m, d in blocks(b''.join(f for c, f in lb.wire_log if c == 'MD2RX'))]
        start = dd.parse_text([d for t, d in rx if t == dd.START][0])
        tx = blocks(b''.join(f for c, f in lb.wire_log if c == 'MD1TX'))
        first = [int.from_bytes(d[:4], 'little') for t, _m, d in tx if t == dd.DATA][0]
        return ft, start, first

    def test_fragment_without_question_mark_not_taken(self):
        """ a sender without '?' leaves '<name>.popt-part' in rx_dir (no station recorded): never taken over """
        self.env()
        self.autobin_fragment(DATA, 3000, resume=False)
        self.assertEqual(self.store(), [])
        ft, start, first = self.didadit(DATA)
        self.assertEqual((start['OFFSET'], first), ('0', 0))

    def test_continued_without_the_last_bytes(self):
        self.env(didadit_resume_back=512)
        have = self.autobin_fragment(DATA, 5000)
        ft, start, first = self.didadit(DATA)
        self.assertEqual(int(start['OFFSET']), have - 512)
        self.assertEqual(start['PARTMD5'], hashlib.md5(DATA[:have - 512]).hexdigest())
        self.assertEqual(first, have - 512)
        self.assertEqual(self.store(), [])                      # fragment used up

    def test_back_covers_the_reconnect_text_or_starts_new(self):
        """ repeat bytes too few: the sender's PARTMD5 check sends all, the file is still right """
        self.env(didadit_resume_back=4)
        self.autobin_fragment(DATA, 5000)
        ft, start, first = self.didadit(DATA)
        self.assertGreater(int(start['OFFSET']), 0)
        self.assertEqual(first, 0)

    def test_compressed_offer_dropped_for_the_fragment(self):
        self.env()
        have = self.autobin_fragment(TEXT, 6000)
        ft, start, first = self.didadit(TEXT)
        self.assertNotIn('COMPRESS', start)
        self.assertEqual(first, have - 512)

    def test_other_station_not_taken(self):
        self.env()
        lb = FtLoopback()
        lb.rx.to_call_str = lb.rx.to_call_str_add = 'MD3XYZ'
        frames = [build_bin_header(len(DATA), get_crc(DATA), 0, self.NAME, True)] + [DATA[:2000], b'\r#ABORT#\r']
        for frame in frames:
            lb.inject_rx(frame)
            self.pump_rx(lb, 2)
        ft, start, first = self.didadit(DATA)
        self.assertEqual((start['OFFSET'], first), ('0', 0))



class TestYappResumeSameFile(_Base):
    """ (3) WinSTOP warns when a YAPP resume is not the same file; PoPT compares the repeated bytes """
    DATE = 0x52A46C33
    Y = bytes((i * 7 + 3) & 0xFF for i in range(3000))
    RR, RT, AF, AT = b'\x06\x01', b'\x06\x06', b'\x06\x03', b'\x06\x04'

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

    @staticmethod
    def dts(data):
        return [enc_dt(data[i:i + 200], True) for i in range(0, len(data), 200)]

    def store(self):
        path = os.path.join(self.dl, guard.STORE_DIR)
        return sorted(os.listdir(path)) if os.path.isdir(path) else []

    def fragment(self, data, n=1200):
        lb = FtLoopback()
        self.send(lb, SI, enc_hd('r.bin', len(data), self.DATE), *[enc_dt(data[i:i + 200], False)
                                                                  for i in range(0, n, 200)], enc_cn('weg'))

    def test_other_file_same_name_size_date_not_appended(self):
        self.env(yappc=False)
        other = bytes(reversed(self.Y))
        self.fragment(other)
        self.env()
        lb = FtLoopback()
        ans = self.send(lb, SI, enc_hd('r.bin', len(self.Y), self.DATE))
        self.assertEqual(ans, self.RR + enc_re(1200 - RESUME_BACK, yappc=True))
        ans = self.send(lb, *self.dts(self.Y[1200 - RESUME_BACK:]), EF, ET)
        self.assertIn(b'\x18', ans)                                 # CN: cancelled
        self.assertFalse(os.path.exists(os.path.join(self.dl, 'r.bin')))
        self.assertEqual(self.store(), [])                          # the fragment is gone
        lb = FtLoopback()
        self.assertEqual(self.send(lb, SI, enc_hd('r.bin', len(self.Y), self.DATE)), self.RR + self.RT)
        self.send(lb, *self.dts(self.Y), EF, ET)
        with open(os.path.join(self.dl, 'r.bin'), 'rb') as fh:
            self.assertEqual(fh.read(), self.Y)                     # second try from the start: right

    def test_same_file_still_continued(self):
        self.env(yappc=False)
        self.fragment(self.Y)
        self.env()
        lb = FtLoopback()
        self.send(lb, SI, enc_hd('r.bin', len(self.Y), self.DATE))
        self.assertEqual(self.send(lb, *self.dts(self.Y[1200 - RESUME_BACK:]), EF, ET), self.AF + self.AT)
        with open(os.path.join(self.dl, 'r.bin'), 'rb') as fh:
            self.assertEqual(fh.read(), self.Y)


if __name__ == '__main__':
    unittest.main()
