"""
R73 (gap audit L2, KOORDINATION): links_max, host_timeout, link_fwd_lines and link_fwd_len of
POPT_CFG['converse']['host_limits'] were allowed by the config (cfg/converse_cfg.HOST_LIMIT_RANGES) but never taken
over by the core (cli/LocalConverse._HOST_LIMIT_KEYS had the other eight). Now reload_cfg takes them over.

One test per value: set in the settings store, reload_cfg, then the engine of LocalConverse behaves by it (links
in memory as in test_converse_hosts). Without the setting the built-in value stays (cfg/converse_const.HOST_LIMITS).
"""
import unittest

from cfg.converse_const import HOST_LIMITS
from test_converse_hosts import Net, engine
from test_converse_links import TestSysopInterface

NEW_KEYS = ('links_max', 'host_timeout', 'link_fwd_lines', 'link_fwd_len')


class _Limits(TestSysopInterface):
    """ the station A of test_converse_links (LocalConverse, settings in self.store) """

    def reload(self, **limits):
        self.store['host_limits'] = dict(limits)
        self.A.lc.reload_cfg()
        return self.A.lc.engine

    def middle(self, eng):
        """ md8nod -> eng -> md9nod: an unknown host command from md8nod is passed on to md9nod """
        self.net = Net()
        left, right = engine('md8nod', self.clock), engine('md9nod', self.clock)
        self.net.link(left, eng)
        self.net.link(eng, right)
        return 'from-md8nod'

    def passed_on(self, eng, link_id, lines):
        before = len(self.net.wire)
        for line in lines:
            eng.link_input(link_id, line)
        self.net.pump()
        return sum(d.count(b'XXXX') for _h, d in self.net.wire[before:])


class TestHostLimitsTakenOver(_Limits):
    def test_links_max(self):
        eng = self.reload(links_max=1)
        self.assertEqual(eng.limits['links_max'], 1)
        self.assertTrue(eng.link_open('x', lambda d: None))
        self.assertFalse(eng.link_open('y', lambda d: None))          # the table is full at 1
        eng.link_close('x')
        self.reload()
        self.assertEqual(eng.limits['links_max'], HOST_LIMITS['links_max'])

    def test_host_timeout(self):
        eng = self.reload(host_timeout=20)
        self.assertEqual(eng.limits['host_timeout'], 20)
        closed = []
        eng.link_open('x', lambda d: None, closed.append, peer='md9nod')
        self.clock.t += 21
        eng.tick()
        self.assertEqual(closed, ['timeout'])                           # no /..HOST within 20 s
        self.reload(host_timeout=600)
        eng.link_open('y', lambda d: None, closed.append, peer='md9nod')
        self.clock.t += 120
        eng.tick()
        self.assertEqual(closed, ['timeout'])                           # 600 s: still waiting

    def test_link_fwd_lines(self):
        eng = self.reload(link_fwd_lines=2)
        self.assertEqual(eng.limits['link_fwd_lines'], 2)
        link_id = self.middle(eng)
        self.clock.t += 11                                              # the handshake used the window
        lines = [f'/\xff\x80XXXX {i}'.encode('latin-1') for i in range(5)]
        self.assertEqual(self.passed_on(eng, link_id, lines), 2)
        self.reload()
        self.clock.t += 11
        self.assertEqual(self.passed_on(eng, link_id, lines), 5)        # built-in 20

    def test_link_fwd_len(self):
        eng = self.reload(link_fwd_len=32)
        self.assertEqual(eng.limits['link_fwd_len'], 32)
        link_id = self.middle(eng)
        self.clock.t += 11
        line = b'/\xff\x80XXXX ' + b'a' * 40
        self.assertEqual(self.passed_on(eng, link_id, [line]), 0)       # longer than 32
        self.reload()
        self.clock.t += 11
        self.assertEqual(self.passed_on(eng, link_id, [line]), 1)       # built-in 256

    def test_out_of_range_clamped_by_the_config(self):
        eng = self.reload(links_max=99, link_fwd_len=1)
        self.assertEqual((eng.limits['links_max'], eng.limits['link_fwd_len']), (10, 16))

    def test_all_settable_keys_taken_over(self):
        from cfg.converse_cfg import HOST_LIMIT_RANGES
        from cli.LocalConverse import _HOST_LIMIT_KEYS
        self.assertEqual(sorted(_HOST_LIMIT_KEYS), sorted(HOST_LIMIT_RANGES))
        for key in NEW_KEYS:
            self.assertIn(key, _HOST_LIMIT_KEYS)


if __name__ == '__main__':
    unittest.main()
