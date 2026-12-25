"""
POP3 server of the PoPT BBS (spec pop3_spec 621689c74): read marks (3.4), DELE -> BBS trash in the UPDATE state
(3.5), dele_mode 'read', mails changed by the BOX meanwhile (3.6), DB failure at QUIT, revocation (6.16) and the
audit 'dele' (6.8). Real pms_in_msg / pms_hold_log in an in-memory SQLite DB. Skipped until DEV-BBS builds R57.
"""
import unittest

from tests import pop3_spec_fakes as F


class _DeleCase(F.WorldCase):
    def setUp(self):
        super().setUp()
        self.bids = self.mails(3)

    def flag(self, bid):
        return F.pn_row(self.w.db, bid)['flag']

    def new(self, bid):
        return F.pn_row(self.w.db, bid)['new']


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class ReadMarkTest(_DeleCase):
    def test_top_does_not_mark_read(self):
        """ item 9, 3.4: TOP does not mark read """
        h = self.login()
        F.multi(h, 'TOP 1 5')
        self.assertEqual(self.new(self.bids[0]), 1)

    def test_retr_marks_read_at_once(self):
        """ item 9, 3.4: RETR marks the mail read in the BBS (new=0) at once, before QUIT """
        h = self.login()
        F.retr(h, 2)
        self.assertEqual(self.new(self.bids[1]), 0)
        self.assertEqual(self.new(self.bids[0]), 1)
        self.assertEqual(self.flag(self.bids[1]), 'IN')

    def test_rset_keeps_read_marks_removes_delete_marks(self):
        """ item 9, 3.4: RSET removes the delete marks, the read marks of RETR stay """
        h = self.login()
        F.retr(h, 1)
        h.cmd('DELE 1')
        h.cmd('DELE 2')
        self.assertTrue(h.cmd('RSET')[0].startswith(b'+OK'))
        self.assertEqual(h.cmd('STAT')[0].split()[1], b'3')
        reply = h.cmd('QUIT')
        self.assertEqual(reply[0].split()[:2], [b'+OK', b'0'])
        self.assertEqual([self.flag(b) for b in self.bids], ['IN', 'IN', 'IN'])
        self.assertEqual(self.new(self.bids[0]), 0)


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class TrashTest(_DeleCase):
    def test_dele_quit_moves_to_trash(self):
        """ item 10, 3.5: DELE + QUIT -> bbs_trash_apply(..., via='POP3'): flag DL, row stays, read, log entry """
        h = self.login()
        h.cmd('DELE 1')
        h.cmd('DELE 3')
        self.assertEqual(self.flag(self.bids[0]), 'IN')            # only marked until QUIT
        reply = h.cmd('QUIT')
        self.assertTrue(reply[0].startswith(b'+OK 2 deleted'), reply)
        self.assertEqual([self.flag(b) for b in self.bids], ['DL', 'IN', 'DL'])
        self.assertEqual(self.new(self.bids[0]), 0)
        self.assertEqual(self.new(self.bids[2]), 0)
        log = [e for e in F.trash_log(self.w.db) if e['action'] == 'trash']
        self.assertEqual(sorted(e['bid'] for e in log), sorted([self.bids[0], self.bids[2]]))
        for e in log:
            self.assertEqual(e['via'], 'POP3')
            self.assertEqual(e['by_call'], F.USER)
            self.assertEqual(e['reason'], 'IN')                     # the flag before

    def test_untrash_restores(self):
        """ item 10, 3.5: the sysop restores with untrash (flag before comes back) """
        h = self.login()
        h.cmd('DELE 2')
        h.cmd('QUIT')
        changed = self.w.db.bbs_trash_apply([self.bids[1]], 'untrash', by_call=F.OWN_CALL, via='GUI')
        self.assertEqual(changed, [self.bids[1]])
        self.assertEqual(self.flag(self.bids[1]), 'IN')
        h2 = self.login()
        self.assertEqual(h2.cmd('STAT')[0].split()[1], b'3')

    def test_hold_via_has_pop3(self):
        """ 3.5: new HOLD_VIA value 'POP3' in sql_db/db_bbs_hold.py """
        from sql_db import db_bbs_hold
        self.assertIn('POP3', db_bbs_hold.HOLD_VIA)

    def test_trashed_not_in_next_snapshot(self):
        """ 3.3 / 3.5: a trashed mail (DL) is not in the next maildrop """
        h = self.login()
        h.cmd('DELE 1')
        h.cmd('QUIT')
        h2 = self.login()
        _first, body = F.multi(h2, 'UIDL')
        self.assertEqual([line.split()[1].decode() for line in body], self.bids[1:])

    def test_no_dele_without_quit_lost(self):
        """ item 10 Gegenprobe, 3.5: connection lost without QUIT -> NO DELE takes effect; RETR read marks stay """
        h = self.login()
        F.retr(h, 1)
        h.cmd('DELE 1')
        h.lost()
        self.assertEqual(self.flag(self.bids[0]), 'IN')
        self.assertEqual(self.new(self.bids[0]), 0)
        self.assertEqual([e for e in F.trash_log(self.w.db) if e['action'] == 'trash'], [])

    def test_no_dele_after_timeout(self):
        """ item 10 Gegenprobe, 5: idle timeout TRANSACTION -> close without UPDATE """
        h = self.login()
        h.cmd('DELE 1')
        h.tick(self.w.cfg['idle_trans'] + 5)
        self.assertTrue(h.closed)
        self.assertEqual(self.flag(self.bids[0]), 'IN')

    def test_no_dele_in_other_session_state(self):
        """ item 10 Gegenprobe: a DELE of another session never spills over (marks are per session) """
        h = self.login()
        h.cmd('DELE 1')
        h.lost()
        h2 = self.login()
        self.assertEqual(h2.cmd('QUIT')[0].split()[:2], [b'+OK', b'0'])
        self.assertEqual(self.flag(self.bids[0]), 'IN')

    def test_never_hard_delete(self):
        """ 3.5: nothing is ever deleted hard - every row is still there """
        h = self.login()
        for n in (1, 2, 3):
            h.cmd(f'DELE {n}')
        h.cmd('QUIT')
        for bid in self.bids:
            self.assertTrue(F.pn_row(self.w.db, bid), bid)

    def test_dele_audit(self):
        """ item 31, 6.8: audit 'dele' with count, call = the user; no BID, no subject """
        h = self.login()
        h.cmd('DELE 1')
        h.cmd('DELE 2')
        h.cmd('QUIT')
        audits = [a for a in self.w.sec.audits if a['action'] == 'dele']
        self.assertEqual(len(audits), 1)
        self.assertEqual(audits[0]['service'], 'pop3')
        self.assertEqual(audits[0]['call'], F.USER)
        self.assertEqual(audits[0]['count'], 2)
        flat = repr(self.w.sec.audits)
        for bid in self.bids:
            self.assertNotIn(bid, flat)
        self.assertNotIn('Test', flat)

    def test_quit_db_failure_changes_nothing(self):
        """ 3.5: DB fails at QUIT -> '-ERR [SYS/TEMP] not all mails could be removed', nothing changed """
        h = self.login()
        h.cmd('DELE 1')
        h.cmd('DELE 2')
        self.w.db.fail_methods = {'bbs_trash_apply'}
        with F.LogCapture():
            reply = h.cmd('QUIT')
        self.assertEqual(reply, [F.QUIT_DB_FAIL])
        self.w.db.fail_methods = set()
        self.assertEqual([self.flag(b) for b in self.bids], ['IN', 'IN', 'IN'])


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class ReadModeTest(_DeleCase):
    def setUp(self):
        super().setUp()
        self.w.cfg['dele_mode'] = 'read'

    def test_read_mode(self):
        """ item 11, 3.5: dele_mode 'read': mail stays in the BOX list (not DL), read, not in the next snapshot """
        h = self.login()
        h.cmd('DELE 1')
        h.cmd('QUIT')
        self.assertEqual(self.flag(self.bids[0]), 'IN')
        self.assertEqual(self.new(self.bids[0]), 0)
        box = [row[-1] for row in self.w.db.bbs_get_pn_msg_Tab_by_call(F.USER)]
        self.assertIn(self.bids[0], box)
        h2 = self.login()
        _first, body = F.multi(h2, 'UIDL')
        self.assertEqual([line.split()[1].decode() for line in body], self.bids[1:])

    def test_read_mode_never_deletes(self):
        """ 3.5: never a mode that deletes; no trash entry in 'read' """
        h = self.login()
        for n in (1, 2, 3):
            h.cmd(f'DELE {n}')
        h.cmd('QUIT')
        self.assertEqual([e for e in F.trash_log(self.w.db) if e['action'] == 'trash'], [])
        for bid in self.bids:
            self.assertTrue(F.pn_row(self.w.db, bid))


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class ChangedMeanwhileTest(_DeleCase):
    def test_trashed_by_box_during_session(self):
        """ item 15, 3.6: mail trashed by the BOX meanwhile: RETR -ERR, DELE of it at QUIT skipped silently """
        h = self.login()
        self.assertEqual(self.w.db.bbs_trash_apply([self.bids[0]], 'trash', by_call=F.USER, via='BOX'),
                         [self.bids[0]])
        self.assertEqual(h.cmd('RETR 1'), [F.NO_LONGER])
        h.cmd('DELE 1')
        h.cmd('DELE 2')
        reply = h.cmd('QUIT')
        self.assertTrue(reply[0].startswith(b'+OK'), reply)
        self.assertEqual(self.flag(self.bids[1]), 'DL')
        pop3 = [e for e in F.trash_log(self.w.db) if e['via'] == 'POP3']
        self.assertEqual([e['bid'] for e in pop3], [self.bids[1]])


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class RevocationTest(_DeleCase):
    def _revoked(self, what):
        h = self.login()
        h.cmd('DELE 1')
        F.revoke(self.w, F.USER, what)
        reply = h.cmd('STAT')
        if not h.closed:
            reply += h.tick(0.1)
        self.assertIn(F.REVOKED, reply + F.split_lines(bytes(h.raw)))
        self.assertTrue(h.closed)
        self.assertEqual(self.flag(self.bids[0]), 'IN')          # no UPDATE
        return h

    def test_access_off_ends_session(self):
        """ item 42, 6.16: mail_access off -> running session ends with '-ERR [AUTH] access revoked', no UPDATE """
        self._revoked('mail_access')

    def test_password_change_ends_session(self):
        """ item 42, 6.16: mail_pw changed -> the same """
        self._revoked('mail_pw_change')

    def test_password_removed_ends_session(self):
        """ 6.16: mail_pw removed -> the same """
        self._revoked('mail_pw_clear')

    def test_other_call_keeps_running(self):
        """ 6.16: only the sessions of that call """
        self.mails(1, to_call=F.USER2, start=7000)
        other = self.login(call=F.USER2, password=F.USER2_PW)
        self._revoked('mail_access')
        self.assertFalse(other.closed)
        self.assertTrue(other.cmd('STAT')[0].startswith(b'+OK'))


if __name__ == '__main__':
    unittest.main()
