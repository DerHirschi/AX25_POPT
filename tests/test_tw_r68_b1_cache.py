"""
Testwache R68 (KOORDINATION: BBS B1 cache J1 5462d9071): BinEncoder against its stated behaviour, own encoder stub.
- every mail encoded once, also 2000 short ones over the budget and several builds;
- a result made is never lost before a build took it (no re-encode), taken ones stay a small cache;
- the RAM of results not yet taken is bounded in bytes (PENDING_MAX_BYTES), the worker goes on after a take;
- a bulletin for several partners: one encoding;
- results whose mail left the queue (never taken) must not stall the mails still queued for PENDING_MAX_S.
"""
import cli  # noqa: F401
import threading
import time
import unittest
from collections import Counter
from unittest import mock

from bbs import bbs_bin_encode as be
from bbs.bbs_bin_encode import BinEncoder


class Enc:
    def __init__(self, size=None):
        self.n, self.size, self.lock = Counter(), size, threading.Lock()

    def __call__(self, content, title):
        with self.lock:
            self.n[(title, bytes(content))] += 1
        return b'E' * self.size if self.size else b'E' + bytes(content)


def wait(cond, s=10.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.002)
    return False


class TestB1Cache(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(be, 'SYNC_BUDGET_S', 0.0)     # everything goes to the worker
        p.start()
        self.addCleanup(p.stop)

    def mails(self, n, size=300):
        return [(f'BID{i}', f'T{i}', (b'%05d' % i) * (size // 5)) for i in range(n)]

    def build(self, enc, mails):
        enc.begin_round()
        return [enc.get(*m) for m in mails]

    def test_2000_short_mails_each_once(self):
        stub = Enc()
        enc = BinEncoder(encode=stub)
        mails = self.mails(2000)
        got = self.build(enc, mails)
        for _ in range(200):
            if all(g is not None for g in got):
                break
            wait(lambda: not enc.busy(), 0.05)
            got = self.build(enc, mails)
        self.assertTrue(all(g is not None for g in got), f'{got.count(None)} never ready')
        self.assertEqual(max(stub.n.values()), 1, f'{sum(stub.n.values())} encodings for 2000 mails')
        self.assertEqual(got[7], b'E' + mails[7][2])

    def test_bulletin_for_five_partners_once(self):
        stub = Enc()
        enc = BinEncoder(encode=stub)
        m = ('BIDX', 'Bull', b'x' * 20000)
        for _ in range(3):
            enc.begin_round()
            for _p in range(5):
                enc.get(*m)
            wait(lambda: not enc.busy())
        self.assertEqual(sum(stub.n.values()), 1)

    def test_untaken_bytes_bounded_and_worker_goes_on(self):
        stub = Enc(size=1024 * 1024)
        with mock.patch.object(be, 'PENDING_MAX_BYTES', 4 * 1024 * 1024):
            enc = BinEncoder(encode=stub)
            mails = self.mails(20)
            self.build(enc, mails)
            wait(lambda: enc._worker is None or not enc._worker.is_alive(), 5)
            time.sleep(0.1)
            with enc._lock:
                held = enc._untaken_bytes()
            self.assertLessEqual(held, 4 * 1024 * 1024 + 1024 * 1024, 'over the RAM bound')
            self.assertTrue(enc.busy(), 'should pause with work left')
            done = 0
            for _ in range(100):
                done = sum(g is not None for g in self.build(enc, mails))
                if done == 20:
                    break
                wait(lambda: False, 0.03)
            self.assertEqual(done, 20, 'paused worker never went on')
            self.assertEqual(max(stub.n.values()), 1)

    def test_untaken_of_gone_mails_do_not_stall_queued_ones(self):
        """ the RAM bound is full of results whose mails left the queue (killed / sent elsewhere): a mail that is
        still queued must get its result within some builds, not after PENDING_MAX_S (1 h) """
        stub = Enc(size=1024 * 1024)
        with mock.patch.object(be, 'PENDING_MAX_BYTES', 4 * 1024 * 1024):
            enc = BinEncoder(encode=stub)
            gone = self.mails(5)
            self.build(enc, gone)
            wait(lambda: not enc.busy() or enc._worker is None, 5)
            time.sleep(0.1)
            live = [('LIVE', 'L', b'l' * 400)]
            got = None
            for _ in range(50):
                got = self.build(enc, live)[0]        # the gone ones are no longer asked for
                if got is not None:
                    break
                wait(lambda: False, 0.03)
            self.assertIsNotNone(got, 'a queued mail stalls behind results nobody takes (until PENDING_MAX_S)')

    def test_baseline_sync_small(self):
        with mock.patch.object(be, 'SYNC_BUDGET_S', 10.0):
            stub = Enc()
            enc = BinEncoder(encode=stub)
            self.assertEqual(enc.get('B', 'T', b'abc'), b'Eabc')


if __name__ == '__main__':
    unittest.main()
