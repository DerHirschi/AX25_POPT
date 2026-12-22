"""Hardening review R40 (SECURITY>CONVERSE-10) of the converse host links: engine only, fake clock,
made-up names (md<n>gx), no transport, no network."""
import re
import unittest
from unittest.mock import patch

from converse import texts
from tests.test_converse_guard import User, engine, line, open_host, sent


class TestNoCascade(unittest.TestCase):
    """ MUSS-1: a link that goes away sends all leave lines at once; that must not drop the others """

    def test_leave_lines_go_out_in_pieces(self):
        e, clk = engine()
        e.limits['link_queue'] = 4096           # a piece: 1024 bytes
        out_b, closed_b = open_host(e, 'B', 'md3gx')
        out_a, closed_a = open_host(e, 'A', 'md2gx')
        for i in range(150):
            line(e, 'A', f'USER md{i}us md2gx {int(clk.t)} -1 {i % 20} ')
        for _ in range(40):
            clk.t += 1
            e.tick()
        out_b.clear()
        e.link_close('A', 'gone')
        self.assertEqual(closed_b, [])
        self.assertTrue(max(len(chunk) for chunk in out_b) <= 1024 + 200)
        for _ in range(40):
            clk.t += 1
            e.tick()
        self.assertEqual(closed_b, [])
        leaves = re.findall(r'USER md\d+us md2gx \d+ \d+ -1', sent(out_b))
        self.assertEqual(len(leaves), 150)
        self.assertEqual(e._links['B'].backlog_bytes, 0)


class TestNetTimes(unittest.TestCase):
    """ MUSS-2: times from the net far in the future """

    def test_topic_from_the_future_is_dropped(self):
        e, clk = engine()
        u = User(e, 'MD5GX', channel=7)
        open_host(e, 'A', 'md2gx')
        u.out()
        line(e, 'A', f'TOPI md2us md2gx {10 ** 15} 7 far away')
        self.assertIsNone(e._channels[7].topic or None)
        line(e, 'A', f'TOPI md2us md2gx {int(clk.t)} 7 now')
        self.assertEqual(e._channels[7].topic, 'now')
        v = User(e, 'MD6GX', channel=7)
        self.assertTrue(v.ok)
        self.assertIn(7, e._users[v].channels)

    def test_user_and_away_times(self):
        e, clk = engine()
        open_host(e, 'A', 'md2gx')
        line(e, 'A', f'USER md2us md2gx {10 ** 15} -1 0 ')
        ru = next(iter(e._remote.values()))
        self.assertTrue(all(t <= clk.t for t in ru.join_time.values()))
        line(e, 'A', f'AWAY md2us md2gx {10 ** 15} gone')
        self.assertEqual(ru.away, '')
        u = User(e, 'MD5GX', channel=0)
        self.assertTrue(u.ok)
        self.assertTrue(u.say('/who'))

    def test_ts_never_raises(self):
        self.assertEqual(texts.ts(10 ** 18, 1_000_000.0), ' --:--')

    def test_failed_login_leaves_nothing(self):
        e, clk = engine()
        with patch.object(type(e), '_login', side_effect=OverflowError('test')), \
                self.assertLogs('PoPT', 'ERROR') as logs:
            u = User(e, 'MD5GX')
        self.assertIn('login of MD5GX failed', logs.output[0])
        self.assertFalse(u.ok)
        self.assertEqual(e._users, {})
        self.assertTrue(User(e, 'MD5GX').ok)


if __name__ == '__main__':
    unittest.main()
