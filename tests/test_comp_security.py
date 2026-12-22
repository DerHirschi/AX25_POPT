""" COMP: Security review R42 (SECURITY>FILETRANSFER-11) and the _out rule (PLAN-PROTOKOLL>FILETRANSFER-7).
    B1: someone else's text with a padding of CRs must never switch; B2: control lines to send are bounded;
    B3: a flapping peer gives few notices; B7/N1: #HUF:ON# with RX on. Calls MD<n>xxx, invented. """
import unittest
from unittest import mock

from ax25.ax25_comp import comp_link, huff_comp
from ax25.ax25_comp.comp_link import CompLink, LineScanner, Out, FAMILY_SP, FAMILY_TOP, EDGE_MAX
from ax25.ax25_comp import conn_comp
from ax25.ax25_comp.conn_comp import ConnComp, peer_policy, PEER_ON, PEER_OFF, PEER_OFFER, PEER_PERSON

SID_SP = b'[PoPT-1.0-C$]'           # offers SP (flag C)

PACLENS = (64, 128, 236, 255, 256)
LINES = (b'//COMP 1', b'//COMP 0', b'#HUF:ON#', b'#HUF:OFF#', b'#HUF:1#')


def frames(stream: bytes, paclen: int):
    return [stream[i:i + paclen] for i in range(0, len(stream), paclen)]


class TestPaddedLine(unittest.TestCase):
    """ B1 (d): a bulletin with 300 x CR, the line, 300 x CR, read over a BBS without COMP, every frame offset """

    def test_scanner_never_takes_a_padded_line(self):
        for line in LINES:
            for paclen in PACLENS:
                for offset in range(paclen):
                    stream = b'x' * offset + b'\r' * 300 + line + b'\r' * 300
                    sc = LineScanner()
                    found = [x for f in frames(stream, paclen) for x in sc.feed(f)]
                    self.assertNotIn(line, found, (paclen, offset))   # the filler may be a line, it is no command

    def test_peer_text_never_switches_on(self):
        for family in (FAMILY_SP, FAMILY_TOP):
            line = b'//COMP 1' if family == FAMILY_SP else b'#HUF:ON#'
            for paclen in (64, 256):
                for offset in range(paclen):
                    comp = ConnComp(family_default=family)
                    stream = b'MD2BBS> ' + b'x' * offset + b'\r' * 300 + line + b'\r' * 300
                    for f in frames(stream, paclen):
                        self.assertEqual(comp.rx(f), f)
                    self.assertIsNone(comp.active(), (family, paclen, offset))
                    self.assertFalse(comp.tx_waiting(), (family, paclen, offset))

    def test_lines_of_a_real_peer_still_count(self):
        cases = ([b'//COMP 1\r'], [b'\r//COMP 0\r'], [b'\r#HUF:ON#\r'], [b'#HUF:1#\r'], [b'\r\n//COMP 1\r\n'],
                 [b'\r//CO', b'MP 1\r'], [b'\r' * EDGE_MAX + b'#HUF:OFF#\r\n'])
        for parts in cases:
            sc = LineScanner()
            found = [x for f in parts for x in sc.feed(f)]
            self.assertEqual(len(found), 1, parts)

    def test_edges_over_the_limit(self):
        for frame in (b'\r' * (EDGE_MAX + 1) + b'//COMP 1\r', b'//COMP 1' + b'\r' * (EDGE_MAX + 1),
                      b'\r//CO\r\r\r', b'x\r//COMP 1\r'):
            self.assertEqual(LineScanner().feed(frame), [], frame)
        sc = LineScanner()
        self.assertEqual(sc.feed(b'\r\r\r//CO') + sc.feed(b'MP 1\r'), [])     # the first frame starts the line late


