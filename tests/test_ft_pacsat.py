"""PACSAT broadcast, stage 1 (doc/protokolle/PACSAT_BROADCAST.md): codec, file header, piece store, receiver.
Developer tests of DEV-FileTransfer; the independent protocol tests of DEV-Testwache follow section 10."""
import gzip
import hashlib
import json
import os
import random
import shutil
import struct
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ft.pacsat import pb_frame as F
from ax25.ax25_ft.pacsat import pb_rx
from ax25.ax25_ft.pacsat import pfh as P
from ax25.ax25_ft.pacsat.pb_store import Intervals, PartStore, key_name
from cfg import ft_cfg

# test vectors of the specification, section 2.7
SPEC_FILE = bytes.fromhex(
    'aa550100042301000002000854455354202020200300035458540400046200000005000480602c6b06000480602c6b07000100'
    '08000100090002e3030a00024e0c0b00025400260008746573742e74787400000048616c6c6f205041435341540d0a')
SPEC_FRAME0 = bytes.fromhex('022301000000000000aa550100042301000002000854455354202020200300035458540400046200000005'
                            '000480602c6ba07e')
SPEC_FRAME1 = bytes.fromhex('02230100000028000006000480602c6b0700010008000100090002e3030a00024e0c0b00025400260008'
                            '746573742e74787400000048616c6c6f205041435341540d0a55c4')
SPEC_REQ = bytes.fromhex('1223010000c8002800003a00')


def frames(data: bytes, file_id: int, size: int = 40, file_type: int = 0):
    return [F.build_broadcast(file_id, file_type, off, data[off:off + size]) for off in range(0, len(data), size)]


class TestCrcAndFrames(unittest.TestCase):
    def test_crc_check_value(self):
        self.assertEqual(F.crc16_xmodem(b'123456789'), 0x31C3)

    def test_spec_frames(self):
        f0, r0 = F.parse_broadcast(SPEC_FRAME0)
        f1, r1 = F.parse_broadcast(SPEC_FRAME1)
        self.assertEqual((r0, r1), ('', ''))
        self.assertEqual((f0.file_id, f0.file_type, f0.offset, f0.flags), (0x123, 0, 0, 0x02))
        self.assertEqual(f0.data + f1.data, SPEC_FILE)
        self.assertEqual(f1.offset, 40)
        self.assertEqual(F.build_broadcast(0x123, 0, 0, SPEC_FILE[:40]), SPEC_FRAME0)
        self.assertEqual(F.crc16_xmodem(SPEC_FRAME0), 0)

    def test_crc_errors(self):
        bad = bytearray(SPEC_FRAME0)
        bad[12] ^= 0x01
        self.assertEqual(F.parse_broadcast(bytes(bad)), (None, F.R_CRC))
        swapped = SPEC_FRAME0[:-2] + SPEC_FRAME0[-2:][::-1]
        self.assertEqual(F.parse_broadcast(swapped), (None, F.R_CRC_SWAPPED))

    def test_header_rules(self):
        data = b'x' * 10
        self.assertEqual(F.parse_broadcast(F.build_broadcast(1, 0, 0, data, flags=0x02 | 0x04))[1], F.R_VERSION)
        self.assertEqual(F.parse_broadcast(F.build_broadcast(1, 0, 0, data, flags=0x02 | 0x10))[1],
                         F.R_NOT_BROADCAST)
        self.assertEqual(F.parse_broadcast(F.build_broadcast(1, 0, 0, data, flags=0x00))[1], F.R_BLOCK_MODE)
        for high in (0x20, 0x40, 0x80, 0xE0):           # E and reserved bits never drop a frame [PB-4]
            self.assertEqual(F.parse_broadcast(F.build_broadcast(1, 0, 0, data, flags=0x02 | high))[1], '')
        frame, reason = F.parse_broadcast(F.build_broadcast(1, 0, 0, data, flags=0x03))      # L: whole bytes
        self.assertEqual((reason, frame.data), ('', data))
        odd = bytearray(F.build_broadcast(1, 0, 0, data, flags=0x03)[:-2])
        odd[9:11] = struct.pack('<H', 79)                # 79 bits
        odd = bytes(odd) + struct.pack('>H', F.crc16_xmodem(bytes(odd)))
        self.assertEqual(F.parse_broadcast(odd)[1], F.R_BITS)
        self.assertEqual(F.parse_broadcast(F.build_broadcast(1, 0, (1 << 24) - 5, data))[1], F.R_OVERFLOW)
        self.assertEqual(F.parse_broadcast(F.build_broadcast(1, 0, 7, b''))[0].data, b'')       # [PB-8]
        self.assertEqual(F.parse_broadcast(b'\x02\x00')[1], F.R_SHORT)

    def test_requests(self):
        req, reason = F.parse_request(SPEC_REQ)
        self.assertEqual(reason, '')
        self.assertEqual((req.cc, req.file_id, req.block_size, req.holes), (F.CC_HOLES, 0x123, 200, ((40, 58),)))
        self.assertEqual(F.build_request(0x123, F.CC_HOLES, 200, [(40, 58)]), SPEC_REQ)
        self.assertEqual(F.parse_request(F.build_request(5, F.CC_START, 100))[0].cc, F.CC_START)
        for bad in (SPEC_REQ[:6], b'\x02' + SPEC_REQ[1:], b'\x13' + SPEC_REQ[1:], SPEC_REQ[:-1],
                    F.build_request(1, F.CC_HOLES, 100, [(10, 0)]), SPEC_REQ[:7]):
            self.assertEqual(F.parse_request(bad), (None, F.R_BAD_REQUEST if len(bad) >= 7 else F.R_SHORT), bad)

    def test_qst1_and_describe(self):
        self.assertTrue(F.is_qst1_str('qst-1'))
        self.assertFalse(F.is_qst1_str('QST'))
        self.assertTrue(F.is_qst1('QST', 1))
        self.assertIn('id=0x00000123 type=0 off=0 len=40', F.describe(0xBB, 'QST-1', SPEC_FRAME0))
        self.assertIn('holes=1 (58 B) block=200', F.describe(0xBB, 'MD1SRV', SPEC_REQ))
        self.assertEqual(F.describe(0xBD, 'QST-1', b'abc'), 'PACSAT DIR dropped: short (3 B)')
        self.assertEqual(F.describe(0xBD, 'MD1SRV', b'abc'), 'PACSAT DIR request 3 B')
        self.assertIn('dropped: crc_bad', F.describe(0xBB, 'QST-1', SPEC_FRAME0[:-1] + b'\x00'))


