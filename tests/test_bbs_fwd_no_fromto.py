"""
KOORDINATION>BBS-106 (live 24.12.): bulletins without From:/To: lines in the text were stored with an empty @BBS
('WP@', 'Z@'), counted as local and never forwarded. The @BBS of the FB/FA proposal was taken only when it had a
dot, distribution areas (EU, WW, DEU) have none. Now the proposal decides, the text only extends it.

Also: after our FF the partner has the turn (bbs_forward.md 2.4: proposals or FQ). A partner silent there held the
port until the dead-connection timeout; now FQ after FQ_WAIT_S in the clear case only (KOORDINATION>BBS-110).

Replay of the live proposals (anonymised, invented calls MD<n>xxx): 'FB B MD4BBB EU WP <bid> 245' and
'FB B MD4BBB WW Z <bid> ...' from partner MD3AAA, mail text with R: lines only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from unittest import mock

from bbs.bbs_fnc import encode_fa_header, parse_forward_header
from bbs.bbs_fwd_connection import BBSConnection, parse_rx_mail, proposal_bbs
from test_bbs_fwd_w0rli_flow import Box, FlowEnv, link, take

CR = b'\r'
R_LINE = b'R:261224/0412z @:MD3AAA.#TST.DEU.EU [Test] $:4711_MD3AAA'
WP_BODY = b'On 261224 MD5ABC/U @ MD3AAA.#TST.DEU.EU zip ? Testname\r'
SID_FBB_B = b'[FBB-7.0.10-ABFHMRX$]\r'


def prop(line: str) -> dict:
    hdr = parse_forward_header(line)
    hdr.update(hold=False)
    return hdr


def parse(prop_line: str, text: bytes, bin_mode=False):
    hdr = prop(prop_line)
    hdr['bin_mode'] = bin_mode
    if bin_mode:
        hdr['subject'] = b'WP Update'       # from the LZHUF header, as _get_msg sets it
    headers = {hdr['bid_mid']: hdr}
    parse_rx_mail(headers, text, 'T ')
    return headers[hdr['bid_mid']]


class TestProposalBbs(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_rules(self):
        self.assertEqual('EU', proposal_bbs('', 'EU'))
        self.assertEqual('EU', proposal_bbs('', 'eu'))
        self.assertEqual('WW', proposal_bbs('ww', 'WW'))
        self.assertEqual('EU.WW', proposal_bbs('EU.WW', 'EU'))                    # extends the proposal
        self.assertEqual('MD7BOX.#DD.SAX.DEU.EU', proposal_bbs('MD7BOX.#DD.SAX.DEU.EU', 'MD7BOX'))
        self.assertEqual('DEU', proposal_bbs('WW', 'DEU'))                       # contradiction: proposal
        self.assertEqual('EUROPA', proposal_bbs('EUROPA', ''))                  # no proposal value: text
        self.assertEqual('', proposal_bbs('', ''))

    def test_contradiction_logged(self):
        with mock.patch('bbs.bbs_fwd_connection.BBS_LOG') as log:
            logging.disable(logging.NOTSET)
            proposal_bbs('WW', 'DEU', 'T ')
        self.assertIn('using the proposal', log.info.call_args[0][0])      # K2 (KOORDINATION>BBS-284): INFO
        log.warning.assert_not_called()


class TestParseWithoutFromTo(unittest.TestCase):
    """ live finding: the stored @BBS was empty """

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_wp_update_without_head_lines(self):
        m = parse('FB B MD4BBB EU WP 4711_MD3AAA 245', CR.join([b'WP Update', R_LINE, b'', WP_BODY]))
        self.assertEqual(('MD4BBB', 'WP', 'EU'), (m['sender'], m['receiver'], m['recipient_bbs']))
        self.assertEqual('MD3AAA.#TST.DEU.EU', m['sender_bbs'])                 # from the R: line

    def test_ww_bulletin(self):
        m = parse('FB B MD4BBB WW Z 4712_MD3AAA 120', CR.join([b'Info', R_LINE, b'', b'Text', b'']))
        self.assertEqual(('Z', 'WW'), (m['receiver'], m['recipient_bbs']))

    def test_no_r_line_sender_bbs_from_bid(self):
        m = parse('FB B MD4BBB EU WP 4713_MD3AAA 30', CR.join([b'WP Update', b'', WP_BODY]))
        self.assertEqual('EU', m['recipient_bbs'])
        self.assertEqual('MD3AAA', m['sender_bbs'])

    def test_to_line_without_at(self):
        m = parse('FB B MD4BBB EU WP 4714_MD3AAA 245',
                  CR.join([b'WP Update', R_LINE, b'From: MD4BBB', b'To  : WP', b'', WP_BODY]))
        self.assertEqual(('WP', 'EU'), (m['receiver'], m['recipient_bbs']))

    def test_to_line_contradicts_proposal(self):
        m = parse('FB B MD4BBB DEU TEST 4715_MD3AAA 245',
                  CR.join([b'Titel', R_LINE, b'From: MD4BBB@MD3AAA.#TST.DEU.EU', b'To  : TEST@WW', b'', b'x']))
        self.assertEqual('DEU', m['recipient_bbs'])

    def test_to_line_extends_proposal_kept(self):
        m = parse('FB B MD4BBB EU TEST 4716_MD3AAA 245',
                  CR.join([b'Titel', R_LINE, b'From: MD4BBB@MD3AAA.#TST.DEU.EU', b'To  : TEST@EU.WW', b'', b'x']))
        self.assertEqual('EU.WW', m['recipient_bbs'])

    def test_private_mail_full_h_address_kept(self):
        m = parse('FB P MD4BBB MD7BOX MD5ABC 4717_MD3AAA 245',
                  CR.join([b'Titel', R_LINE, b'From: MD4BBB@MD3AAA.#TST.DEU.EU',
                           b'To  : MD5ABC@MD7BOX.#DD.SAX.DEU.EU', b'', b'x']))
        self.assertEqual('MD7BOX.#DD.SAX.DEU.EU', m['recipient_bbs'])

    def test_binary_mail_without_head_lines(self):
        m = parse('FA B MD4BBB EU WP 4718_MD3AAA 245', CR.join([R_LINE, b'', WP_BODY]), bin_mode=True)
        self.assertEqual(('WP', 'EU'), (m['receiver'], m['recipient_bbs']))


def proposals(*lines):
    return b''.join(line + b'\r' for line in lines) + b'F>\r'


class SessionBase(FlowEnv):
    def setUp(self):
        super().setUp()
        p = mock.patch('bbs.bbs_fwd_connection.BBS_LOG')
        p.start()
        self.addCleanup(p.stop)

    def called(self, box):
        conn = link(box.partner)
        fwd = BBSConnection(box.bbs, conn, tx=False)
        conn.bbs_connection = fwd
        return fwd, conn


class TestSessionReplay(SessionBase):
    """ PoPT is called by MD3AAA, gets the two live bulletins in one block """

    def _box(self, bin_mode):
        box = Box('MD3AAA', fwd_cfg={'bin_mode': bin_mode})
        box.bbs.get_pms_cfg.return_value = {'bin_mode': bin_mode}
        return box

    def test_binary_block_stored_with_proposal_bbs(self):
        box = self._box(True)
        fwd, conn = self.called(box)
        self.feed(fwd, SID_FBB_B)
        self.assertTrue(fwd._is_bin_mode)
        take(conn)
        self.feed(fwd, proposals(b'FA B MD4BBB EU WP 4711_MD3AAA 245', b'FA B MD4BBB WW Z 4712_MD3AAA 120'))
        self.assertEqual(b'FS ++\r', take(conn))
        wp = encode_fa_header(CR.join([R_LINE, b'', WP_BODY]), 'WP Update')
        z = encode_fa_header(CR.join([R_LINE.replace(b'4711', b'4712'), b'', b'Text', b'']), 'Info')
        self.feed(fwd, bytes(wp) + bytes(z))
        stored = {m['bid']: m for m in box.stored}
        self.assertEqual(['4711_MD3AAA', '4712_MD3AAA'], sorted(stored))
        self.assertEqual(('WP', 'EU'), (stored['4711_MD3AAA']['receiver'], stored['4711_MD3AAA']['recipient_bbs']))
        self.assertEqual(('Z', 'WW'), (stored['4712_MD3AAA']['receiver'], stored['4712_MD3AAA']['recipient_bbs']))
        self.assertTrue(all(m['recipient_bbs'] for m in box.stored))
        self.assertEqual(b'FF\r', take(conn))                                   # nothing to send back

    def test_text_mail_stored_with_proposal_bbs(self):
        box = self._box(False)
        fwd, conn = self.called(box)
        self.feed(fwd, SID_FBB_B)
        take(conn)
        self.feed(fwd, proposals(b'FB B MD4BBB EU WP 4711_MD3AAA 245'))
        self.assertEqual(b'FS +\r', take(conn))
        self.feed(fwd, CR.join([b'WP Update', R_LINE, b'', WP_BODY]) + b'\x1a\r')
        self.assertEqual([('WP', 'EU')], [(m['receiver'], m['recipient_bbs']) for m in box.stored])


class TestFqWait(SessionBase):
    """ state 11: our FF went out. User rule (KOORDINATION>BBS-110, 24.12.): the 60 s count only in the clear case,
        FF sent, TX buffer empty, all acknowledged, nothing from the partner since; any frame (also RR/poll) after
        that ends the short wait, the long timeout applies. Then FQ, disconnect, no error count. """

    def _after_ff(self):
        box = Box('MD3AAA')
        conn = link(box.partner)
        conn.get_tx_buff_len, conn.get_unACK_buff_len, conn.rx_frame_count = 0, 0, 0
        fwd = BBSConnection(box.bbs, conn, tx=False)
        conn.bbs_connection = fwd
        self.feed(fwd, SID_FBB_B)
        take(conn)
        self.feed(fwd, proposals(b'FB B MD4BBB EU WP 4711_MD3AAA 245'))
        take(conn)
        self.feed(fwd, CR.join([b'WP Update', R_LINE, b'', WP_BODY]) + b'\x1a\r')
        self.assertEqual(b'FF\r', take(conn))
        self.assertEqual(11, fwd._state)
        fwd._fq_wait_from = None                    # the rounds above ran on the real clock
        return box, fwd, conn

    def _at(self, fwd, now, t, data=b''):
        now.return_value = 1000.0 + t
        self.feed(fwd, data)

    def assert_fq_no_error(self, box, fwd, conn):
        self.assertTrue(fwd.is_closed())
        self.assertEqual(b'FQ\r', take(conn))
        self.assertEqual([True], conn.disco)
        self.assertEqual(0, box.errors())

    def test_clear_case_fq_after_wait(self):
        box, fwd, conn = self._after_ff()
        with mock.patch('bbs.bbs_fwd_connection.time.monotonic') as now:
            self._at(fwd, now, 0)
            self._at(fwd, now, BBSConnection.FQ_WAIT_S - 1)
            self.assertFalse(fwd.is_closed())
            self.assertEqual(b'', take(conn))
            self._at(fwd, now, BBSConnection.FQ_WAIT_S + 1)
        self.assert_fq_no_error(box, fwd, conn)

    def test_open_frames_no_count(self):
        """ FF handed over, but I frames not yet acknowledged (L2 unACK, L4 circuit) """
        for attr, value in (('get_unACK_buff_len', 2), ('l4_unacked', 1)):
            with self.subTest(attr=attr):
                box, fwd, conn = self._after_ff()
                setattr(conn, attr, value)
                with mock.patch('bbs.bbs_fwd_connection.time.monotonic') as now:
                    self._at(fwd, now, 0)
                    self._at(fwd, now, 10 * BBSConnection.FQ_WAIT_S)
                    self.assertFalse(fwd.is_closed())
                    setattr(conn, attr, 0)                                      # the ack comes: count starts
                    self._at(fwd, now, 10 * BBSConnection.FQ_WAIT_S + 1)
                    self._at(fwd, now, 11 * BBSConnection.FQ_WAIT_S)
                    self.assertFalse(fwd.is_closed())
                    self._at(fwd, now, 11 * BBSConnection.FQ_WAIT_S + 2)
                self.assert_fq_no_error(box, fwd, conn)

    def test_slow_link_ff_still_in_buffer(self):
        box, fwd, conn = self._after_ff()
        conn.get_tx_buff_len = 3
        with mock.patch('bbs.bbs_fwd_connection.time.monotonic') as now:
            for t in range(0, 20 * BBSConnection.FQ_WAIT_S, 30):
                self._at(fwd, now, t)
        self.assertFalse(fwd.is_closed())

    def test_rr_shortly_before_expiry_ends_short_wait(self):
        box, fwd, conn = self._after_ff()
        with mock.patch('bbs.bbs_fwd_connection.time.monotonic') as now:
            self._at(fwd, now, 0)
            conn.rx_frame_count += 1                                            # RR/poll of the partner
            self._at(fwd, now, BBSConnection.FQ_WAIT_S - 2)
            self._at(fwd, now, 10 * BBSConnection.FQ_WAIT_S)
            self.assertFalse(fwd.is_closed())
        # the long timeout still ends it, with FQ and without error count
        fwd._conn_to_timer -= 3600
        self.feed(fwd, b'')
        self.assert_fq_no_error(box, fwd, conn)

    def test_link_without_counters_no_short_wait(self):
        box, fwd, conn = self._after_ff()
        del conn.rx_frame_count
        with mock.patch('bbs.bbs_fwd_connection.time.monotonic') as now:
            self._at(fwd, now, 0)
            self._at(fwd, now, 10 * BBSConnection.FQ_WAIT_S)
        self.assertFalse(fwd.is_closed())

    def test_partner_proposals_after_ff_go_on(self):
        box, fwd, conn = self._after_ff()
        with mock.patch('bbs.bbs_fwd_connection.time.monotonic') as now:
            self._at(fwd, now, 0)
            self._at(fwd, now, BBSConnection.FQ_WAIT_S - 5, b'FB B MD4BBB WW Z 4712_MD3AAA 120\r')  # block not complete
            self._at(fwd, now, BBSConnection.FQ_WAIT_S + 5)
            self.assertFalse(fwd.is_closed())
            self._at(fwd, now, BBSConnection.FQ_WAIT_S + 6, b'F>\r')
        self.assertFalse(fwd.is_closed())
        self.assertEqual(b'FS +\r', take(conn))

    def test_new_ff_turn_counts_again(self):
        """ the abort holds for one turn only: after the partner's next block and our next FF it counts again """
        box, fwd, conn = self._after_ff()
        with mock.patch('bbs.bbs_fwd_connection.time.monotonic') as now:
            self._at(fwd, now, 0)
            conn.rx_frame_count += 1
            self._at(fwd, now, 5)
            self.assertTrue(fwd._fq_wait_off)
            self._at(fwd, now, 6, proposals(b'FB B MD4BBB WW Z 4712_MD3AAA 120'))
            self.assertEqual(b'FS +\r', take(conn))
            self._at(fwd, now, 7, CR.join([b'Info', R_LINE, b'', b'Text']) + b'\x1a\r')
            self.assertEqual(b'FF\r', take(conn))
            self.assertFalse(fwd._fq_wait_off)
            self._at(fwd, now, 8)
            self._at(fwd, now, 9 + BBSConnection.FQ_WAIT_S)
        self.assert_fq_no_error(box, fwd, conn)

    def test_partner_fq_ends_at_once(self):
        box, fwd, conn = self._after_ff()
        self.feed(fwd, b'FQ\r')
        self.assertTrue(fwd.is_closed())
        self.assertEqual(0, box.errors())


if __name__ == '__main__':
    unittest.main()