class TestOffer(unittest.TestCase):
    """ B1 (b'), DEV-Koordination and Security (SECURITY>FILETRANSFER-12): the peer switches on only after an offer
        in its SID on this connection, or when the station is set to 'on'; 'off' always wins """

    @staticmethod
    def ent(value, typ=''):
        return type('Ent', (), {'comp_peer': value, 'TYP': typ})()

    def test_person_type(self):
        """ SECURITY>FILETRANSFER-13: only an explicit person type (SYSOP) switches without a SID offer """
        on = {'comp_allow_peer': True}
        self.assertEqual(peer_policy(on, self.ent('', 'SYSOP')), PEER_PERSON)
        for typ in ('', 'OTHER', 'BBS', 'SYS-BBS', 'NODE', 'DIGI', 'unknown'):
            self.assertEqual(peer_policy(on, self.ent('', typ)), PEER_OFFER, typ)
        self.assertEqual(peer_policy(on), PEER_OFFER)                       # not in the UserDB
        self.assertEqual(peer_policy({'comp_allow_peer': False}, self.ent('', 'SYSOP')), PEER_OFF)
        self.assertEqual(peer_policy(on, self.ent('off', 'SYSOP')), PEER_OFF)

    def test_person_switches_with_a_tight_line_only(self):
        comp = ConnComp(peer_allowed=lambda: PEER_PERSON)
        comp.rx(b'//COMP 1\r')
        self.assertTrue(comp.links[FAMILY_SP].tx)
        comp = ConnComp(peer_allowed=lambda: PEER_PERSON)
        for f in frames(b'\r' * 300 + b'//COMP 1' + b'\r' * 300, 128):     # (a) still holds
            comp.rx(f)
        self.assertIsNone(comp.active())

    def test_policy(self):
        self.assertEqual(peer_policy({'comp_allow_peer': True}), PEER_OFFER)
        self.assertEqual(peer_policy({'comp_allow_peer': False}), PEER_OFF)
        self.assertEqual(peer_policy({'comp_allow_peer': False}, self.ent('on')), PEER_ON)
        self.assertEqual(peer_policy({'comp_allow_peer': True}, self.ent('off')), PEER_OFF)
        self.assertEqual(peer_policy({'comp_allow_peer': True}, self.ent('')), PEER_OFFER)

    def bulletin(self, comp, family=FAMILY_SP, paclen=128):
        line = b'//COMP 1' if family == FAMILY_SP else b'#HUF:ON#'
        for f in frames(b'MD2BBS> ' + b'\r' * 300 + line + b'\r' * 300, paclen):
            comp.rx(f)
        comp.rx(line + b'\r')                                             # a BBS that sends line by line

    def test_line_of_its_own_without_offer_does_nothing(self):
        """ the bulletin case and a frame that is only the line (a BBS that sends line by line): no switch, no
            answer (condition 2: a BBS without COMP would get a binary line as a command) """
        notes = []
        for family in (FAMILY_SP, FAMILY_TOP):
            comp = ConnComp(peer_allowed=lambda: PEER_OFFER, notice=notes.append, family_default=family)
            self.bulletin(comp, family)
            self.assertIsNone(comp.active(), family)
            self.assertFalse(comp.tx_waiting(), family)
        self.assertTrue(any('not allowed' in n for n in notes))

    def test_with_offer_as_before(self):
        comp = ConnComp(peer_allowed=lambda: PEER_OFFER)
        comp.peer_offers(SID_SP)
        comp.rx(b'//COMP 1\r')
        self.assertTrue(comp.links[FAMILY_SP].tx and comp.links[FAMILY_SP].rx)

    def test_station_on_without_sid(self):
        comp = ConnComp(peer_allowed=lambda: PEER_ON)
        comp.rx(b'//COMP 1\r')
        self.assertTrue(comp.links[FAMILY_SP].tx)

    def test_station_off_with_sid(self):
        comp = ConnComp(peer_allowed=lambda: PEER_OFF)
        comp.peer_offers(SID_SP)
        comp.rx(b'//COMP 1\r')
        self.assertIsNone(comp.active())
        self.assertTrue(comp.tx_waiting())                                  # offered: the packed //COMP 0 goes

    def test_own_line_is_no_offer(self):
        comp = ConnComp(peer_allowed=lambda: PEER_OFFER)
        comp.rx(b'//COMP 0\r')                                             # a line of the peer: not an offer
        comp.rx(b'//COMP 1\r')
        self.assertIsNone(comp.active())

    def test_new_connection_has_no_offer(self):
        first = ConnComp(peer_allowed=lambda: PEER_OFFER)
        first.peer_offers(SID_SP)
        second = ConnComp(peer_allowed=lambda: PEER_OFFER)                 # one ConnComp per connection
        second.rx(b'//COMP 1\r')
        self.assertIsNone(second.active())


