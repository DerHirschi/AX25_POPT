""" A forward partner that drops the link in the middle of a session (finding DEV-TestBBS 22.12.: an
    OpenBCM writes an answer longer than its kernel AX.25 paclen in one piece, gets EMSGSIZE and ends the
    session). PoPT must notice the end, lose no mail and try again later:
    - mail we offered or sent but the partner never acked stays in the forward queue (not acked);
    - mail the partner was sending is not stored half; its BID is released for the next run;
    - the partner counts an error and gets the forward timeout, so the next run comes later.
    The link end reaches the session as end_conn() (ax25Connection._bbsFwd_disc). Invented calls only. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from test_bbs_fwd_w0rli_flow import Box, FlowEnv, SID_BCM, take

PROMPT = f'{SID_BCM}\rMD7BOX>\r'.encode()
BID = '81_MD1BBS'


def _box():
    return Box('MD7BOX', mails=[('P', 'MD3A', 'MD7BOX', 'MD4ABC', BID)])


class TestPartnerDrops(FlowEnv):

    def _drop(self, box, fwd, conn):
        """ the partner's DISC: the link ends the session; nothing more can be sent on it """
        conn.send_data = lambda data: None
        fwd.end_conn()
        self.assertTrue(fwd.is_closed())
        box.bbs.end_fwd_conn.assert_called_once_with(fwd)
        box.bbs.set_bbs_timeout.assert_called_once_with('MD7BOX')
        self.assertEqual(box.errors(), 1, 'counts as an error: the next run comes after the timeout')
        self.assertNotIn(BID, box.acks, 'never acked: the mail stays in the forward queue')
        self.assertIn(BID, box.next_q)

    def test_before_the_sid(self):
        box = _box()
        fwd, conn = self.master(box)
        self._drop(box, fwd, conn)

    def test_while_waiting_for_fs(self):
        box = _box()
        fwd, conn = self.master(box)
        self.feed(fwd, PROMPT)
        self.assertIn(BID.encode(), take(conn))
        self._drop(box, fwd, conn)

    def test_after_our_mail_partner_dies_on_its_long_answer(self):
        """ the BCM case: it took our mail, its own proposal block (> paclen) fails, the link ends """
        box = _box()
        fwd, conn = self.master(box)
        self.feed(fwd, PROMPT)
        take(conn)
        self.feed(fwd, b'FS +\r')
        self.assertIn(f'Test {BID}'.encode(), take(conn))
        self._drop(box, fwd, conn)
        released = box.bbs.get_db.return_value.bbs_outMsg_release_wait_by_list
        self.assertTrue(released.called, 'mails reserved for this session are released')

    def test_while_receiving_a_mail(self):
        box = Box('MD7BOX')                 # nothing of ours to offer
        fwd, conn = self.master(box)
        self.feed(fwd, PROMPT)
        take(conn)
        self.feed(fwd, b'FB P MD4ABC MD1BBS MD3A 99_MD7BOX 50\rF>\r')
        self.assertIn(b'FS +', take(conn))
        self.feed(fwd, b'Half a mail\rfirst line of the text\r')     # the rest never comes
        self.assertIn('99_MD7BOX', fwd.get_fwd_header(), 'bbs_main releases this BID in end_fwd_conn')
        conn.send_data = lambda data: None
        fwd.end_conn()
        self.assertTrue(fwd.is_closed())
        self.assertEqual(box.stored, [], 'no half mail stored')
        box.bbs.end_fwd_conn.assert_called_once_with(fwd)
        box.bbs.set_bbs_timeout.assert_called_once_with('MD7BOX')
        self.assertEqual(box.errors(), 1)

    def test_send_on_the_dead_link_fails(self):
        """ the abort line cannot go out any more: the session must still end and release its mail """
        box = _box()
        fwd, conn = self.master(box)
        self.feed(fwd, PROMPT)
        take(conn)
        self.feed(fwd, b'FS +\r')

        def dead(data):
            raise OSError('link gone')
        conn.send_data = dead
        with self.assertLogs('BBS', level='WARNING'):
            fwd.end_conn()
        self.assertTrue(fwd.is_closed())
        box.bbs.end_fwd_conn.assert_called_once_with(fwd)
        self.assertEqual(conn.disco, [True])
        self.assertNotIn(BID, box.acks)

    def test_drop_reported_twice_ends_once(self):
        box = _box()
        fwd, conn = self.master(box)
        self.feed(fwd, PROMPT)
        conn.send_data = lambda data: None
        fwd.end_conn()
        fwd.end_conn()
        fwd.connection_cron()
        self.assertEqual(box.errors(), 1)
        box.bbs.end_fwd_conn.assert_called_once_with(fwd)


if __name__ == '__main__':
    unittest.main()
