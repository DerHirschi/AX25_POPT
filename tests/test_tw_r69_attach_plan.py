"""
Testwache R69 hunt PRIO 88 (bbs_forward.md 3.9 / 3.11, blind against the spec): bbs.attach_plan "an upper bound:
a ZIP is taken as stored, deflate only makes it smaller" - the estimate of parts and bytes must never be below
what the send really makes (pack + plan), also for files that do not compress (random data, already packed
types), several files, equal names (the ZIP renames _2), long names. And too_big for a bulletin.
"""
import cli  # noqa: F401
import os
import random
import unittest

from bbs import bbs_attach as ba


def real(files, use_zip=True):
    name, data = ba.pack(files, use_zip=use_zip, when=1798000000)
    return len(data), len(ba.plan(data, name, when=1798000000))


class TestPlanUpperBound(unittest.TestCase):
    def check(self, files, use_zip=True):
        est = ba.estimate([len(d) for _n, d in files], use_zip=use_zip)
        got_bytes, got_parts = real(files, use_zip)
        self.assertGreaterEqual(est['bytes'], got_bytes, f'estimate below the real data ({len(files)} files)')
        self.assertGreaterEqual(est['parts'], got_parts)

    def test_random_data_several_files(self):
        rnd = random.Random(7)
        for n_files in (2, 3, 8, 32):
            for size in (1, 100, 8555, 8556, 40000):
                files = [(f'f{i}.bin', rnd.randbytes(size) if hasattr(rnd, 'randbytes') else os.urandom(size))
                         for i in range(n_files)]
                if sum(len(d) for _n, d in files) > 400 * 1024:
                    continue
                with self.subTest(n=n_files, size=size):
                    self.check(files)

    def test_equal_and_long_names(self):
        long = 'x' * 60 + '.dat'
        files = [(long, os.urandom(500)) for _ in range(12)] + [('a.txt', b'1')] * 20
        self.check(files)

    def test_one_file_never_bigger(self):
        for name, data in (('a.bin', os.urandom(30000)), ('a.zip', os.urandom(30000)), ('a.txt', b'a' * 30000)):
            with self.subTest(name=name):
                self.check([(name, data)])
                self.check([(name, data)], use_zip=False)

    def test_bulletin_limits(self):
        self.assertFalse(ba.estimate([60 * 1024], typ='B')['too_big'])
        self.assertTrue(ba.estimate([70 * 1024], typ='B')['too_big'])
        self.assertTrue(ba.estimate([10], typ='B', pms_cfg={'attach_bl_max_kb': 0})['too_big'] is False)
        self.assertTrue(ba.estimate([9 * 8556], typ='B', pms_cfg={'attach_bl_max_kb': 512})['too_big'],
                        'more than 8 parts')
        self.assertFalse(ba.estimate([70 * 1024], typ='P')['too_big'])


if __name__ == '__main__':
    unittest.main()
