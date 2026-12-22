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



class TestSoll(unittest.TestCase):

    def test_mode_with_many_names(self):
        """ SOLL-1: few OPER lines, only for a change """
        e, clk = engine()
        out_b, _ = open_host(e, 'B', 'md3gx')
        open_host(e, 'A', 'md2gx')
        for i in range(20):
            line(e, 'A', f'USER md{i}us md2gx {int(clk.t)} -1 5 ')
        clk.t += 20
        e.tick()
        out_b.clear()
        names = ' '.join(f'md{i}us' for i in range(1000))
        line(e, 'A', f'MODE 5 +o {names}')
        opers = re.findall(r'OPER md2gx 5 ', sent(out_b))
        self.assertEqual(len(opers), 16)
        out_b.clear()
        line(e, 'A', f'MODE 5 +o md1us md2us')
        self.assertEqual(re.findall(r'OPER ', sent(out_b)), [])

    def test_one_link_cannot_fill_the_tables(self):
        """ SOLL-2: with another link up, one link gets 3/4 of remote users and destinations """
        e, clk = engine()
        e.limits['remote_users_max'] = 40
        e.limits['dests_max'] = 20
        open_host(e, 'B', 'md3gx')
        open_host(e, 'A', 'md2gx')
        for i in range(60):
            line(e, 'A', f'USER md{i}us md2gx {int(clk.t)} -1 0 ')
            line(e, 'A', f'DEST md{i}dx 5 v1')
        self.assertEqual(sum(1 for r in e._remote.values() if r.link_id == 'A'), 30)
        self.assertEqual(sum(1 for d in e._dests.values() if d.link_id == 'A'), 15)
        line(e, 'B', f'USER md9zz md3gx {int(clk.t)} -1 0 ')
        self.assertTrue(any(r.link_id == 'B' for r in e._remote.values()))


if __name__ == '__main__':
    unittest.main()