class TestPfh(unittest.TestCase):
    def test_spec_header(self):
        pfh, reason = P.parse_pfh(SPEC_FILE)
        self.assertEqual(reason, '')
        self.assertEqual((pfh.file_number, pfh.name, pfh.ext, pfh.file_size, pfh.body_offset),
                         (0x123, 'TEST', 'TXT', 98, 84))                  # PB-SPEC-2: file number = file_id
        self.assertEqual((pfh.create_time, pfh.body_sum, pfh.header_sum), (1798070400, 0x03E3, 0x0C4E))
        self.assertEqual(pfh.user_file_name, b'test.txt')
        self.assertTrue(pfh.header_sum_ok())
        self.assertEqual(P.sum16(SPEC_FILE[84:]), pfh.body_sum)

    def test_incomplete_and_invalid(self):
        for n in (0, 1, 2, 10, 83):
            self.assertEqual(P.parse_pfh(SPEC_FILE[:n]), (None, P.INCOMPLETE), n)
        self.assertEqual(P.parse_pfh(b'\xaa\x54' + SPEC_FILE[2:]), (None, P.INVALID))
        self.assertEqual(P.parse_pfh(SPEC_FILE, pfh_max=50), (None, P.INVALID))        # never beyond pfh_max
        self.assertEqual(P.parse_pfh(SPEC_FILE, max_size=97), (None, P.INVALID))

    def _items(self):
        items, end = P._walk(SPEC_FILE, 1024)
        return items

    def _rebuild(self, items):
        raw = P.MAGIC + b''.join(struct.pack('<HB', i, len(d)) + d for i, d in items) + P.END_ITEM
        return raw

    def test_mandatory_rules(self):
        items = self._items()
        variants = [items[:3] + items[4:],                          # missing
                    items[:2] + [items[3], items[2]] + items[4:],     # out of order
                    items[:4] + [items[3]] + items[4:],               # doubled
                    items[:2] + [(2, b'TEST')] + items[3:]]           # wrong length
        for variant in variants:
            self.assertEqual(P.parse_pfh(self._rebuild(variant)), (None, P.INVALID))

    def test_item_past_the_end(self):
        raw = SPEC_FILE[:80] + struct.pack('<HB', 0x22, 200) + b'x' * 10
        self.assertEqual(P.parse_pfh(raw, pfh_max=100), (None, P.INVALID))

    def test_unknown_items_skipped_and_build(self):
        body = b'Body ' * 30
        raw = P.build_pfh(body, file_number=7, name='NOTES', ext='TXT', user_file_name=b'notes.txt',
                          title='Test', extra_items=[(0x7F01, b'\x01\x02'), (0x8001, b'abc')])
        pfh, reason = P.parse_pfh(raw)
        self.assertEqual(reason, '')
        self.assertTrue(pfh.header_sum_ok())
        self.assertEqual(raw[pfh.body_offset:], body)
        self.assertEqual((pfh.file_size, pfh.title, len(pfh.sha256)), (len(raw), 'Test', 32))
        self.assertIn('0x7F01', json.dumps(pfh.to_dict()))


class TestStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='pb_store_')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_intervals(self):
        iv = Intervals()
        for a, b in ((10, 20), (30, 40), (20, 30), (50, 60), (0, 5)):
            iv.add(a, b)
        self.assertEqual(iv.pairs, [[0, 5], [10, 40], [50, 60]])
        self.assertEqual(iv.missing(0, 70), [(5, 10), (40, 50), (60, 70)])
        self.assertTrue(iv.covers(12, 38))
        iv.remove(15, 55)
        self.assertEqual(iv.pairs, [[0, 5], [10, 15], [55, 60]])
        self.assertEqual((iv.prefix_end(), iv.present(), iv.end()), (5, 15, 60))

    def test_put_conflict_and_sparse(self):
        store = PartStore(self.dir)
        entry = store.create('k', {})
        self.assertEqual(store.put(entry, 100, b'abcdef'), (6, False))
        self.assertEqual(store.put(entry, 98, b'xxabcdefyy'), (4, False))
        self.assertEqual(store.read(entry, 98, 108), b'xxabcdefyy')
        self.assertEqual(store.put(entry, 100, b'abZ'), (0, True))        # differs: kept, counted
        self.assertEqual(store.read(entry, 100, 103), b'abc')
        # the part file grows only to the last piece, never to the announced size [PB-22]
        self.assertEqual(os.path.getsize(os.path.join(self.dir, 'part', 'k.part')), 108)

    def test_state_survives(self):
        store = PartStore(self.dir)
        entry = store.create(key_name(2, 'md1srv-3', 0x123), dict(state='active', file_size=10))
        store.put(entry, 0, b'12345')
        store.flush()
        again = PartStore(self.dir)
        again.load()
        loaded = again.get('p2_MD1SRV-3_00000123')
        self.assertEqual((loaded.meta['state'], loaded.intervals.pairs), ('active', [[0, 5]]))


class Rx(unittest.TestCase):
    """ receiver with a temp root, a cfg dict and a history list """

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='pb_rx_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.cfg = pb_rx.config_defaults()
        self.cfg.update(pb_rx_enabled=True, pb_rx_ports=[1])
        self.history = []
        self.low_disk = False
        self.now = 1798070400.0
        self.rx = self.new_rx()

    def new_rx(self):
        return pb_rx.PacsatReceiver(self.dir, cfg_fn=lambda: self.cfg, now_fn=lambda: self.now,
                                    history_fn=lambda *a: self.history.append(a), free_fn=lambda: self.low_disk,
                                    own_calls_fn=lambda: ['MD1ABC-3'])

    def feed(self, infos, src='MD1SRV', port=1, to='QST-1', pid=0xBB, ctl='UI'):
        for info in infos:
            self.now += 1
            self.rx.on_frame(port, src, to, pid, ctl, info)

    def received(self, call='MD1SRV'):
        folder = os.path.join(self.dir, 'in', call)
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def file(self, body=b'Hallo PACSAT\r\n' * 20, **kw):
        kw.setdefault('user_file_name', b'gruss.txt')
        return P.build_pfh(body, **kw), body


