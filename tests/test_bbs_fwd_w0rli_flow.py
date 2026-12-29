"""W0RLI/MBL forward end to end (KOORDINATION>BBS-39) with the real BBSConnection.

PoPT <-> PoPT (both sides real), PoPT against an XRouter-like partner (SID without F) and an
OpenBCM-like one, both directions, several mails, NO/REJ/LATER, error lines, FBB unchanged.
Invented calls only: MD1BBS and MD7BOX are boxes, MD2XR a XRouter, users MD3../MD4...
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs.bbs_constant import CNTRL_Z
from bbs.bbs_fnc import generate_sid
from bbs.bbs_fwd_connection import BBSConnection
from bbs import bbs_fwd_reroute
from bbs import bbs_fwd_w0rli as w0rli

SID_XR = '[XR-505c-HM$]'
SID_BCM = '[OpenBCM-1.08-AB1D1FHMRW$]'


def mail_text(subject, bid, sender, home):
    return (subject.encode() + b'\r\n'
            + f'R:261220/2300z @:{home}.#TEST.DEU.EU #:000001 $:{bid}\r\n'.encode()
            + f'\r\nFrom: {sender}@{home}.#TEST.DEU.EU\r\nTo  : MD3USR@MD1BBS\r\n\r\nHello\r\n'.encode()
            + CNTRL_Z + b'\r')


class Box:
    """ BBS side of one station: FWD queue, acks, stored mails, known BIDs """

    def __init__(self, partner, fwd_cfg=None, mails=(), have=()):
        self.partner = partner
        self.cfg = dict({'dest_call': partner, 'port_id': 0}, **(fwd_cfg or {}))
        self.queue = {}
        for typ, to_call, to_bbs, from_call, bid in mails:
            self.queue[bid] = dict(typ=typ, to_call=to_call, to_bbs=to_bbs, to_bbs_call=to_bbs.split('.')[0],
                                   from_call=from_call, bid=bid, text_msg=mail_text(f'Test {bid}', bid, from_call,
                                                                                     'MD7BOX'))
        self.next_q = list(self.queue)
        self.acks = {}
        self.stored = []
        self.have = set(have)
        self.sysop = []
        bbs = mock.MagicMock()
        bbs.get_fwdCfg = lambda call: dict(self.cfg)
        bbs.get_pms_cfg.return_value = {'bin_mode': False}
        bbs.features_flag = ['F', 'M', 'H']
        bbs.get_userDB.return_value = mock.MagicMock()
        bbs.get_bbs_next_fwd_header_fm_next_q = self._next_hdr
        bbs.get_fwd_q_msg = lambda call, bid: {k: v for k, v in self.queue[bid].items() if k != 'text_msg'}
        bbs.bbs_get_msg2fwd_by_BID = lambda call, bid: self.queue.get(bid, {}).get('text_msg', b'')
        bbs.ack_next_fwd_q = self._ack
        bbs.check_reject_tab.return_value = ''
        bbs.is_bid_in_db = lambda bid: '-' if bid in self.have or bid in [m['bid'] for m in self.stored] else '+'
        bbs.insert_incoming_fwd_bid.return_value = True
        bbs.end_fwd_conn.return_value = True
        bbs.send_sysop_msg = lambda topic, msg: self.sysop.append(topic)
        # T3 (bbs_forward.md 3.8.1): the 'rejected' PN comes from fwd_refused - the real one, switch off here
        bbs._pms_cfg = {}
        bbs.fwd_refused = lambda bid, fwd_id, partner: bbs_fwd_reroute.refused(bbs, bid, fwd_id, partner)
        bbs.get_db.return_value.bbs_insert_msg_fm_fwd.side_effect = lambda m: self.stored.append(m) or True
        self.bbs = bbs

    def _next_hdr(self, call, bin_mode=False, conn=None):
        bids = self.next_q[:5]
        return b''.join(b'FB ' + f"{self.queue[b]['typ']} x y z {b} 10".encode() + b'\r' for b in bids), bids

    def _ack(self, fwd_id, flag):
        bid = fwd_id.rsplit('-', 1)[0]
        self.acks[bid] = flag
        if bid in self.next_q:
            self.next_q.remove(bid)

    def sid(self):
        return generate_sid(w0rli.sid_features(self.bbs.features_flag, {'bin_mode': False}, self.cfg))

    def errors(self):
        return self.bbs.set_error.call_count


def link(call):
    conn = SimpleNamespace(to_call_str=call, port_id=0, bbs_connection=None, cli=None, axip_add=('', 0),
                           via_calls=[], sent=[], disco=[])
    conn.send_data = lambda data: conn.sent.append(bytes(data))
    conn.conn_disco = lambda: conn.disco.append(True)
    return conn


def take(conn):
    out = b''.join(conn.sent)
    conn.sent.clear()
    return out


class FlowEnv(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch('bbs.bbs_fwd_connection.POPT_CFG.get_BBS_cfg', return_value={'enable_fwd': True}),):
            p.start()
            self.addCleanup(p.stop)
        logging.getLogger('PoPT').disabled = True
        self.addCleanup(setattr, logging.getLogger('PoPT'), 'disabled', False)

    def master(self, box):
        conn = link(box.partner)
        fwd = BBSConnection(box.bbs, conn, tx=True)
        conn.bbs_connection = fwd
        return fwd, conn

    @staticmethod
    def feed(fwd, data, rounds=4):
        if data:
            fwd.connection_rx(data)
        for _ in range(rounds):
            if fwd.is_closed():
                break
            fwd.connection_cron()


class TestPoptToPopt(FlowEnv):
    def test_both_directions_several_mails(self):
        # MD7BOX calls MD1BBS. MD7BOX is set to W0RLI (its SID has no F), MD1BBS is on AUTO.
        a = Box('MD1BBS', {'fwd_mode': 'W0RLI'},
                mails=[('P', 'MD3USR', 'MD1BBS.#TEST.DEU.EU', 'MD4ABC', '11_MD7BOX'),
                       ('B', 'WANT', 'WW', 'MD4ABC', '12_MD7BOX'),
                       ('P', 'MD3OLD', 'MD1BBS.#TEST.DEU.EU', 'MD4ABC', '13_MD7BOX')])
        b = Box('MD7BOX', mails=[('P', 'MD4ABC', 'MD7BOX.#TEST.DEU.EU', 'MD3USR', '21_MD1BBS')],
                have={'13_MD7BOX'})
        self.assertNotIn('F', a.sid())
        fa, ca = self.master(a)
        self.assertEqual(take(ca), b'', 'nothing before the partner SID')
        # MD1BBS greets (cliBOX._s0): SID + prompt
        self.feed(fa, f'{b.sid()}\rWelcome\rMD1BBS>\r'.encode())
        first = take(ca)
        self.assertEqual(first, a.sid().encode() + b'\r')
        cb = link('MD7BOX')
        fb = BBSConnection(b.bbs, cb, tx=False)
        cb.bbs_connection = fb
        data_a, data_b = first, b''
        for _ in range(60):
            self.feed(fb, data_a)
            data_b = take(cb)
            self.feed(fa, data_b)
            data_a = take(ca)
            if fb.is_closed():
                break
        # MD1BBS (slave) has nothing more after its reverse mail and disconnects; MD7BOX's link ends with it
        self.assertTrue(fb.is_closed() and cb.disco)
        self.assertEqual(fa._state, 33)
        self.assertEqual(a.acks, {'11_MD7BOX': 'S+', '12_MD7BOX': 'S+', '13_MD7BOX': 'S-'})
        self.assertEqual(b.acks, {'21_MD1BBS': 'S+'})
        self.assertEqual(sorted(m['bid'] for m in b.stored), ['11_MD7BOX', '12_MD7BOX'])
        self.assertEqual([m['bid'] for m in a.stored], ['21_MD1BBS'])
        self.assertEqual((a.errors(), b.errors()), (0, 0))
        self.assertEqual(fa._mode, 'W0RLI')
        self.assertEqual(fb._mode, 'W0RLI')


class TestAgainstXRouter(FlowEnv):
    """ PoPT calls a XRouter-like box (the user report): SID without F """

    def start(self, box):
        fa, ca = self.master(box)
        self.assertEqual(take(ca), b'')
        self.feed(fa, f'{SID_XR}\rWelcome to the MD2XR BBS\rMD2XR>\r'.encode())
        self.assertEqual(take(ca), box.sid().encode() + b'\r')     # our SID only after the prompt
        self.feed(fa, b'>\r')
        return fa, ca

    def test_send_two_mails_then_reverse(self):
        box = Box('MD2XR', mails=[('P', 'MD3USR', 'MD2XR.#XX.NDS.DEU.EU', 'MD4ABC', '31_MD1BBS'),
                                  ('B', 'ALL', 'WW', 'MD4ABC', '32_MD1BBS')])
        fa, ca = self.start(box)
        self.assertEqual(take(ca), b'SP MD3USR @ MD2XR.#XX.NDS.DEU.EU < MD4ABC $31_MD1BBS\r')
        self.feed(fa, b'OK\r')
        sent = take(ca)
        self.assertTrue(sent.startswith(b'Test 31_MD1BBS\r\n') and sent.endswith(CNTRL_Z + b'\r'), sent)
        self.assertEqual(box.acks, {}, 'acked only after the prompt')
        self.feed(fa, b'>\r')
        self.assertEqual(box.acks, {'31_MD1BBS': 'S+'})
        self.assertEqual(take(ca), b'SB ALL @ WW < MD4ABC $32_MD1BBS\r')
        self.feed(fa, b'NO\r>\r')
        self.assertEqual(box.acks['32_MD1BBS'], 'S-')
        self.assertEqual(take(ca), b'F>\r')                       # reverse offer
        self.feed(fa, b'*** done\r')
        self.assertTrue(fa.is_closed())
        self.assertEqual(box.errors(), 0)
        self.assertNotIn(b'FB', b''.join(ca.sent))

    def test_reverse_mail_from_xrouter(self):
        box = Box('MD2XR')
        fa, ca = self.start(box)
        self.assertEqual(take(ca), b'F>\r')
        self.feed(fa, b'SP MD3USR @ MD1BBS.#TEST.DEU.EU < MD4XYZ $XR0001AB\r')
        self.assertEqual(take(ca), b'OK\r')
        self.feed(fa, mail_text('Hi', 'XR0001AB', 'MD4XYZ', 'MD2XR'))
        self.assertEqual(take(ca), b'F>\r')
        self.assertEqual([m['bid'] for m in box.stored], ['XR0001AB'])
        # PRIO 58c: the stored mail's R: lines go to the network data, with the partner it came from
        args = box.bbs.note_rx_path.call_args
        self.assertEqual(box.bbs.note_rx_path.call_count, 1)
        self.assertTrue(args[0][0][0].startswith('R:261220/2300z @:MD2XR.'), args)
        self.assertEqual(args[0][1:], ('MD2XR', 'P'))
        self.feed(fa, b'SB ALL @ WW < MD4XYZ $XR0001AB\r')            # dupe
        self.assertEqual(take(ca), b'NO\rF>\r')
        self.feed(fa, b'>\r')                                       # nothing more: XRouter prompts
        self.assertTrue(fa.is_closed())
        self.assertEqual(box.errors(), 0)

    def test_rej_later_and_answer_without_space(self):
        box = Box('MD2XR', mails=[('P', 'MD3A', 'MD2XR', 'MD4ABC', '41_MD1BBS'),
                                  ('P', 'MD3B', 'MD2XR', 'MD4ABC', '42_MD1BBS'),
                                  ('P', 'MD3C', 'MD2XR', 'MD4ABC', '43_MD1BBS')])
        fa, ca = self.start(box)
        take(ca)
        self.feed(fa, b'REJ\r>\r')
        take(ca)
        self.feed(fa, b'LATER\r>\r')
        take(ca)
        self.feed(fa, b'O\r')
        self.feed(fa, b'>\r')
        self.assertEqual(box.acks, {'41_MD1BBS': 'R', '42_MD1BBS': 'SW', '43_MD1BBS': 'S+'})
        self.assertEqual(box.sysop, ['REJECTED MAIL'])
        self.assertIn('42_MD1BBS-MD2XR', fa._send_next_time)

    def test_error_line_ends_without_ack(self):
        box = Box('MD2XR', mails=[('P', 'MD3A', 'MD2XR', 'MD4ABC', '51_MD1BBS')])
        fa, ca = self.start(box)
        take(ca)
        self.feed(fa, b'OK\r')
        take(ca)
        self.feed(fa, b'*** Error in message\r')
        self.assertTrue(fa.is_closed())
        self.assertEqual(box.acks, {})                              # stays in the queue
        self.assertEqual(box.errors(), 1)
        self.assertNotIn(b'**\r', b''.join(ca.sent), 'no FBB abort line in W0RLI')

    def test_fbb_set_but_partner_without_f(self):
        box = Box('MD2XR', {'fwd_mode': 'FBB'}, mails=[('P', 'MD3A', 'MD2XR', 'MD4ABC', '61_MD1BBS')])
        fa, ca = self.master(box)
        self.feed(fa, f'{SID_XR}\rMD2XR>\r'.encode())
        self.assertTrue(fa.is_closed())
        self.assertNotIn(b'FB', b''.join(ca.sent))


class TestCalledByXRouter(FlowEnv):
    """ A XRouter-like box calls PoPT (PoPT is slave) """

    def test_receive_then_nothing_back(self):
        box = Box('MD2XR', have={'X2'})
        cb = link('MD2XR')
        fb = BBSConnection(box.bbs, cb, tx=False)
        self.feed(fb, f'{SID_XR}\r'.encode())
        self.assertEqual(take(cb), b'>\r')
        self.feed(fb, b'SB ALL @ WW < MD4XYZ $X1\r')
        self.assertEqual(take(cb), b'OK\r')
        self.feed(fb, mail_text('Bulletin', 'X1', 'MD4XYZ', 'MD2XR')[:20])
        self.assertEqual(take(cb), b'', 'mail not complete yet')
        self.feed(fb, mail_text('Bulletin', 'X1', 'MD4XYZ', 'MD2XR')[20:])
        self.assertEqual(take(cb), b'>\r')
        self.feed(fb, b'SB ALL @ WW < MD4XYZ $X2\r')
        self.assertEqual(take(cb), b'NO\r>\r')
        self.feed(fb, b'F>\r')
        self.assertTrue(fb.is_closed())                             # nothing for MD2XR: disconnect
        self.assertEqual([m['bid'] for m in box.stored], ['X1'])
        self.assertEqual(box.errors(), 0)

    def test_slave_sends_in_reverse(self):
        box = Box('MD2XR', mails=[('P', 'MD3USR', 'MD2XR.#XX.NDS.DEU.EU', 'MD4ABC', '71_MD1BBS')])
        cb = link('MD2XR')
        fb = BBSConnection(box.bbs, cb, tx=False)
        self.feed(fb, f'{SID_XR}\r'.encode())
        take(cb)
        self.feed(fb, b'F>\r')
        self.assertEqual(take(cb), b'SP MD3USR @ MD2XR.#XX.NDS.DEU.EU < MD4ABC $71_MD1BBS\r')
        self.feed(fb, b'OK\r')
        self.assertTrue(take(cb).endswith(CNTRL_Z + b'\r'))
        self.feed(fb, b'F>\r')
        self.assertEqual(box.acks, {'71_MD1BBS': 'S+'})
        self.assertTrue(fb.is_closed())


class TestOtherPartners(FlowEnv):
    def test_openbcm_forced_w0rli(self):
        box = Box('MD7BOX', {'fwd_mode': 'W0RLI'}, mails=[('P', 'MD3A', 'MD7BOX', 'MD4ABC', '81_MD1BBS')])
        fa, ca = self.master(box)
        self.feed(fa, f'{SID_BCM}\rMD7BOX>\r'.encode())
        self.assertEqual(take(ca), box.sid().encode() + b'\r')
        self.assertNotIn('F', box.sid())
        self.feed(fa, b'>\r')
        self.assertTrue(take(ca).startswith(b'SP MD3A @ MD7BOX < MD4ABC $81_MD1BBS'))

    def test_auto_with_f_stays_fbb(self):
        box = Box('MD7BOX', mails=[('P', 'MD3A', 'MD7BOX', 'MD4ABC', '91_MD1BBS')])
        fa, ca = self.master(box)
        self.feed(fa, f'{SID_BCM}\rMD7BOX>\r'.encode())
        first = take(ca)
        self.assertTrue(first.startswith(box.sid().encode() + b'\rFB P '), first)
        self.assertTrue(first.endswith(b'F>\r'))
        self.assertEqual(fa._mode, 'FBB')


class TestReviewR22d(FlowEnv):
    """ R22d S1-S3, N1-N3, N6 """

    def slave(self, box):
        cb = link(box.partner)
        fb = BBSConnection(box.bbs, cb, tx=False)
        self.feed(fb, f'{SID_XR}\r'.encode())
        take(cb)
        return fb, cb

    def test_s1_ex_inside_a_line_is_no_end(self):
        box = Box('MD2XR')
        fb, cb = self.slave(box)
        self.feed(fb, b'SP MD3USR @ MD1BBS < MD4XYZ $EX1\r')
        self.assertEqual(take(cb), b'OK\r')
        self.feed(fb, b'Links\r\r siehe http://a/ex\r')               # frame 1: no end yet
        self.assertEqual(take(cb), b'')
        self.assertEqual(box.stored, [])
        self.feed(fb, b'Rest\r' + CNTRL_Z + b'\r')                     # frame 2
        self.assertEqual(take(cb), b'>\r')
        self.assertIn(b'http://a/ex', box.stored[0]['raw'])
        self.assertIn(b'Rest', box.stored[0]['raw'])

    def test_s1_ex_line_ends_the_mail(self):
        box = Box('MD2XR')
        fb, cb = self.slave(box)
        self.feed(fb, b'SB ALL @ WW < MD4XYZ $EX2\r')
        take(cb)
        self.feed(fb, b'Titel\r\rText\r/EX\r')
        self.assertEqual(take(cb), b'>\r')
        self.assertEqual([m['bid'] for m in box.stored], ['EX2'])
        self.assertNotIn(b'/EX', box.stored[0]['raw'])

    def test_s2_greeting_with_arrow(self):
        box = Box('MD2XR', mails=[('P', 'MD3A', 'MD2XR', 'MD4ABC', 'G1_MD1BBS')])
        fa, ca = self.master(box)
        self.feed(fa, f'{SID_XR}\rHallo -->\rde MD2XR>\r'.encode())
        self.assertEqual(take(ca), box.sid().encode() + b'\r')
        self.feed(fa, b'>\r')
        self.assertEqual(take(ca), b'SP MD3A @ MD2XR < MD4ABC $G1_MD1BBS\r')
        self.feed(fa, b'OK\r')
        self.assertTrue(take(ca).endswith(CNTRL_Z + b'\r'))

    def test_s2_greeting_split_and_arrow_at_frame_end(self):
        box = Box('MD2XR', mails=[('P', 'MD3A', 'MD2XR', 'MD4ABC', 'G2_MD1BBS')])
        fa, ca = self.master(box)
        self.feed(fa, f'{SID_XR}\rWelcome <-->'.encode())                # no EOL: no prompt yet
        self.assertEqual(take(ca), b'')
        self.feed(fa, b' here\rHallo -->\r')                             # split at a line: early SID
        take(ca)
        # the slave still sends the end of its greeting, then '>' for our SID, then answers the SP
        self.feed(fa, b'de MD2XR>\r')
        self.assertEqual(take(ca), b'SP MD3A @ MD2XR < MD4ABC $G2_MD1BBS\r')
        self.feed(fa, b'>\rOK\r')
        self.assertTrue(take(ca).endswith(CNTRL_Z + b'\r'))
        self.feed(fa, b'>\r')
        self.assertEqual(box.acks, {'G2_MD1BBS': 'S+'})

    def test_s2_prompt_split_over_frames(self):
        box = Box('MD2XR')
        fa, ca = self.master(box)
        self.feed(fa, f'{SID_XR}\rMD2'.encode())
        self.feed(fa, b'XR>\r')
        self.assertEqual(take(ca), box.sid().encode() + b'\r')

    def test_s3_no_second_offer_when_ack_fails(self):
        box = Box('MD2XR', mails=[('P', 'MD3A', 'MD2XR', 'MD4ABC', 'L1_MD1BBS')])
        box.bbs.ack_next_fwd_q = lambda fwd_id, flag: None             # DB gives no row: stays in next_q
        fa, ca = self.master(box)
        self.feed(fa, f'{SID_XR}\rMD2XR>\r'.encode())
        self.feed(fa, b'>\r')
        self.assertEqual(take(ca).count(b'SP '), 1)
        self.feed(fa, b'NO\r>\r')
        self.assertEqual(take(ca), b'F>\r')

    def test_n1_unknown_send_command_gets_no(self):
        box = Box('MD2XR')
        fb, cb = self.slave(box)
        self.feed(fb, b'SX MD3USR @ MD1BBS < MD4XYZ $X9\r')
        self.assertEqual(take(cb), b'NO\r>\r')
        self.assertFalse(fb.is_closed())

    def test_n2_crlf_split_before_mail(self):
        box = Box('MD2XR')
        fb, cb = self.slave(box)
        self.feed(fb, b'SB ALL @ WW < MD4XYZ $N2\r')
        take(cb)
        self.feed(fb, b'\nTitel N2\r\nText\r\n' + CNTRL_Z + b'\r\n')
        self.assertEqual(box.stored[0]['subject'], 'Titel N2')

    def test_n6_timeout_and_abort_in_mail(self):
        box = Box('MD2XR', mails=[('P', 'MD3A', 'MD2XR', 'MD4ABC', 'T1_MD1BBS')])
        fa, ca = self.master(box)
        self.feed(fa, f'{SID_XR}\rMD2XR>\r'.encode())
        self.feed(fa, b'>\rOK\r')
        fa._conn_to_timer -= 3600                                       # dead link
        fa.connection_cron()
        self.assertTrue(fa.is_closed())
        self.assertEqual(box.acks, {})
        self.assertEqual(box.errors(), 1)
        rx = Box('MD2XR')
        fb, cb = self.slave(rx)
        self.feed(fb, b'SB ALL @ WW < MD4XYZ $T2\r')
        self.feed(fb, b'Titel\r\rhalbe Mail')
        fb._conn_to_timer -= 3600
        fb.connection_cron()
        self.assertTrue(fb.is_closed())
        self.assertEqual(rx.stored, [])
        self.assertIn('T2', fb.get_fwd_header())                       # end_fwd_conn frees the incoming BID


if __name__ == '__main__':
    unittest.main()
