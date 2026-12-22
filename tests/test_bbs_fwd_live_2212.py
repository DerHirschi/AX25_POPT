"""
Replay of the live FBB forward sessions of 22.12. (DEV-Koordination, anonymised, only FBB keywords;
AGENTS/testdaten/fbb_fwd_live_anon_2212.json, not in the repo). Invented calls MD<n>xxx.

B1  PoPT is called, the partner has nothing (SID + FF), or sends FF after our mail: FQ first, then DISC.
    The trace showed DISC right after FF without an FQ frame (axip, PoPT 2.127.54 as the called side).
B2  The partner goes silent after the SID or after FS: the session ends by the timeout and no mail
    counts as sent (no S+): it goes out again next time.
B3  Compressed forward against a WinBox SID [WB-3.02-AB1D1FHMR$] in rounds with + = - and FF, ending
    with FQ (radio, four rounds in the trace; the old PoPT 2.127.11 still answered FF with FF).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from bbs.bbs_fwd_connection import BBSConnection
from test_bbs_fwd_w0rli_flow import Box, FlowEnv, link, take

SID_POPT_OLD = '[PoPT-2.127.13-BFMH$]'
WINBOX_GREETING = b'Willkommen F_r MD1DDD\r[WB-3.02-AB1D1FHMR$]\r>\r'


def mails(n, start=1):
    return [('B', 'ALL', 'MD1DDD', 'MD4ABC', f'{i}_MD1AAA') for i in range(start, start + n)]


def events_link(call):
    """ link() that also records the order of sent data and DISC """
    conn = link(call)
    conn.events = []
    conn.send_data = lambda data: (conn.sent.append(bytes(data)), conn.events.append(('tx', bytes(data))))
    conn.conn_disco = lambda: (conn.disco.append(True), conn.events.append(('disc', None)))
    return conn


class Base(FlowEnv):
    def setUp(self):
        super().setUp()
        p = mock.patch('bbs.bbs_fwd_connection.BBS_LOG')
        p.start()
        self.addCleanup(p.stop)

    def slave(self, box):
        conn = events_link(box.partner)
        fwd = BBSConnection(box.bbs, conn, tx=False)
        conn.bbs_connection = fwd
        return fwd, conn

    def master(self, box):
        conn = events_link(box.partner)
        fwd = BBSConnection(box.bbs, conn, tx=True)
        conn.bbs_connection = fwd
        return fwd, conn

    def assert_fq_then_disc(self, conn):
        self.assertEqual(conn.events[-2:], [('tx', b'FQ\r'), ('disc', None)])
        self.assertEqual(conn.disco, [True])


class TestB1CalledPartnerHasNothing(Base):

    def test_sid_and_ff_in_one_frame(self):
        box = Box('MD1BBB')
        fwd, conn = self.slave(box)
        self.feed(fwd, f'{SID_POPT_OLD}\rFF\r'.encode())
        self.assertEqual(take(conn), b'FQ\r')
        self.assertTrue(fwd.is_closed())
        self.assert_fq_then_disc(conn)
        self.assertEqual(box.errors(), 0)

    def test_sid_then_ff_in_two_frames(self):
        box = Box('MD1BBB')
        fwd, conn = self.slave(box)
        self.feed(fwd, f'{SID_POPT_OLD}\r'.encode())
        self.assertEqual(take(conn), b'')
        self.assertFalse(fwd.is_closed())
        self.feed(fwd, b'FF\r')
        self.assert_fq_then_disc(conn)

    def test_ff_after_our_mail(self):
        """ t~14956: we sent a mail, the partner answers FF: ack, FQ, DISC (no second FF, no wait) """
        box = Box('MD1BBB', mails=mails(1))
        fwd, conn = self.slave(box)
        self.feed(fwd, f'{SID_POPT_OLD}\rFF\r'.encode())
        out = take(conn)
        self.assertIn(b'1_MD1AAA', out)
        self.assertTrue(out.endswith(b'F>\r'))
        self.feed(fwd, b'FS +\r')
        self.assertIn(b'Test 1_MD1AAA', take(conn))
        self.feed(fwd, b'FF\r')
        self.assert_fq_then_disc(conn)
        self.assertEqual(box.acks, {'1_MD1AAA': 'S+'})
        self.assertEqual(box.errors(), 0)

    def test_repeated_ff_after_the_end(self):
        """ the partner sends its FF again (lossy axip link in the trace): nothing more from us """
        box = Box('MD1BBB')
        fwd, conn = self.slave(box)
        self.feed(fwd, f'{SID_POPT_OLD}\rFF\r'.encode())
        events = list(conn.events)
        for _ in range(3):
            self.feed(fwd, b'FF\r')
        self.assertEqual(conn.events, events)


class TestB1PassiveThroughTheBox(Base):
    """ The real way of the passive side (DEV-Koordination: MD1AAA is called, sends SID and prompt): the BOX CLI
        gets the partner's frame '[SID]\\rFF\\r' in one piece (the BOX does not split frames into lines, only
        the NODE does, PRIO 25) and starts the forward; init_fwd_conn hands the frame over as rx_buf_last_data.
        Nothing goes to the user BBS, and the session answers FQ before the DISC. """

    def test_sid_and_ff_from_the_box(self):
        from test_bbs_peer_by_sid import _box
        box = Box('MD1BBB')
        c, cli_sent = _box(call='MD1BBB', partner=True)
        c._s0()
        cli_sent.clear()
        link_conn = events_link('MD1BBB')
        frame = f'{SID_POPT_OLD}\rFF\r'.encode()
        sessions = []

        def fwd_start():
            fwd = BBSConnection(box.bbs, link_conn, tx=False)
            fwd.connection_rx(bytes(c._connection.rx_buf_last_data))       # as bbs_main.init_fwd_conn
            c._connection.bbs_connection = fwd
            link_conn.bbs_connection = fwd
            sessions.append(fwd)
            return True
        c._connection.bbsFwd_start.side_effect = fwd_start
        c._connection.rx_buf_last_data = bytearray(frame)
        c.cli_exec(frame)
        self.assertEqual(len(sessions), 1, 'one forward session')
        self.assertEqual(b''.join(cli_sent), b'', 'the BOX CLI answers nothing (no prompt, no error)')
        fwd = sessions[0]
        self.feed(fwd, b'')
        self.assert_fq_then_disc(link_conn)
        self.assertEqual(box.errors(), 0)


class TestB2SilentPartner(Base):

    def _time_out(self, fwd):
        with mock.patch('bbs.bbs_fwd_connection.time.time', return_value=fwd._conn_to_timer + 3600):
            fwd.connection_cron()
        self.assertTrue(fwd.is_closed())

    def test_called_silent_after_our_sid(self):
        box = Box('MD1BBB', mails=mails(2))
        fwd, conn = self.slave(box)
        self._time_out(fwd)
        self.assertEqual(box.acks, {})
        self.assertEqual(box.next_q, ['1_MD1AAA', '2_MD1AAA'])
        self.assertEqual(conn.disco, [True])

    def test_silent_after_proposals(self):
        box = Box('MD1BBB', mails=mails(2))
        fwd, conn = self.slave(box)
        self.feed(fwd, f'{SID_POPT_OLD}\rFF\r'.encode())
        take(conn)
        self._time_out(fwd)
        self.assertNotIn('S+', box.acks.values())
        self.assertEqual(box.next_q, ['1_MD1AAA', '2_MD1AAA'])

    def test_silent_after_our_mail(self):
        """ FS + and the mail went out, but no FF / proposals came back: not counted as sent """
        box = Box('MD1BBB', mails=mails(1))
        fwd, conn = self.slave(box)
        self.feed(fwd, f'{SID_POPT_OLD}\rFF\r'.encode())
        self.feed(fwd, b'FS +\r')
        self.assertIn(b'Test 1_MD1AAA', take(conn))
        self._time_out(fwd)
        self.assertNotIn('S+', box.acks.values())
        self.assertEqual(box.next_q, ['1_MD1AAA'])


class TestB3WinBoxRounds(Base):

    def test_rounds_with_ok_later_no_and_fq(self):
        box = Box('MD1DDD', fwd_cfg={'bin_mode': True}, mails=mails(13))
        box.bbs.get_pms_cfg.return_value = {'bin_mode': True}
        fwd, conn = self.master(box)
        self.feed(fwd, WINBOX_GREETING)
        self.assertTrue(fwd._is_bin_mode)
        self.assertFalse(fwd._is_b1_mode())                     # D1 of the WinBox is no B1
        out = take(conn)
        self.assertTrue(out.startswith(b'[PoPT') and b'-BFMH$]' in out)
        self.assertEqual(out.count(b'FB '), 5)
        # round 1: all five taken
        self.feed(fwd, b'FS +++++\r')
        self.assertEqual(take(conn).count(b'Test '), 5)
        # round 2: WinBox has nothing (FF), our next five: two later, three taken
        self.feed(fwd, b'FF\r')
        self.assertEqual(take(conn).count(b'FB '), 5)
        self.feed(fwd, b'FS ==+++\r')
        self.assertEqual(take(conn).count(b'Test '), 3)
        # round 3: the last three: taken, already there, taken
        self.feed(fwd, b'FF\r')
        self.assertEqual(take(conn).count(b'FB '), 3)
        self.feed(fwd, b'FS +-+\r')
        self.assertEqual(take(conn).count(b'Test '), 2)
        # round 4: FF from the WinBox, nothing left here: FQ and DISC (2.127.11 still sent FF)
        self.feed(fwd, b'FF\r')
        self.assert_fq_then_disc(conn)
        flags = list(box.acks.values())
        self.assertEqual((flags.count('S+'), flags.count('SW'), flags.count('S-')), (10, 2, 1))
        self.assertEqual(box.acks['6_MD1AAA'], 'SW')
        self.assertEqual(box.acks['12_MD1AAA'], 'S-')
        self.assertEqual(box.errors(), 0)
        released = box.bbs.get_db.return_value.bbs_outMsg_release_wait_by_list.call_args[0][0]
        self.assertEqual(len(released), 2)                      # the two '=' go out next time


if __name__ == '__main__':
    unittest.main()