class TestReceive(Rx):
    def test_spec_file_any_order_with_repeats(self):
        infos = [SPEC_FRAME1, SPEC_FRAME0, SPEC_FRAME1]
        self.feed(infos)
        self.assertEqual(self.received(), ['test.txt', 'test.txt.pfh.json'])
        with open(os.path.join(self.dir, 'in', 'MD1SRV', 'test.txt'), 'rb') as fh:
            self.assertEqual(fh.read(), SPEC_FILE[84:])      # stored without the header
        self.assertEqual(self.history[0][:3], ('MD1SRV', 'test.txt', 14))
        self.assertEqual(self.rx.counters.get('complete'), 1)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'part', 'p1_MD1SRV_00000123.part')))
        self.assertEqual(self.rx.counters.get('after_complete'), 1)      # the second SPEC_FRAME1
        self.feed([SPEC_FRAME0])                             # a later rotation: ignored
        self.assertEqual(self.rx.counters.get('after_complete'), 2)

    def test_random_order_large(self):
        data, body = self.file(bytes(random.Random(5).randrange(256) for _ in range(5000)))
        infos = frames(data, 77, 120) * 2
        random.Random(1).shuffle(infos)
        self.feed(infos)
        with open(os.path.join(self.dir, 'in', 'MD1SRV', 'gruss.txt'), 'rb') as fh:
            self.assertEqual(fh.read(), body)

    def test_off_wrong_port_not_ui_dir_request(self):
        self.cfg['pb_rx_enabled'] = False
        self.feed([SPEC_FRAME0, SPEC_FRAME1])
        self.cfg['pb_rx_enabled'] = True
        self.feed([SPEC_FRAME0, SPEC_FRAME1], port=2)
        self.feed([SPEC_FRAME0, SPEC_FRAME1], ctl='I')
        self.feed([SPEC_FRAME0], pid=0xBD)
        self.feed([SPEC_REQ], to='MD1SRV')
        self.assertEqual(self.received(), [])
        self.assertFalse(os.path.isdir(os.path.join(self.dir, 'part')))
        c = self.rx.counters
        self.assertEqual((c['port_off'], c['not_ui'], c['dir'], c['request_heard']), (2, 2, 1, 1))

    def test_rules_refuse(self):
        cases = [
            (dict(pb_rx_deny_calls=['MD1SRV']), {}, 'refused_call'),
            (dict(pb_rx_allow_calls=['MD2XYZ']), {}, 'refused_call'),
            (dict(pb_rx_max_size=1024), dict(body=b'x' * 2000), 'refused_size'),
            ({}, dict(file_type=6), 'refused_type'),
            (dict(pb_store_budget=pb_rx.MIB), dict(body=b'y' * 600 * 1024 * 2), 'refused_store'),
        ]
        for cfg, file_kw, counter in cases:
            with self.subTest(counter=counter, cfg=cfg):
                self.setUp()
                self.cfg.update(cfg)
                body = file_kw.pop('body', b'z' * 300)
                data, _body = self.file(body, **file_kw)
                self.feed(frames(data, 9, 200))
                self.assertEqual(self.received(), [])
                self.assertEqual(self.rx.counters.get(counter), 1)
                self.assertGreater(self.rx.counters.get('refused', 0), 0)

    def test_disk_low_and_budget(self):
        self.low_disk = True
        data, _b = self.file()
        self.feed(frames(data, 9, 100))
        self.assertEqual(self.rx.counters.get('refused_store'), 1)
        self.setUp()
        self.cfg['pb_store_budget'] = pb_rx.MIB
        data, _b = self.file(b'q' * 900 * 1024)
        self.feed(frames(data, 9, 250)[:5])
        data2, _b = self.file(b'r' * 300 * 1024)
        self.feed(frames(data2, 10, 250)[:1])
        self.assertEqual(self.rx.counters.get('refused_store'), 1)

    def test_expired_and_max_active(self):
        data, _b = self.file(extra_items=[(P.ID_EXPIRE, struct.pack('<I', int(self.now) - 10))])
        self.feed(frames(data, 9, 100))
        self.assertEqual(self.rx.counters.get('refused_expired'), 1)
        self.cfg['pb_rx_max_active'] = 1
        a, _b = self.file(b'a' * 1000)
        b, _b = self.file(b'b' * 1000)
        self.feed(frames(a, 20, 100)[:2])
        self.feed(frames(b, 21, 100)[:2])
        self.assertEqual(self.rx.counters.get('refused_active'), 1)

    def test_refused_is_remembered_then_forgotten(self):
        self.cfg['pb_rx_deny_calls'] = ['MD1SRV']
        data, _b = self.file()
        self.feed(frames(data, 9, 100))
        self.cfg['pb_rx_deny_calls'] = []
        self.feed(frames(data, 9, 100))
        self.assertEqual(self.received(), [])
        self.assertEqual(self.rx.state('MD1SRV', 1, 9), 'refused')
        self.now += 24 * 3600 + 1
        self.feed(frames(data, 9, 100))
        self.assertEqual(self.received(), ['gruss.txt', 'gruss.txt.pfh.json'])

    def test_bad_header_collected_again_then_dropped(self):
        data, body = self.file()
        bad = bytearray(data)
        bad[12] ^= 0xFF                                     # inside the name: header sum wrong
        self.feed(frames(bytes(bad), 9, 100))
        self.assertEqual(self.rx.counters.get('pfh_bad'), 1)
        self.feed(frames(data, 9, 100))                     # good rotation
        self.assertEqual(self.received(), ['gruss.txt', 'gruss.txt.pfh.json'])
        self.setUp()
        for _ in range(3):
            self.feed(frames(bytes(bad), 9, 200)[:1])        # the whole header in one frame
        self.assertEqual(self.rx.counters.get('pfh_bad'), 3)
        self.assertIsNone(self.rx.store.get(key_name(1, 'MD1SRV', 9)))

    def test_bad_body_collected_again(self):
        data, body = self.file(b'0123456789' * 50)
        bad = bytearray(data)
        bad[-5] ^= 0x01
        self.feed(frames(bytes(bad), 9, 100))
        self.assertEqual((self.rx.counters.get('body_bad'), self.received()), (1, []))
        self.feed(frames(data, 9, 100))
        with open(os.path.join(self.dir, 'in', 'MD1SRV', 'gruss.txt'), 'rb') as fh:
            self.assertEqual(fh.read(), body)

    def test_sha_item_checked(self):
        data, body = self.file(b'abc' * 100, with_sha=False,
                               extra_items=[(P.ID_POPT_SHA256, b'\x00' * 32)])
        self.feed(frames(data, 9, 100))
        self.assertEqual(self.rx.counters.get('body_bad'), 1)

    def test_bytes_beyond_size(self):
        data, body = self.file()
        self.assertEqual(len(data) % 70, 50)                 # the last piece runs past the file size
        self.feed(frames(data + b'EXTRA' * 50, 9, 70))
        with open(os.path.join(self.dir, 'in', 'MD1SRV', 'gruss.txt'), 'rb') as fh:
            self.assertEqual(fh.read(), body)
        self.assertGreater(self.rx.counters.get('beyond_size', 0), 0)

    def test_provisional_budget(self):
        self.cfg['rx_unknown_budget'] = 1000
        for fid in range(5):
            self.feed([F.build_broadcast(fid, 0, 500, b'p' * 300)])
        prov = [e for e in self.rx.store.entries.values() if e.meta['state'] == 'provisional']
        self.assertEqual(len(prov), 3)
        self.assertEqual(self.rx.counters.get('provisional_budget'), 2)
        self.assertNotIn(key_name(1, 'MD1SRV', 0), self.rx.store.entries)

    def test_id_reused_for_another_file(self):
        data, _b = self.file(b'first' * 40)
        self.feed(frames(data, 9, 100))
        data2, body2 = self.file(b'second file' * 40, user_file_name=b'zwei.txt', create_time=int(self.now) + 99)
        self.feed(frames(data2, 9, 100))
        self.assertEqual(self.rx.counters.get('id_reused'), 1)
        self.assertIn('zwei.txt', self.received())

    def test_duplicate_from_another_source(self):
        data, _b = self.file()
        self.feed(frames(data, 9, 100))
        self.feed(frames(data, 44, 100), src='MD2ABC')
        self.assertEqual(self.received('MD2ABC'), [])
        self.assertEqual(self.rx.counters.get('duplicate'), 1)
        self.assertEqual(len(self.history), 2)

    def test_names_cannot_leave_the_quarantine(self):
        for name, want in ((b'../../evil.txt', 'evil.txt'), (b'C:\\x\\con.txt', '_con.txt'), (b'', 'NOTE.TXT')):
            with self.subTest(name=name):
                self.setUp()
                data, _b = self.file(b'n' * 50, user_file_name=name, name='NOTE', ext='TXT')
                self.feed(frames(data, 9, 100))
                self.assertIn(want, self.received())
        self.setUp()
        data, _b = self.file(b'n' * 50, user_file_name=b'', name='', ext='')
        self.feed(frames(data, 0xAB, 100))
        self.assertIn('pacsat_000000ab', self.received())

    def test_never_overwrites(self):
        data, _b = self.file(b'one' * 30)
        self.feed(frames(data, 9, 100))
        data2, _b = self.file(b'two' * 30)
        self.feed(frames(data2, 10, 100))
        self.assertEqual(self.received(), ['gruss.txt', 'gruss.txt.pfh.json', 'gruss_1.txt', 'gruss_1.txt.pfh.json'])

    def test_restart_continues(self):
        data, body = self.file(b'restart' * 100)
        infos = frames(data, 9, 100)
        self.feed(infos[:4])
        self.rx = self.new_rx()                              # no flush, no shutdown: the state is on disk
        self.assertEqual(self.rx.state('MD1SRV', 1, 9), 'active')
        self.feed(infos[4:])
        with open(os.path.join(self.dir, 'in', 'MD1SRV', 'gruss.txt'), 'rb') as fh:
            self.assertEqual(fh.read(), body)

    def test_own_call_ignored(self):
        data, _b = self.file()
        self.feed(frames(data, 9, 100), src='MD1ABC-7')       # echo over a digipeater
        self.assertEqual((self.received('MD1ABC'), self.rx.state('MD1ABC-7', 1, 9)), ([], None))
        self.assertGreater(self.rx.counters['own_call'], 0)

    def test_cleanup(self):
        data, _b = self.file(b'c' * 1000)
        self.feed(frames(data, 9, 100)[:3])
        self.feed([F.build_broadcast(50, 0, 300, b'p' * 10)])
        self.assertEqual(self.rx.state('MD1SRV', 1, 50), 'provisional')
        self.now += 60 * 60 + 1
        self.rx.cleanup()
        self.assertNotIn(key_name(1, 'MD1SRV', 50), self.rx.store.entries)
        self.assertIn(key_name(1, 'MD1SRV', 9), self.rx.store.entries)
        self.now += 3 * 86400
        self.rx.cleanup()
        self.assertEqual(self.rx.store.entries, {})
        self.assertEqual(os.listdir(os.path.join(self.dir, 'part')), [])


