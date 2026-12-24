"""
PACSAT stage 1, Security review 260 (KOORDINATION>FILETRANSFER-43): the hunt tests of DEV-Security
(DEV-Security/jagd_r53/test_sec_hunt_pacsat_r54.py, taken over unchanged as class Hunt) and the tests of the fixes:
M1 nothing on the disk before a valid header, offsets bounded; M2 number of provisional keys bounded; S1/S2 the
port thread only queues; S3 the quarantine counted on the disk; S4 a duplicate of a deleted file is kept again.
Calls invented (MD<n>xxx).
"""
import os
import random
import unittest
from unittest import mock

import cli  # noqa: F401
from ax25.ax25_ft.pacsat import pb_frame as F
from ax25.ax25_ft.pacsat import pb_rx

try:
    from tests.test_ft_pacsat import Rx, frames
except ImportError:
    from test_ft_pacsat import Rx, frames


def disk_bytes(root):
    """ (apparent bytes, allocated bytes) under root """
    app = alloc = 0
    for base, _d, files in os.walk(root):
        for f in files:
            st = os.lstat(os.path.join(base, f))
            app += st.st_size
            alloc += getattr(st, 'st_blocks', 0) * 512
    return app, alloc


class Hunt(Rx):
    def test_provisional_far_offset_bounded(self):
        """ before a header no size is known: a piece near the 24-bit limit must not make a 16 MiB part file
            (on FAT/NTFS without sparse files the hole is written as zeros) """
        self.feed([F.build_broadcast(0x1000 + i, 0, F.OFFSET_LIMIT - 64, b'x' * 8) for i in range(4)])
        app, _alloc = disk_bytes(self.dir)
        self.assertLess(app, 4 * 1024 * 1024, f'{app} bytes apparent size after 4 tiny frames')

    def test_provisional_keys_bounded(self):
        """ one byte per new file id: the number of provisional keys (memory, files) must be bounded """
        self.feed([F.build_broadcast(0x2000 + i, 0, 100, b'y') for i in range(3000)])
        keys = sum(1 for e in self.rx.store.entries.values() if e.meta.get('state') == 'provisional')
        self.assertLessEqual(keys, 1000, f'{keys} provisional keys')

    def test_source_call_chars_in_path(self):
        pfh, body = self.file(user_file_name=b'../../etc/x.txt')
        infos = [F.build_broadcast(0x77, 0, off, (pfh + body)[off:off + 200]) for off in range(0, len(pfh + body), 200)]
        for src in ('MD1../..', 'MD1/X', '../MD1'):
            self.feed(infos, src=src)
        for base, dirs, files in os.walk(self.dir):
            rel = os.path.relpath(base, self.dir)
            self.assertFalse(rel.startswith('..'), rel)
        for base, dirs, files in os.walk(os.path.join(self.dir, 'in')):
            for f in files:
                self.assertNotIn('..', f)

    def test_fuzz_parser_never_raises(self):
        rnd = random.Random(4711)
        good = F.build_broadcast(0x99, 0, 0, b'\xaa\x55' + bytes(range(60)))
        for _ in range(3000):
            info = bytearray(good)
            for _ in range(rnd.randint(1, 6)):
                info[rnd.randrange(len(info))] = rnd.randrange(256)
            if rnd.random() < 0.3:
                info = info[:rnd.randrange(len(info) + 1)]
            F.parse_broadcast(bytes(info))
            self.rx.on_frame(1, 'MD2FUZ', 'QST-1', 0xBB, 'UI', bytes(info))

    def test_fuzz_pfh_never_raises(self):
        from ax25.ax25_ft.pacsat import pfh as P
        rnd = random.Random(815)
        pfh, body = self.file()
        for _ in range(3000):
            raw = bytearray(pfh + body)
            for _ in range(rnd.randint(1, 8)):
                raw[rnd.randrange(len(raw))] = rnd.randrange(256)
            P.parse_pfh(bytes(raw[:rnd.randrange(len(raw) + 1)]), P.PFH_MAX, F.OFFSET_LIMIT)


def part_files(root):
    folder = os.path.join(root, 'part')
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


