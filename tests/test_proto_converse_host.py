"""Protocol tests: converse host links (conversd Ping-Pong as TNN), limits and robustness.

Engine only (converse.engine.ConverseEngine), fake clock, no network. Host names and calls are
invented (md<n>tw<x>). Findings stay as expectedFailure until the owner fixes them.
"""
import glob
import json
import logging
import os
import unittest

import cli  # noqa: F401  (import order as in PoPT)
from converse.engine import ConverseEngine
from tests.proto_helpers import rng, mutate, FUZZ_CASES, LogCounter

HOST = b'/\xff\x80'


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def engine():
    clk = Clock()
    e = ConverseEngine('md1twa', clock=clk)
    return e, clk


def open_host(e, link_id, host, peer):
    closed = []
    out = []
    e.link_open(link_id, out.append, closer=lambda *a: closed.append(a), peer=peer)
    e.link_input(link_id, HOST + b'HOST ' + host + b' PoPT-cv2 Admpun')
    return out, closed


def join(e, clk, link_id, name, host, channel):
    clk.t += 0.06                       # 16 lines/s: below the link rate limit (200 per 10 s)
    return e.link_input(link_id, HOST + b'USER %s %s 0 -1 %d' % (name, host, channel))


class TestConverseHostBasics(unittest.TestCase):

    def test_handshake_and_user_join(self):
        e, clk = engine()
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        self.assertIn('L0', e._links)
        join(e, clk, 'L0', b'md5twu', b'md2twx', 7)
        self.assertIn(7, e._channels)
        self.assertEqual(1, len(e._remote))

    def test_user_leaves_drops_empty_channel(self):
        e, clk = engine()
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        join(e, clk, 'L0', b'md5twu', b'md2twx', 7)
        clk.t += 1
        e.link_input('L0', HOST + b'USER md5twu md2twx 0 7 -1')
        self.assertNotIn(7, e._channels)
        self.assertEqual(0, len(e._remote))


class TestConverseHostLimits(unittest.TestCase):

    def test_dests_capped(self):
        e, clk = engine()
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        for n in range(int(e.limits['dests_max']) + 50):
            clk.t += 0.06
            e.link_input('L0', HOST + b'DEST md%dtwd %d PoPT' % (n, 100 + n))
        self.assertLessEqual(len(e._dests), int(e.limits['dests_max']))

    def test_new_link_survives_handshake_with_many_channel_memberships(self):
        """ BEFUND (Testwache 22.12.): the state dump to a new neighbour (_dump) goes out in ONE
        delivery; above link_queue (131072 bytes) the new link is dropped with 'queue overflow'.
        About 4000 user/channel memberships reach that: one remote user joining 4000 channels, or
        100 users in 40 channels each. Every later host link (and every reconnect) then fails in
        the handshake: the backbone stays split. Nothing caps the channels of one remote user. """
        e, clk = engine()
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        for c in range(1, 4001):
            join(e, clk, 'L0', b'md5twu', b'md2twx', c)
        _out, closed = open_host(e, 'L1', b'md3twx', 'MD3TWX')
        self.assertEqual([], closed)
        self.assertIn('L1', e._links)

    def test_channels_per_remote_user_capped(self):
        """ BEFUND (same): one remote user may hold any number of channels (up to 32768), each a
        Channel object and a line in every dump; remote_users_max (500) caps only the users. """
        e, clk = engine()
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        for c in range(1, 2001):
            join(e, clk, 'L0', b'md5twu', b'md2twx', c)
        ru = next(iter(e._remote.values()))
        self.assertLess(len(ru.channels), 1000)