class TestPortEntry(unittest.TestCase):
    def conf(self, pid='0xbb', payload=SPEC_FRAME0):
        return dict(pid_hex=pid, from_call_str='MD1SRV', to_call_str='QST-1', ctl_flag='UI', payload=payload)

    def test_off_creates_nothing(self):
        cfg = ft_cfg.getNew_ft_cfg()
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=cfg), \
                mock.patch.object(pb_rx, '_RX', None), mock.patch.object(pb_rx, 'PacsatReceiver') as made:
            self.assertFalse(pb_rx.ui_rx(None, 1, self.conf()))
            self.assertFalse(pb_rx.ui_rx(None, 1, self.conf(pid='0xf0')))
            self.assertEqual(pb_rx.monitor_text(self.conf()), '')          # pb_monitor off from the factory
        made.assert_not_called()

    def test_on_queues_a_copy(self):
        cfg = dict(ft_cfg.getNew_ft_cfg(), pb_rx_enabled=True, pb_monitor=True)
        worker = mock.Mock()
        payload = bytearray(SPEC_FRAME0)
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=cfg), \
                mock.patch.object(pb_rx, 'rx_worker', return_value=worker), \
                mock.patch.object(pb_rx, 'receiver') as made:
            self.assertFalse(pb_rx.ui_rx(None, 1, self.conf(payload=payload)))
            self.assertIn('PACSAT file id=0x00000123', pb_rx.monitor_text(self.conf()))
            self.assertEqual(pb_rx.monitor_text(self.conf(pid='0xf0')), '')
        made.assert_not_called()                    # no receiver (no disk) in the port thread
        worker.offer.assert_called_once_with((1, 'MD1SRV', 'QST-1', 0xBB, 'UI', SPEC_FRAME0))
        self.assertIs(type(worker.offer.call_args.args[0][5]), bytes)      # a copy, not the port's buffer
        worker.offer.side_effect = RuntimeError('boom')
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=cfg), \
                mock.patch.object(pb_rx, 'rx_worker', return_value=worker):
            self.assertFalse(pb_rx.ui_rx(None, 1, self.conf()))           # never raises
        cfg['pb_monitor'] = False
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=cfg):
            self.assertEqual(pb_rx.monitor_text(self.conf()), '')