class TestSidLine(unittest.TestCase):
    """ PLAN-PROTOKOLL>FILETRANSFER-8: only the peer's first complete line, a SID on its own; 'C' with '$' only for a
        name of the SP family, 'H' only with the name TOP """

    def offered(self, *frames_in):
        comp = ConnComp(peer_allowed=lambda: PEER_OFFER)
        for f in frames_in:
            comp.rx(f)
        return comp

    def test_sp_sid_first_line_offers(self):
        for sid in (b'[LinKT-4.1-C]\r', b'\r[WinGT-3.0-C]\r', b'[SP-9.75-C$]\r', b'[PoPT-2.127-C$]\r'):
            comp = self.offered(sid, b'//COMP 1\r')
            self.assertTrue(comp.links[FAMILY_SP].tx, sid)

    def test_split_first_line(self):
        comp = self.offered(b'[LinKT-4', b'.1-C]\r', b'//COMP 1\r')
        self.assertTrue(comp.links[FAMILY_SP].tx)

    def test_sid_later_offers_nothing(self):
        for frames_in in ((b'Hallo, hier MD3ABC\r', b'[LinKT-4.1-C]\r', b'//COMP 1\r'),
                          (b'MD2BBS> Bulletin: [SP-9.75-C$] ist neu\r', b'//COMP 1\r'),
                          (b'x' * 100, b'[LinKT-4.1-C]\r', b'//COMP 1\r')):
            self.assertIsNone(self.offered(*frames_in).active(), frames_in)

    def test_box_sid_with_c_is_no_offer(self):
        comp = self.offered(b'[FooBox-1.0-ABC$]\r', b'//COMP 1\r')
        self.assertIsNone(comp.active())
        self.assertFalse(comp.tx_waiting())                                 # no offer: no packed answer either

    def test_top_needs_the_name_top(self):
        self.assertEqual(comp_link.sid_family(b'[TOP-1.70-H]'), FAMILY_TOP)
        self.assertEqual(comp_link.sid_family(b'[FBB-7.0-BFHM$]'), '')
        comp = self.offered(b'\r[TOP-1.70b-H]\r', b'\r#HUF:ON#\r')
        self.assertTrue(comp.links[FAMILY_TOP].tx)

    def test_we_called_and_sent_first(self):
        """ PLAN-PROTOKOLL>FILETRANSFER-8: when we called, only the greeting before our first text """
        for outgoing, expect in ((lambda: True, False), (lambda: False, True), (lambda: 1 / 0, False)):
            comp = ConnComp(peer_allowed=lambda: PEER_OFFER, outgoing=outgoing)
            comp.payload(256, lambda n: b'R 1234\r')
            comp.rx(b'[LinKT-4.1-C]\r')
            comp.rx(b'//COMP 1\r')
            self.assertEqual(comp.active() is not None, expect)
        comp = ConnComp(peer_allowed=lambda: PEER_OFFER, outgoing=lambda: True)
        comp.rx(b'[LinKT-4.1-C]\r')                                       # greeting before our text
        comp.payload(256, lambda n: b'R 1234\r')
        comp.rx(b'//COMP 1\r')
        self.assertIsNotNone(comp.active())

    def test_busy_first_reads_no_sid(self):
        comp = ConnComp(peer_allowed=lambda: PEER_OFFER, busy=lambda: True)
        comp.rx(b'[LinKT-4.1-C]\r')
        comp._busy = lambda: False
        comp.rx(b'//COMP 1\r')
        self.assertIsNone(comp.active())

    def test_popt_station_id(self):
        """ PLAN-PROTOKOLL>FILETRANSFER-10: '{PoPT...-ver-flags}' with C, names exact, flags the last field """
        yes = (b'{PoPT-2.127-4DC}', b'{PoPT-2.127-4DC?}', b'{PoPTNode-2.127-4C}', b'{PoPT-Conv-2.127-4C}',
               b' {PoPT-2.127-4C}\r')
        no = (b'{PoPT-2.127-4D}', b'{PoPT-2.127-4D?}', b'{WinSTOP-2.0-4C}', b'{TOP-1.70-4C}', b'{HSGT-1-4C}',
              b'{PoPTMCast-2.127-4C}', b'{popt-2.127-4C}', b'{PoPTX-2.127-4C}', b'{PoPT-4C}', b'{PoPT-C-2.127-4}',
              b'x{PoPT-2.127-4C}', b'{PoPT-2.127-4C} hallo')
        for sid in yes:
            self.assertEqual(comp_link.sid_family(sid), FAMILY_SP, sid)
        for sid in no:
            self.assertEqual(comp_link.sid_family(sid), '', sid)
        comp = ConnComp(peer_allowed=lambda: PEER_OFFER)
        comp.rx(b'{PoPTNode-2.127-4C}\r')
        comp.rx(b'//COMP 1\r')
        self.assertTrue(comp.links[FAMILY_SP].tx)

    def test_old_parser_reads_the_flags(self):
        """ a R41 PoPT (cliStationIdent, flags as a set) reads {PoPT-2.127-4DC?}: encoding 4, D, ? """
        from cli.cliStationIdent import get_station_id_obj
        sid = get_station_id_obj('{PoPT-2.127-4DC?}')
        self.assertFalse(sid.e)
        self.assertTrue(sid.didadit)
        self.assertFalse(sid.knows_me)
        self.assertIsNotNone(sid.txt_encoding)
        self.assertEqual(sid.txt_encoding, get_station_id_obj('{PoPT-2.127-4D?}').txt_encoding)

    def test_offers_comp(self):
        with mock.patch.object(conn_comp, '_ft_cfg', return_value={'comp_allow_peer': True}):
            self.assertTrue(conn_comp.offers_comp(None))
            self.assertTrue(conn_comp.offers_comp(TestOffer.ent('', 'BBS')))
            self.assertTrue(conn_comp.offers_comp(TestOffer.ent('on')))
            self.assertFalse(conn_comp.offers_comp(TestOffer.ent('off', 'SYSOP')))
        with mock.patch.object(conn_comp, '_ft_cfg', return_value={'comp_allow_peer': False}):
            self.assertFalse(conn_comp.offers_comp(None))
            self.assertTrue(conn_comp.offers_comp(TestOffer.ent('on')))
        with mock.patch.object(conn_comp, '_ft_cfg', side_effect=OSError('x')):
            self.assertFalse(conn_comp.offers_comp(None))                  # fail-closed

    def test_poptbox_is_no_offer(self):
        self.assertEqual(comp_link.sid_family(b'[PoPTBOX-2.127-FMHC$]'), '')
        self.assertEqual(comp_link.sid_family(b'[PoPT-1.0-C$]'), FAMILY_SP)

    def test_linkt_without_sid_window(self):
        """ PLAN-PROTOKOLL>FILETRANSFER-9: no answer, the peer's packed frames are shown unpacked for 300 s """
        now = [0.0]
        notes = []
        comp = ConnComp(peer_allowed=lambda: PEER_OFFER, notice=notes.append, clock=lambda: now[0])
        comp.rx(b'//COMP 1\r')
        texts = [b'Hallo MD2ABC\r', b'hier MD3ABC\r', b'73\r']
        for t in texts:
            self.assertEqual(comp.rx(huff_comp.sp_pack(t)), t)
        self.assertFalse(comp.tx_waiting())
        self.assertTrue(any('must switch COMP off itself' in n for n in notes), notes)
        now[0] = comp_link.DECLINE_WINDOW + 1
        packed = huff_comp.sp_pack(texts[0])
        self.assertEqual(comp.rx(packed), packed)

    def test_linkt_without_sid(self):
        """ Security condition 2 (over the Plan-Protokoll test): no offer, no answer; with UserDB 'on': on """
        comp = self.offered(b'//COMP 1\r')
        self.assertIsNone(comp.active())
        self.assertFalse(comp.tx_waiting())
        packed = huff_comp.sp_pack(b'Hallo MD2ABC\r')                    # the window stays (PLAN-PROTOKOLL-9)
        self.assertEqual(comp.rx(packed), b'Hallo MD2ABC\r')
        comp = ConnComp(peer_allowed=lambda: PEER_ON)
        comp.rx(b'//COMP 1\r')
        self.assertTrue(comp.links[FAMILY_SP].tx)


