"""
KOORDINATION>BBS-264 (user: WP after the FBB standard, send only what changed): nothing empty or unchanged goes
out.
- WP out: a mail whose lines are all dropped is not sent (test_bbs_wp_out_t1_r79 test_no_lines_no_mail_cursor_moves,
  checked here once more); a /U line only for a real change - the sysop setting the value the user gave already
  makes no new line (UserDB wp_rev), a learned value the sysop takes over does (it is new in WP).
- WP server: an answer with only the footer (nothing new since the last '?', a pattern without a hit) is not sent;
  a named call without a hit still gets its '*** not found' line, as FBB.
Counter tests for each. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import unittest

from bbs import bbs_wp_link as link
import test_userdb_p122_s4 as s4
from test_bbs_wp_link_t4 import Base, FakeBBS, record

HOME = 'MD1BOX.#NRW.DEU.EU'


class WpLines(s4.WpRows):
    def calls(self, cursor):
        rows, cursor = self.rows(cursor)
        return [r['call'] for r in rows], cursor

    def test_sysop_repeating_the_user_value_makes_no_line(self):
        self.put(self.a, 'MD5ABC', zip='12345', home_bbs=HOME)
        calls, cur = self.calls(0)
        self.assertEqual(calls, ['MD5ABC'])
        self.put(self.a, 'MD5ABC', src='M', zip='12345')
        self.assertEqual(self.calls(cur)[0], [])
        self.put(self.a, 'MD5ABC', src='M', zip='54321')                   # counter test: a real change
        self.assertEqual(self.calls(cur)[0], ['MD5ABC'])

    def test_sysop_taking_a_learned_value_makes_a_line(self):
        self.put(self.a, 'MD5ABC', zip='12345', home_bbs=HOME)
        _calls, cur = self.calls(0)
        self.put(self.a, 'MD5ABC', src='W', qth='Ort')                     # learned: no WP line
        calls, cur = self.calls(cur)
        self.assertEqual(calls, [])
        self.put(self.a, 'MD5ABC', src='M', qth='Ort')                     # now the sysop says so: new in WP
        self.assertEqual(self.calls(cur)[0], ['MD5ABC'])

    def test_same_value_same_source_makes_no_line(self):
        self.put(self.a, 'MD5ABC', zip='12345', home_bbs=HOME)
        _calls, cur = self.calls(0)
        self.put(self.a, 'MD5ABC', zip='12345')
        self.assertEqual(self.calls(cur)[0], [])


for _name in [n for n in dir(s4.WpRows) if n.startswith('test_')]:
    setattr(WpLines, _name, None)           # the tests of WpRows run in their own module


class Server(Base):
    def test_nothing_new_since_the_last_ask_no_reply(self):
        bbs = FakeBBS()
        bbs.user_db.wp_rows.side_effect = lambda cursor, limit: ([], cursor)
        self.assertEqual(link.on_wp_pn(bbs, record('? \r')), 'served')
        self.assertEqual(bbs.queued, [])
        self.assertEqual(self.sec.audits[-1][2]['reason'], 'nothing_new')

    def test_pattern_without_a_hit_no_reply(self):
        bbs = FakeBBS()
        link.on_wp_pn(bbs, record('MD9* ?\r'))
        self.assertEqual(bbs.queued, [])

    def test_named_call_without_a_hit_answers_not_found(self):
        bbs = FakeBBS()
        link.on_wp_pn(bbs, record('MD7XYZ ?\r'))
        (mid, _via), = bbs.queued
        self.assertIn(b'***  MD7XYZ not found.', bbs.msgs[mid]['msg'])

    def test_counter_a_hit_is_sent(self):
        bbs = FakeBBS()
        link.on_wp_pn(bbs, record('? \r'))
        (mid, _via), = bbs.queued
        self.assertIn(b'On ', bbs.msgs[mid]['msg'])


class OutAllDropped(Base):
    def test_no_lines_no_mail(self):
        from test_bbs_wp_out_t1_r79 import T0, Task
        case = Task('test_no_lines_no_mail_cursor_moves')
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.udb.wp_rows.side_effect = lambda cursor, limit: ([dict(call='BAD CALL')], 3)
        self.assertEqual(case.box._wp_out_task(T0), 0)
        case.box.new_msg.assert_not_called()


if __name__ == '__main__':
    unittest.main()