class TestHooks(unittest.TestCase):
    """ B-0558: port UI handler and monitor (DEV-AX25 files), PID check before the import, never raises """

    def _port(self):
        from ax25.ax25_ports.ax25Port import AX25Port
        port = AX25Port.__new__(AX25Port)
        port.port_id = 1
        port._logTag = 'Port-Test: '
        port._popt_handler = SimpleNamespace(get_aprs_ais=lambda: None, get_routing_engine=lambda: None)
        return port

    def _frame(self, pid, payload=SPEC_FRAME0):
        conf = dict(to_call='QST', to_call_str='QST-1', from_call_str='MD1SRV', ctl_flag='UI',
                    pid_hex=hex(pid), payload=payload)
        return SimpleNamespace(get_frame_conf=lambda: dict(conf), pid_byte=SimpleNamespace(hex=pid))

    def test_port_hands_only_pacsat_pids(self):
        with mock.patch.object(pb_rx, 'ui_rx') as rx:
            for pid in (0xF0, 0xCF, 0xBB, 0xBD, 0xCC):
                self.assertFalse(self._port()._rx_UI_handler(self._frame(pid)))
        self.assertEqual([c.args[2]['pid_hex'] for c in rx.call_args_list], ['0xbb', '0xbd'])
        self.assertEqual(rx.call_args.args[1], 1)

    def test_port_goes_on_after_an_error(self):
        from ax25.ax25_ports import ax25Port as port_mod
        from cfg import log_helpers
        aprs = mock.Mock()
        port = self._port()
        port._popt_handler.get_aprs_ais = lambda: aprs
        with mock.patch.object(pb_rx, 'ui_rx', side_effect=RuntimeError('boom')), \
                mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle()), \
                mock.patch.object(port_mod, 'logger') as log:
            for _ in range(3):
                port._rx_UI_handler(self._frame(0xBB))
        self.assertEqual(aprs.aprs_ax25frame_rx.call_count, 3)       # the other UI handlers still run
        self.assertEqual(log.log.call_count + log.error.call_count, 1)

    def _mon(self, conf, **cfg):
        from ax25.ax25_util.ax25monitor import monitor_frame_inp, cli_monitor_frame_inp
        mon = dict(port_name='AXIP', distance=False, aprs_dec=False, nr_dec=False, hex_out=False, decoding='Auto')
        full = dict(ft_cfg.getNew_ft_cfg(), **cfg)
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=full):
            from ax25.ax25_ft.pacsat.pb_rx import monitor_text     # R63: the core hands in the PACSAT line
            return (monitor_frame_inp(dict(conf), mon, pacsat_fn=monitor_text),
                    cli_monitor_frame_inp(dict(conf), mon, pacsat_fn=monitor_text))

    def _conf(self, payload):
        from ax25.ax25_l2.ax25dec_enc import AX25Frame
        frame = AX25Frame(dict(from_call_str='MD1SRV', to_call_str='QST-1', via_calls=[], axip_add=('', 0)))
        frame.ctl_byte.UIcByte()
        frame.pid_byte.hex = 0xBB
        frame.payload = payload
        frame.encode_ax25frame()
        return frame.get_frame_conf()

    def test_monitor(self):
        conf = self._conf(SPEC_FRAME0)
        self.assertEqual(conf['pid_hex'], '0xbb')
        for out in self._mon(conf, pb_monitor=True):
            self.assertIn('PACSAT file id=0x00000123', out)
        for out in self._mon(conf):                                  # off: as before
            self.assertNotIn('PACSAT', out)
        with mock.patch.object(pb_rx, 'monitor_text', side_effect=RuntimeError('boom')):
            for out in self._mon(conf, pb_monitor=True):
                self.assertIn('Payload', out)
        for out in self._mon(self._conf(SPEC_FRAME0[:-1] + b'\x00'), pb_monitor=True):
            self.assertIn('dropped: crc_bad', out)


REPLAY = 'replay_pacsat_tnn_excerpt.json.gz'         # next to this file
# the two files of the capture (TESTBBS>KOORDINATION-120): name, header length, body length, SHA-256 of the body
TNN_FILES = {0x6B2966B1: ('6b2966b1.dat', 218, 71, 'f31ecb22ee99c2d3e83973c608154a2a925f7913d24a56ae9fc7ffd71441406b'),
             0x6B2966B2: ('6b2966b2.dat', 217, 1703,
                          'c2036e65f91ec9a7b7a8f6f0ad8a0e5f6b770fd11da769263881451f42db1872')}


