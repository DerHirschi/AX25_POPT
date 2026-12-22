"""State dump to a new host neighbour in pieces, and limits of remote channel memberships.

Finding DEV-Testwache 22.12. (TESTWACHE>CONVERSE-1): the dump went out in ONE delivery; above
link_queue every new host link was dropped ('queue overflow') from about 4000 memberships on.
Engine only, fake clock, made-up names (md<n>tw<x>).
"""
import unittest

import cli  # noqa: F401  (import order as in PoPT)
from converse.engine import ConverseEngine

HOST = b'/\xff\x80'


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def engine(**limits):
    clk = Clock()
    return ConverseEngine('md1twa', clock=clk, limits=limits), clk


def open_host(e, link_id, host, peer, pending=None):
    closed, out = [], []
    e.link_open(link_id, out.append, closer=lambda *a: closed.append(a), peer=peer, pending=pending)
    e.link_input(link_id, HOST + b'HOST ' + host + b' PoPT-cv2 Admpun')
    return out, closed


def join(e, clk, link_id, name, host, channel):
    clk.t += 0.06                       # below the link rate limit (200 per 10 s)
    return e.link_input(link_id, HOST + b'USER %s %s 0 -1 %d' % (name, host, channel))


def fill(e, clk, links, members):
    """ `members` memberships: users of 40 channels each, spread over the given links """
    n = 0
    user = 0
    while n < members:
        link_id, host = links[user % len(links)]
        for c in range(1, 41):
            if n >= members:
                break
            join(e, clk, link_id, b'md%dtwu' % user, host, c)
            n += 1
        user += 1


class TestDump(unittest.TestCase):

    def test_new_link_survives_handshake_with_many_channel_memberships(self):
        """ Testwache test: 4000 joins of one remote user (capped to chan_per_remote), new link stays """
        e, clk = engine()
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        for c in range(1, 4001):
            join(e, clk, 'L0', b'md5twu', b'md2twx', c)
        _out, closed = open_host(e, 'L1', b'md3twx', 'MD3TWX')
        self.assertEqual([], closed)
        self.assertIn('L1', e._links)

    def test_channels_per_remote_user_capped(self):
        e, clk = engine()
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        for c in range(1, 2001):
            join(e, clk, 'L0', b'md5twu', b'md2twx', c)
        ru = next(iter(e._remote.values()))
        self.assertEqual(len(ru.channels), int(e.limits['chan_per_remote']))
        self.assertGreater(e.stats['members_cut'], 0)

    def test_memberships_per_link_capped(self):
        e, clk = engine(remote_members_link=300)
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        fill(e, clk, [('L0', b'md2twx')], 400)
        self.assertEqual(sum(len(r.channels) for r in e._remote.values()), 300)

    def test_20000_memberships_dump_in_pieces(self):
        """ 20 000 memberships over three links: a fourth link survives the handshake; its dump goes
        out in pieces of at most link_queue // 4, only while the transport has room, in order """
        e, clk = engine(link_rate_lines=0, dump_max=4 * 1048576)
        links = [('L0', b'md2twx'), ('L1', b'md3twx'), ('L2', b'md4twx')]
        for link_id, host in links:
            open_host(e, link_id, host, host.decode().upper())
        fill(e, clk, links, 20000)
        self.assertEqual(sum(len(r.channels) for r in e._remote.values()), 20000)
        busy = [0]
        out, closed = open_host(e, 'L3', b'md5twx', 'MD5TWX', pending=lambda: busy[0])
        self.assertEqual([], closed)
        part = int(e.limits['link_queue']) // 4
        self.assertTrue(all(len(chunk) <= part + 600 for chunk in out))
        sent_first = len(out)
        busy[0] = part                  # the transport is busy: nothing more goes out
        e.tick()
        self.assertEqual(len(out), sent_first)
        busy[0] = 0
        for _ in range(200):
            if not e._links['L3'].backlog:
                break
            e.tick()
        self.assertFalse(e._links['L3'].backlog)
        self.assertIn('L3', e._links)
        text = b''.join(out)
        self.assertEqual(text.count(b'USER '), 20000)
        self.assertNotIn('dump_cut', e.stats)

    def test_dump_cut_at_dump_max(self):
        e, clk = engine(link_rate_lines=0, dump_max=65536)
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        fill(e, clk, [('L0', b'md2twx')], 3000)
        out, closed = open_host(e, 'L1', b'md3twx', 'MD3TWX')
        for _ in range(50):
            e.tick()
        self.assertEqual([], closed)
        self.assertEqual(e.stats['dump_cut'], 1)
        self.assertLessEqual(len(b''.join(out)), 65536 + 200)

    def test_live_lines_wait_behind_the_dump(self):
        """ order of the state: a quit after the dump began comes after the join of the dump """
        e, clk = engine(link_rate_lines=0)
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        fill(e, clk, [('L0', b'md2twx')], 3000)
        busy = [10 ** 9]                # the transport takes nothing yet
        out, closed = open_host(e, 'L1', b'md3twx', 'MD3TWX', pending=lambda: busy[0])
        e.link_input('L0', HOST + b'USER md0twu md2twx 0 1 -1')         # leaves channel 1
        busy[0] = 0
        for _ in range(50):
            e.tick()
        text = b''.join(out)
        lines = [l for l in text.split(b'\r') if l.startswith(HOST + b'USER md0twu md2twx ')]
        fields = [l.split(b' ')[4:6] for l in lines]
        self.assertEqual(fields[0], [b'-1', b'1'])                  # joined channel 1 (dump) ...
        self.assertEqual(fields[-1], [b'1', b'-1'])                 # ... and left it afterwards

    def test_backlog_bounded(self):
        """ a partner that takes nothing: live lines behind the dump never grow without end """
        e, clk = engine(link_rate_lines=0, dump_max=65536, link_queue=8192)
        open_host(e, 'L0', b'md2twx', 'MD2TWX')
        fill(e, clk, [('L0', b'md2twx')], 3000)
        out, closed = open_host(e, 'L1', b'md3twx', 'MD3TWX', pending=lambda: 10 ** 9)
        for n in range(3000):
            e.link_input('L0', HOST + b'USER md0twu md2twx 0 1 1 text %d' % n)     # personal text
            e.tick()
            if closed:
                break
        self.assertEqual(closed[0][0], 'queue overflow')
        self.assertNotIn('L1', e._links)


if __name__ == '__main__':
    unittest.main()