class TestConverseHostFuzz(unittest.TestCase):

    WORDS = ('user', 'cmsg', 'umsg', 'dest', 'invi', 'away', 'oper', 'mode', 'topi', 'udat',
             'uadd', 'ping', 'pong', 'rout', 'link', 'host', 'u', 'c', 'xyz')

    def _tok(self, r):
        c = r.random()
        if c < .3:
            return str(r.choice((0, 1, -1, -2, 32767, 32768, 99999999999, r.randint(-5, 40000))))
        if c < .5:
            return r.choice(('md5twu', 'conversd', 'md2twx', 'md1twa', 'a:b', '@', '', 'x' * 300))
        if c < .6:
            return r.choice(('+t', '-t', '+s', '+p', '-o', '+o', '+i', '+m'))
        return ''.join(chr(r.randint(32, 255)) for _ in range(r.randint(0, 12)))

    def test_random_host_lines_no_error(self):
        r = rng('converse-host')
        e, clk = engine()
        for i in range(3):
            open_host(e, 'L%d' % i, b'md%dtwx' % (i + 2), 'MD%dTWX' % (i + 2))
        e.login('U0', 'MD5TWA', lambda d: None, channel=0)
        with LogCounter() as logs:
            for _ in range(FUZZ_CASES * 10):
                clk.t += r.random()
                line = '/\xff\x80' + r.choice(self.WORDS).upper() + ' ' + \
                       ' '.join(self._tok(r) for _ in range(r.randint(0, 7)))
                raw = line.encode('latin-1')
                if r.random() < .2:
                    raw = mutate(r, raw, keep_head=3)
                lid = 'L%d' % r.randint(0, 2)
                if not e.link_input(lid, raw):
                    open_host(e, lid, b'md9tw' + lid.encode(), 'MD9TW' + lid)
        self.assertEqual(0, logs.count, [x.getMessage()[:120] for x in logs.records[:3]])
        self.assertLessEqual(len(e._dests), int(e.limits['dests_max']))
        self.assertLessEqual(len(e._remote), int(e.limits['remote_users_max']))


class TestConverseHostDestNames(unittest.TestCase):
    """ Real TNN traffic (anonymized corpus, KOORDINATION 22.12.): 'DEST  28 pp-3.13t' with an EMPTY name """

    def _dests_after(self, *lines):
        e, clk = engine()
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        with LogCounter() as logs:
            for line in lines:
                clk.t += 1
                self.assertTrue(e.link_input('L0', HOST + line))
        self.assertEqual(0, logs.count)
        return set(e._dests) - {'md2twx'}

    def test_real_dest_with_name_kept(self):
        self.assertEqual(self._dests_after(b'DEST md3twy 5 pp-3.13t'), {'md3twy'})

    def test_bare_dest_ignored(self):
        self.assertEqual(self._dests_after(b'DEST', b'DEST ', b'DEST   '), set())

    def test_empty_name_makes_no_destination(self):
        self.assertEqual(self._dests_after(b'DEST  28 pp-3.13t', b'DEST  3 pp-3.13t'), set())

    def test_dest_name_must_be_a_host_name(self):
        self.assertEqual(self._dests_after(b'DEST \t 5 x', b'DEST :x 5 r', b'DEST 28 5 r'), set())


# the replay fixture of DEV-Converse (name follows the corpus length: host_link_anon_3h.json, _5h.json, ...)
_CORPUS = (sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'converse_replay',
                                         'host_link_anon_*.json'))) or [''])[-1]


@unittest.skipUnless(bool(_CORPUS), 'no converse replay corpus (DEV-Converse)')
class TestConverseHostCorpusFuzz(unittest.TestCase):
    """ the received lines of the real corpus (DEV-Converse replay), mutated: no error, limits hold """

    def test_mutated_corpus_lines(self):
        with open(_CORPUS, encoding='utf-8') as fh:
            rows = json.load(fh)
        lines = [('/\xff\x80' + r['cmd'] + ''.join(' ' + a for a in r.get('args', []))).encode('latin-1', 'replace')
                 for r in rows if r.get('dir') == 'rx']
        self.assertTrue(lines)
        r = rng('converse-corpus')
        e, clk = engine()
        for i in range(3):
            open_host(e, 'L%d' % i, b'md%dtwx' % (i + 2), 'MD%dTWX' % (i + 2))
        with LogCounter() as logs:
            for _ in range(FUZZ_CASES * 10):
                clk.t += r.random()
                raw = r.choice(lines)
                for _ in range(r.randint(0, 3)):
                    raw = mutate(r, raw, keep_head=3)
                lid = 'L%d' % r.randint(0, 2)
                if not e.link_input(lid, raw):
                    open_host(e, lid, b'md9tw' + lid.encode(), 'MD9TW' + lid)
        self.assertEqual(0, logs.count, [x.getMessage()[:120] for x in logs.records[:3]])
        self.assertLessEqual(len(e._dests), int(e.limits['dests_max']))
        self.assertLessEqual(len(e._remote), int(e.limits['remote_users_max']))


if __name__ == '__main__':
    logging.disable(logging.CRITICAL)
    unittest.main()
