"""
Shared helpers for the protocol test groups tests/test_proto_<name>_*.py (DEV-Testwache).

- seeded random source: every fuzz case can be replayed (seed in the failure message)
- mutators for byte strings: truncate, extend, flip, duplicate, swap, insert
- guards: no new threads left behind, bounded buffers, counted log records
- long fuzz runs only with POPT_FUZZ_LONG=1 (not in the standard suite)

stdlib only.
"""
import logging
import os
import random
import threading
import unittest

SEED = int(os.environ.get('POPT_PROTO_SEED', '20261221'))
FUZZ_LONG = bool(os.environ.get('POPT_FUZZ_LONG'))
# cases per fuzz test: small in the standard suite, large in the long run
FUZZ_CASES = int(os.environ.get('POPT_FUZZ_CASES', '20000' if FUZZ_LONG else '300'))


def long_fuzz(test):
    """ decorator: the test runs only in the separate long fuzz run (POPT_FUZZ_LONG=1) """
    return unittest.skipUnless(FUZZ_LONG, 'long fuzz run only (POPT_FUZZ_LONG=1)')(test)


def rng(name: str) -> random.Random:
    """ own random source per test, fixed seed + test name (order of tests does not matter) """
    return random.Random('%d:%s' % (SEED, name))


def mutate(r: random.Random, data: bytes, keep_head: int = 0) -> bytes:
    """ one random damage: truncate, extend, flip a bit, set a byte, duplicate a slice, swap two slices,
        insert random bytes. keep_head: bytes at the start that stay untouched (e.g. a flag). """
    data = bytearray(data)
    if not data:
        return bytes(r.getrandbits(8) for _ in range(r.randint(1, 16)))
    kind = r.randrange(7)
    lo = min(keep_head, len(data))
    if kind == 0:                                       # truncated
        return bytes(data[:r.randint(0, len(data) - 1)])
    if kind == 1:                                       # too long
        return bytes(data + bytes(r.getrandbits(8) for _ in range(r.randint(1, 64))))
    pos = r.randint(lo, len(data) - 1) if len(data) > lo else len(data) - 1
    if kind == 2:                                       # one bit flipped
        data[pos] ^= 1 << r.randrange(8)
    elif kind == 3:                                     # one byte set
        data[pos] = r.getrandbits(8)
    elif kind == 4:                                     # slice duplicated
        end = r.randint(pos, len(data))
        data[pos:pos] = data[pos:end]
    elif kind == 5 and len(data) - lo >= 4:             # two slices swapped
        a = r.randint(lo, len(data) - 2)
        b = r.randint(a + 1, len(data) - 1)
        data[a], data[b] = data[b], data[a]
    else:                                               # random bytes inserted
        data[pos:pos] = bytes(r.getrandbits(8) for _ in range(r.randint(1, 8)))
    return bytes(data)


def split_random(r: random.Random, data: bytes, max_parts: int = 8):
    """ cut data at random points (stream arrives in blocks of any size) """
    if len(data) < 2:
        return [data]
    cuts = sorted(r.sample(range(1, len(data)), min(len(data) - 1, r.randint(1, max_parts))))
    return [data[a:b] for a, b in zip([0] + cuts, cuts + [len(data)])]


class ThreadGuard:
    """ with ThreadGuard(self): ... -> no thread started inside may still run afterwards """
    def __init__(self, test: unittest.TestCase, grace: float = 2.0):
        self._test, self._grace = test, grace

    def __enter__(self):
        self._before = set(threading.enumerate())
        return self

    def __exit__(self, *exc):
        if exc[0] is not None:
            return False
        left = [t for t in threading.enumerate() if t not in self._before and t.is_alive()]
        for t in left:
            t.join(self._grace)
        left = [t.name for t in left if t.is_alive()]
        self._test.assertEqual(left, [], 'threads still running after the test: %s' % left)
        return False


class LogCounter(logging.Handler):
    """ counts records of a logger at or above a level (log flooding check) """
    def __init__(self, logger_name: str = 'PoPT', level=logging.ERROR):
        super().__init__(level)
        self.records = []
        self._logger = logging.getLogger(logger_name)
        self._old_level = self._logger.level

    def emit(self, record):
        self.records.append(record)

    def __enter__(self):
        self._logger.addHandler(self)
        if self._logger.level > self.level or self._logger.level == logging.NOTSET:
            self._logger.setLevel(self.level)
        return self

    def __exit__(self, *exc):
        self._logger.removeHandler(self)
        self._logger.setLevel(self._old_level)
        return False

    @property
    def count(self):
        return len(self.records)