def replay():
    """ (frames, heard order): the capture excerpt of a TNN PACSAT server (node call renamed MD3TNN) """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), REPLAY)
    with gzip.open(path, 'rt', encoding='utf-8') as fh:
        doc = json.load(fh)
    frames = [dict(f, info=bytes.fromhex(f['info'])) for f in doc['frames']]
    return frames, doc['order']


class TestTnnCapture(Rx):
    """ spec section 9: O1-O6 answered by a TNN capture (testnet, 24.12.2026); replayed as heard """

    def setUp(self):
        super().setUp()
        self.frames, self.order = replay()

    def of(self, pid, to_qst=True):
        return [f for f in self.frames if f['pid'] == pid and F.is_qst1_str(f['dst']) == to_qst]

    def test_replay_as_heard(self):
        for index in self.order:
            frame = self.frames[index]
            self.now += 0.5
            self.rx.on_frame(1, frame['src'], frame['dst'], frame['pid'], 'UI', frame['info'])
        self.assertEqual(self.received('MD3TNN'), ['6b2966b1.dat', '6b2966b1.dat.pfh.json',
                                                   '6b2966b2.dat', '6b2966b2.dat.pfh.json'])
        for name, _plen, size, sha in TNN_FILES.values():
            with open(os.path.join(self.dir, 'in', 'MD3TNN', name), 'rb') as fh:
                body = fh.read()
            self.assertEqual((len(body), hashlib.sha256(body).hexdigest()), (size, sha))
        with open(os.path.join(self.dir, 'in', 'MD3TNN', '6b2966b2.dat.pfh.json'), encoding='utf-8') as fh:
            side = json.load(fh)
        self.assertEqual((side['source'], side['heard_from'], side['title']), ('MD9BBS', 'MD3TNN', 'PACSAT Bulletin 2'))
        c = self.rx.counters
        self.assertEqual((c['complete'], c['dir'], c['request_heard']), (2, 269, 4))
        self.assertFalse({'crc_bad', 'crc_swapped', 'block_mode', 'pfh_bad', 'body_bad', 'conflict'} & set(c))

    def test_o1_o4_o5_file_frames(self):
        frames = self.of(F.PID_FILE)
        self.assertEqual(len(frames), 10)
        for frame in frames:
            parsed, reason = F.parse_broadcast(frame['info'])
            self.assertEqual(reason, '')                            # O5: CRC-16, high byte first, every frame
            self.assertEqual(parsed.flags, F.FLAG_O)                # O1/O4: 0x02 only, byte offsets, no E
            self.assertEqual(parsed.file_type, 0)
            self.assertLessEqual(len(parsed.data), 244)             # 244 bytes of data per frame
        self.assertEqual({f['src'] for f in frames}, {'MD3TNN'})    # O3: the node call, to QST-1

    def test_o2_directory_frames(self):
        frames = self.of(F.PID_DIR)
        self.assertEqual(len(frames), 5)
        headers = {}
        for frame in self.of(F.PID_FILE):
            parsed, _ = F.parse_broadcast(frame['info'])
            if parsed.offset == 0:
                headers[parsed.file_id] = parsed.data[:TNN_FILES[parsed.file_id][1]]
        newest = []
        for frame in frames:
            entry, reason = F.parse_dir(frame['info'])
            self.assertEqual((reason, entry.offset, entry.t_old), ('', 0, entry.t_new))
            self.assertTrue(entry.flags & F.DIR_FLAG_E)             # bit 5 in every frame
            self.assertEqual(entry.flags & ~(F.DIR_FLAG_E | F.DIR_FLAG_N), 0)
            # the file's header without its end item 00 00 00
            self.assertEqual(entry.data, headers[entry.file_id][:-3])
            self.assertEqual(P.parse_pfh(entry.data), (None, P.INCOMPLETE))
            self.assertEqual(P.parse_pfh(entry.data + P.END_ITEM)[0].file_number, entry.file_id)
            newest.append((entry.file_id, bool(entry.flags & F.DIR_FLAG_N)))
        # bit 6: the newest file; 0x...B1 loses it when 0x...B2 comes
        self.assertEqual(newest, [(0x6B2966B1, True), (0x6B2966B1, True), (0x6B2966B1, False), (0x6B2966B2, True),
                                  (0x6B2966B2, True)])
        self.assertIn('newest crc ok', F.describe(F.PID_DIR, 'QST-1', frames[0]['info']))

    def test_o3_requests_are_only_heard(self):
        requests = self.of(F.PID_FILE, to_qst=False) + self.of(F.PID_DIR, to_qst=False)
        self.assertEqual(len(requests), 8)
        for frame in self.of(F.PID_FILE, to_qst=False):
            req = F.decode_request(frame['info'])
            self.assertEqual((req['cc'], req['block_size']), (F.CC_START, 244))
            self.assertEqual(F.classify(frame['dst'], frame['pid'], True), 'request')
        for frame in requests:
            self.rx.on_frame(1, frame['src'], frame['dst'], frame['pid'], 'UI', frame['info'])
        self.assertEqual(self.rx.counters, {'request_heard': 4, 'dir': 4})
        self.assertFalse(os.path.isdir(os.path.join(self.dir, 'part')))