class TestFixes(Rx):
    def test_m1_nothing_on_disk_before_the_header(self):
        data, body = self.file(b'z' * 2000)
        infos = frames(data, 9, 200)
        self.feed(infos[3:])                                 # body pieces only: no header yet
        self.assertEqual(part_files(self.dir), [])
        self.assertEqual(self.rx.state('MD1SRV', 1, 9), 'provisional')
        self.feed(infos[:3])                                 # header: accepted, then complete
        with open(os.path.join(self.dir, 'in', 'MD1SRV', 'gruss.txt'), 'rb') as fh:
            self.assertEqual(fh.read(), body)

    def test_m1_part_file_never_beyond_the_file_size(self):
        data, _b = self.file(b'w' * 3000)
        infos = frames(data, 9, 200)
        self.feed(infos[:2] + infos[-1:])                    # header, then the last piece
        size = len(data)
        self.assertLessEqual(os.path.getsize(os.path.join(self.dir, 'part', part_files(self.dir)[0])), size)

    def test_m1_offset_beyond_max_size_before_header(self):
        self.cfg['pb_rx_max_size'] = 10000
        self.feed([F.build_broadcast(5, 0, 9990, b'q' * 20), F.build_broadcast(6, 0, 9980, b'q' * 20)])
        self.assertEqual(self.rx.counters['beyond_max'], 1)
        self.assertEqual((self.rx.state('MD1SRV', 1, 5), self.rx.state('MD1SRV', 1, 6)), (None, 'provisional'))

    def test_m2_limits_per_call_and_global(self):
        for n in range(20):
            self.feed([F.build_broadcast(0x100 + n, 0, 300, b'p')], src='MD2ABC')
        prov = [e for e in self.rx.store.entries.values() if e.meta['state'] == 'provisional']
        self.assertEqual(len(prov), 8)
        self.assertEqual(sorted(e.meta['file_id'] for e in prov), list(range(0x100 + 12, 0x100 + 20)))
        for n in range(80):
            self.feed([F.build_broadcast(0x500, 0, 300, b'p')], src=f'MD{n % 9 + 1}X{n:02d}')
        self.assertEqual(len([e for e in self.rx.store.entries.values() if e.meta['state'] == 'provisional']), 64)
        self.assertGreater(self.rx.counters['provisional_limit'], 0)

    def test_m2_a_file_still_completes_under_a_flood(self):
        data, body = self.file(b'flood' * 200)
        infos = frames(data, 9, 200)
        for n, info in enumerate(infos):
            self.feed([info])
            self.feed([F.build_broadcast(0x9000 + n * 10 + k, 0, 300, b'p') for k in range(10)], src='MD3BAD')
        with open(os.path.join(self.dir, 'in', 'MD1SRV', 'gruss.txt'), 'rb') as fh:
            self.assertEqual(fh.read(), body)

    def test_s3_quarantine_counted_on_disk(self):
        data, body = self.file(b'a' * 3000)
        self.feed(frames(data, 9, 200))
        self.assertEqual(self.rx.quarantine_bytes(), len(body))
        os.remove(os.path.join(self.dir, 'in', 'MD1SRV', 'gruss.txt'))        # the sysop cleans up
        self.assertEqual(self.rx.quarantine_bytes(), 0)
        with open(os.path.join(self.dir, 'in', 'MD1SRV', 'other.bin'), 'wb') as fh:
            fh.write(b'x' * 500)                                               # no index entry: counted
        self.assertEqual(self.rx.quarantine_bytes(), 500)

    def test_s4_duplicate_of_a_deleted_file_kept_again(self):
        data, body = self.file(b'b' * 300)
        self.feed(frames(data, 9, 100))
        os.remove(os.path.join(self.dir, 'in', 'MD1SRV', 'gruss.txt'))
        self.feed(frames(data, 10, 100))
        self.assertIn('gruss_1.txt', self.received())        # its old .pfh.json is never overwritten
        self.assertNotIn('duplicate', self.rx.counters)
        self.assertTrue(all(os.path.isfile(h[3]) for h in self.history[1:]))


class TestWorker(unittest.TestCase):
    """ S1/S2: the port thread queues; the worker builds the receiver, feeds it and keeps house """

    def test_worker(self):
        rx = mock.Mock()
        made = mock.Mock(return_value=rx)
        worker = pb_rx.RxWorker(rx_fn=made, start=False, maxsize=2)
        made.assert_not_called()                             # nothing loaded before the first frame
        item = (1, 'MD1SRV', 'QST-1', 0xBB, 'UI', b'abc')
        self.assertTrue(worker.offer(item) and worker.offer(item))
        self.assertFalse(worker.offer(item))                 # full: dropped, counted
        self.assertEqual(worker.dropped, 1)
        self.assertTrue(worker.process_one(0))
        rx.on_frame.assert_called_once_with(*item)
        rx.on_frame.side_effect = RuntimeError('boom')
        self.assertTrue(worker.process_one(0))               # an error never ends the worker
        self.assertFalse(worker.process_one(0))              # empty: housekeeping
        rx.housekeeping.assert_called_once_with()

    def test_thread(self):
        import threading
        done = threading.Event()
        rx = mock.Mock()
        rx.on_frame.side_effect = lambda *a: done.set()
        worker = pb_rx.RxWorker(rx_fn=lambda: rx)
        worker.offer((1, 'MD1SRV', 'QST-1', 0xBB, 'UI', b'abc'))
        self.assertTrue(done.wait(5))
        self.assertNotEqual(rx.on_frame.call_args, None)


if __name__ == '__main__':
    unittest.main()
