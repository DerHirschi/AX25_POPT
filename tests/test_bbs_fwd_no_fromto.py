"""
KOORDINATION>BBS-106 (live 24.12.): bulletins without From:/To: lines in the text were stored with an empty @BBS
('WP@', 'Z@'), counted as local and never forwarded. The @BBS of the FB/FA proposal was taken only when it had a
dot, distribution areas (EU, WW, DEU) have none. Now the proposal decides, the text only extends it.

Also: after our FF the partner has the turn (bbs_forward.md 2.4: proposals or FQ). A partner silent there held the
port until the dead-connection timeout; now FQ after FQ_WAIT_S once our FF has left the link.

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
        self.assertIn('using the proposal', log.warning.call_args[0][0])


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
    """ state 11: our FF went out, the partner says nothing """

    def _after_ff(self):
        box = Box('MD3AAA')
        fwd, conn = self.called(box)
        self.feed(fwd, SID_FBB_B)
        take(conn)
        self.feed(fwd, proposals(b'FB B MD4BBB EU WP 4711_MD3AAA 245'))
        take(conn)
        self.feed(fwd, CR.join([b'WP Update', R_LINE, b'', WP_BODY]) + b'\x1a\r')
        self.assertEqual(b'FF\r', take(conn))
        self.assertEqual(11, fwd._state)
        fwd._fq_wait_from = None                    # the rounds above ran on the real clock
        return box, fwd, conn

    def test_silent_partner_gets_fq_after_wait(self):
        box, fwd, conn = self._after_ff()
        with mock.patch('bbs.bbs_fwd_connection.time.monotonic') as now:
            now.return_value = 1000.0
            self.feed(fwd, b'')
            now.return_value = 1000.0 + BBSConnection.FQ_WAIT_S - 1
            self.feed(fwd, b'')
            self.assertFalse(fwd.is_closed())
            self.assertEqual(b'', take(conn))
            now.return_value = 1000.0 + BBSConnection.FQ_WAIT_S + 1
            self.feed(fwd, b'')
        self.assertTrue(fwd.is_closed())
        self.assertEqual(b'FQ\r', take(conn))
        self.assertEqual([True], conn.disco)
        self.assertEqual(0, box.errors())

    def test_wait_counts_only_when_link_is_empty(self):
        box, fwd, conn = self._after_ff()
        pending = [300]
        fwd._link_tx_pending = lambda: pending[0]
        with mock.patch('bbs.bbs_fwd_connection.time.monotonic') as now:
            now.return_value = 1000.0
            self.feed(fwd, b'')
            now.return_value = 1000.0 + BBSConnection.FQ_WAIT_S + 5
            self.feed(fwd, b'')
            self.assertFalse(fwd.is_closed())                                   # FF still in the link
            pending[0] = 0
            self.feed(fwd, b'')
            self.assertFalse(fwd.is_closed())                                   # starts counting now
            now.return_value = 1000.0 + 2 * BBSConnection.FQ_WAIT_S + 10
            self.feed(fwd, b'')
        self.assertTrue(fwd.is_closed())

    def test_partner_proposals_after_ff_go_on(self):
        box, fwd, conn = self._after_ff()
        with mock.patch('bbs.bbs_fwd_connection.time.monotonic') as now:
            now.return_value = 1000.0
            self.feed(fwd, b'')
            now.return_value = 1000.0 + BBSConnection.FQ_WAIT_S - 5
            self.feed(fwd, b'FB B MD4BBB WW Z 4712_MD3AAA 120\r')           # block not complete yet
            now.return_value = 1000.0 + BBSConnection.FQ_WAIT_S + 5
            self.feed(fwd, b'')
            self.assertFalse(fwd.is_closed())
            self.feed(fwd, b'F>\r')
        self.assertFalse(fwd.is_closed())
        self.assertEqual(b'FS +\r', take(conn))

    def test_partner_fq_ends_at_once(self):
        box, fwd, conn = self._after_ff()
        self.feed(fwd, b'FQ\r')
        self.assertTrue(fwd.is_closed())
        self.assertEqual(0, box.errors())


if __name__ == '__main__':
    unittest.main()