class TestContract(unittest.TestCase):
    """ the names tests/pacsat_spec_adapter.py (DEV-Testwache) binds """

    def test_frame_functions(self):
        self.assertEqual(F.crc16(b'123456789'), 0x31C3)
        self.assertEqual(F.decode_broadcast(SPEC_FRAME0)[:2], (True, None))
        self.assertEqual(F.decode_broadcast(SPEC_FRAME0)[2]['data'], SPEC_FILE[:40])
        self.assertEqual(F.decode_broadcast(SPEC_FRAME0[:-1] + b'\x00')[:2], (False, 'crc_bad'))
        self.assertEqual(F.encode_broadcast(0x123, 0, 0, SPEC_FILE[:40]), SPEC_FRAME0)
        self.assertEqual(F.encode_request(0x123, 200, [(40, 58)]), SPEC_REQ)
        self.assertEqual(F.decode_request(SPEC_REQ)['holes'], [(40, 58)])
        self.assertEqual([F.classify(d, p, ui) for d, p, ui in (('QST-1', 0xBB, True), ('MD1SRV', 0xBB, True),
                                                                 ('QST-1', 0xBD, True), ('MD1SRV', 0xBD, True),
                                                                 ('QST-1', 0xBB, False), ('QST-1', 0xF0, True))],
                         ['broadcast', 'request', 'dir', 'dir_request', None, None])

    def test_pfh_fields(self):
        fields = P.pfh_fields(SPEC_FILE)
        self.assertEqual((fields['body_offset'], fields['header_sum_ok'], fields['items'][0x26]),
                         (84, True, [b'test.txt']))
        bad = bytearray(SPEC_FILE)
        bad[12] ^= 1                                        # a name byte: valid, wrong header sum
        self.assertFalse(P.pfh_fields(bytes(bad))['header_sum_ok'])
        self.assertIsNone(P.pfh_fields(SPEC_FILE, max_size=97))

    def test_config_defaults(self):
        cfg = pb_rx.config_defaults()
        self.assertEqual((cfg['pb_rx_max_size'], cfg['pb_store_budget'], cfg['pb_rx_enabled']),
                         (2 * pb_rx.MIB, 50 * pb_rx.MIB, False))
        self.assertIn('pb_tx_max_size', cfg)
        eff = pb_rx.effective_cfg(dict(ft_cfg.getNew_ft_cfg(), pb_rx_max_size_kb=3, pb_store_budget_mb=2))
        self.assertEqual((eff['pb_rx_max_size'], eff['pb_store_budget']), (3072, 2 * pb_rx.MIB))

    def test_make_receiver(self):
        root = tempfile.mkdtemp(prefix='pb_contract_')
        self.addCleanup(shutil.rmtree, root, True)
        clock = [1798070400.0]
        sent = []
        rx = pb_rx.make_receiver({'pb_rx_enabled': True, 'pb_rx_ports': ['0']}, lambda: clock[0],
                                 lambda *a: sent.append(a), root, rng=random.Random(53))
        rx.feed('MD2ABC', 'QST-1', 0xBB, SPEC_FRAME1, port='0')
        self.assertEqual(rx.state('MD2ABC', '0', 0x123), 'provisional')
        rx.feed('MD2ABC', 'QST-1', 0xBB, SPEC_FRAME0, port='0')
        rx.housekeeping()
        self.assertEqual(rx.state('MD2ABC', '0', 0x123), 'complete')
        self.assertTrue(os.path.isfile(os.path.join(root, 'ft_pacsat', 'in', 'MD2ABC', 'test.txt')))
        self.assertEqual((rx.counters()['complete'], sent), (1, []))


class TestConfig(unittest.TestCase):
    def test_defaults_off_and_normalize(self):
        default = ft_cfg.getNew_ft_cfg()
        self.assertFalse(default['pb_rx_enabled'] or default['pb_monitor'] or default['pb_rx_ports'])
        got = ft_cfg.normalize_ft_cfg(dict(pb_rx_enabled='yes', pb_rx_ports=[1, 1, 99, -1, True, '2', 3],
                                           pb_rx_deny_types=[6, 300, 7], pb_rx_deny_calls=['md1abc-5'],
                                           pb_rx_max_size_kb=16 * 1024))
        self.assertEqual((got['pb_rx_enabled'], got['pb_rx_ports'], got['pb_rx_deny_types']), (False, [1, 3], [6, 7]))
        self.assertEqual((got['pb_rx_deny_calls'], got['pb_rx_max_size_kb']), (['MD1ABC'], 2048))
        self.assertEqual(ft_cfg.normalize_ft_cfg(dict(pb_rx_deny_types=[]))['pb_rx_deny_types'], [])

    def test_port_limit_matches_constant(self):
        from cfg.constant import MAX_PORTS
        self.assertEqual(ft_cfg.PB_MAX_PORT, MAX_PORTS - 1)


if __name__ == '__main__':
    unittest.main()
