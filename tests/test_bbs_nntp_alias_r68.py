"""R68 NNTP live case (KOORDINATION>BBS-162, bbs_nntp.md 3.3 and 6.7): a reader subscribed by hand with the
rubric names of the box (GROUP AFU) got 411.

- GROUP / LISTGROUP take the rubric alone (no dot, any case), the answer names the group as listed;
- a name with a dot is only the full name; hidden and unknown rubrics stay 411; the lists never show the short
  form;
- the log of rubrics without a valid group name names them (repr, cut, at most 5);
- allow_plain on a loopback bind: one INFO line, not the WARNING "from every address".
Memory SQLite and the fakes of the POP3 tests; one server on 127.0.0.1:10093+n. Invented calls only.
"""
import unittest
from unittest import mock

from bbs.mail_server import newsfeed as nf
from bbs.mail_server import pop3_server as srv_mod
from pop3_fakes import context
from test_bbs_nntp_feed import World, add
from test_bbs_nntp_session import code, logged_in, world
from test_bbs_pop3_server import start


class Alias(unittest.TestCase):
    def test_group_by_rubric(self):
        ctx, _db, _c = world()
        s = logged_in(ctx)
        for line in (b'GROUP AMSAT', b'GROUP amsat', b'GROUP Amsat'):
            with self.subTest(line):
                self.assertEqual(s.handle(line).data, b'211 3 1 3 bbs.amsat\r\n')
        self.assertEqual(s.handle(b'NEXT').data[:6], b'223 2 ')
        self.assertTrue(s.handle(b'LISTGROUP AMSAT').data.startswith(b'211 3 1 3 bbs.amsat'))

    def test_full_name_only_with_a_dot(self):
        ctx, _db, _c = world()
        s = logged_in(ctx)
        for line in (b'GROUP x.amsat', b'GROUP bbs.amsat.x', b'GROUP NOSUCH', b'GROUP .amsat'):
            with self.subTest(line):
                self.assertEqual(code(s.handle(line)), b'411')

    def test_hidden_and_bad_rubrics_stay_out(self):
        w = World()
        self.assertIsNone(w.feed.group('ALLE'))         # hide_rubrics
        self.assertIsNone(w.feed.group('A-B'))          # no valid group name
        self.assertEqual(w.feed.group('dx').name, 'bbs.dx')

    def test_lists_give_the_full_name(self):
        ctx, _db, _c = world()
        s = logged_in(ctx)
        data = s.handle(b'LIST ACTIVE').data
        self.assertIn(b'bbs.amsat ', data)
        self.assertNotIn(b'\r\namsat ', data)


class SkippedLog(unittest.TestCase):
    def test_names_the_rubrics(self):
        w = World()
        for n, rubric in enumerate(('X_Y', 'lower', 'TOOLONGRUBRIC9', 'Z-1', 'Q.R', 'W W'), 20):
            add(w.db, n, rubric=rubric)
        w.db.db.conn.commit()
        with mock.patch.object(nf, 'logger') as log:
            w.feed.groups()
        text = log.info.call_args[0][0]
        self.assertIn("7 rubric(s) without a valid group name not offered: 'A-B', 'Q.R', 'TOOLONGRUBRI'", text)
        self.assertIn("'TOOLONGRUBRI'", text)            # cut
        self.assertIn('...', text)                       # more than 5

    def test_logged_once(self):
        w = World()
        with mock.patch.object(nf, 'logger') as log:
            w.feed.groups()
            w.clock[0] += nf.GROUPS_TTL + 1
            w.feed.groups()
        self.assertEqual(log.info.call_count, 1)


class PlainWarning(unittest.TestCase):
    def run_server(self, local=True):
        ctx = context()
        with mock.patch.object(srv_mod, 'logger') as log, \
                mock.patch.object(srv_mod, 'is_local_bind', return_value=local):
            server, _port = start(ctx, allow_plain=True)
            self.addCleanup(server.stop)
        return log

    def test_loopback_info_only(self):
        log = self.run_server(local=True)
        self.assertFalse(any('every address' in str(c) for c in log.warning.call_args_list))
        self.assertTrue(any('loopback only' in str(c) for c in log.info.call_args_list))

    def test_network_bind_warns(self):
        log = self.run_server(local=False)
        self.assertTrue(any('every address' in str(c) for c in log.warning.call_args_list))


if __name__ == '__main__':
    unittest.main()