class TestHufOn(unittest.TestCase):
    def test_on_with_rx_alone_needs_allow_peer(self):
        """ B7: RX on alone (local F4): a packed #HUF:ON# of a peer that may not switch does nothing """
        link = CompLink(FAMILY_TOP, allow_peer=False)
        link.rx = True
        self.assertEqual(link.feed(b'\r#HUF:ON#\r'), [])
        self.assertFalse(link.tx)

    def test_on_while_on_is_not_answered(self):
        """ N1: TOP on, #HUF:ON# again: a plain #HUF:1# would be garbage to the peer """
        link = CompLink(FAMILY_TOP)
        link.tx = link.rx = True
        self.assertEqual(link.feed(b'\r#HUF:ON#\r'), [])
        self.assertTrue(link.tx and link.rx)


class TestOutQueue(unittest.TestCase):
    """ B2 / PLAN-PROTOKOLL>FILETRANSFER-7: the same line once, at most OUT_MAX """

    def test_declined_comp_1_once(self):
        comp = ConnComp(peer_allowed=lambda: PEER_OFF)
        comp.peer_offers(SID_SP)                                            # offered: a decline is answered
        for _ in range(50):
            comp.rx(b'//COMP 1\r')
        self.assertEqual(len(comp._out), 1)
        self.assertEqual(comp.out_dropped, 49)

    def test_repeated_huf_on_once(self):
        comp = ConnComp(family_default=FAMILY_TOP)
        for _ in range(50):
            comp.rx(b'\r#HUF:ON#\r')
        self.assertEqual(len(comp._out), 1)

    def test_cap_with_mixed_lines(self):
        comp = ConnComp()
        comp._queue(FAMILY_TOP, [Out(b'\r#HUF:%d#\r' % i, False) for i in range(12)])
        self.assertEqual(len(comp._out), conn_comp.OUT_MAX)
        self.assertEqual(comp._out[-1][1].text, b'\r#HUF:11#\r')            # the newest stay
        comp._queue(FAMILY_SP, [Out(b'//COMP 0\r', True)])
        self.assertEqual(len(comp._out), conn_comp.OUT_MAX)                   # no SP line to give way: dropped
        self.assertEqual(comp.out_dropped, 4 + 1)

    def test_clear_keeps_control_lines(self):
        comp = ConnComp(peer_allowed=lambda: PEER_OFF)
        comp.peer_offers(SID_SP)
        comp.rx(b'//COMP 1\r')
        comp.clear()
        self.assertTrue(comp.tx_waiting())


class TestFlapping(unittest.TestCase):
    def test_flapping_peer_gives_few_notices(self):
        """ B3: //COMP 1 and a packed //COMP 0 in turn, 1000 rounds in 10 s: before 2000 notices """
        now = [0.0]
        notes = []
        comp = ConnComp(notice=notes.append, clock=lambda: now[0])
        on, off = b'//COMP 1\r', huff_comp.sp_pack(b'//COMP 0\r')
        for _ in range(1000):
            comp.rx(on)
            comp.rx(off)
            now[0] += 0.01
        self.assertLessEqual(len(notes), 2 * (10 / conn_comp.NOTICE_GAP + 1) + 1, notes[:6])
        now[0] += conn_comp.NOTICE_GAP + 1
        comp.rx(on)
        comp.holding()
        self.assertEqual(notes[-1], 'COMP: on (SP)')
        self.assertTrue(any('switches within' in n for n in notes), notes[-4:])


if __name__ == '__main__':
    unittest.main()
