"""NETX T1 (doc/protokolle/bbs_netx.md 3.9.2, 3.9.3): WP in. WP PNs of partners at rank W, WP bulletins from the
forward at rank B, never answered; day limits before the parser (SECURITY>BBS-94 SOLL 4, KANN 2); own calls never
handed on. Invented calls (MD<n>xxx)."""
import logging
import shutil
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from bbs import bbs_wp_in as wi
from bbs import bbs_service_mail as sm
from bbs.bbs_main import BBS

T0 = 1798416000.0           # 2026-12-28, 00:00 UTC
LINE = b'On 261227 MD5USR/U @ MD2BBS.#AB.DEU.EU zip 12345 Hans Berlin\r'
OWN = 'MD1OWN'


def bl(origin='MD3BBS', bid='WPB1', text=LINE):
    return {'message_type': 'B', 'receiver': 'WP', 'bid_mid': bid, 'msg': text, 'sender_bbs': origin,
            'path': ['R:261228/0310Z @:MD2BBS.#AB.DEU.EU', f'R:261228/0300Z @:{origin}.#CD.DEU.EU']}   # header order


class Reader(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.now = [T0 + 3600]
        self.calls = []
        self.wp = wi.WpIn(own_calls=[OWN + '-1', 'MD1OWS'],
                          apply=lambda rows, rank, partner, now: self.calls.append((rows, rank, partner)) or
                          {'taken': len(rows)}, clock=lambda: self.now[0])

    def test_pn_rank_w_partner_of_the_session(self):
        self.assertTrue(self.wp.read_pn({'sender': 'WP', 'partner': 'md2bbs-3', 'bid': 'W1', 'msg': LINE}))
        rows, rank, partner = self.calls[0]
        self.assertEqual((rank, partner, [r['call'] for r in rows]), ('W', 'MD2BBS', ['MD5USR']))

    def test_bulletin_rank_b(self):
        self.assertTrue(self.wp.read_bulletin(bl(), 'MD2BBS'))
        self.assertEqual(self.calls[0][1:], ('B', 'MD2BBS'))

    def test_own_calls_never_handed_on(self):
        text = LINE + b'On 261227 MD1OWN-4/U @ MD9BBS zip 1 A B\rOn 261227 MD1OWS/U @ MD9BBS zip 1 A B\r'
        self.wp.read_pn({'sender': 'WP', 'partner': 'MD2BBS', 'msg': text})
        self.assertEqual([r['call'] for r in self.calls[0][0]], ['MD5USR'])
        self.assertEqual(self.wp.stats['own'], 2)

    def test_pn_limit_per_partner_before_the_parser(self):
        with mock.patch.object(wi.bbs_wp, 'parse', wraps=wi.bbs_wp.parse) as parse:
            for _ in range(wi.PN_DAY_PER_PARTNER):
                self.assertTrue(self.wp.read_pn({'sender': 'WP', 'partner': 'MD2BBS', 'msg': LINE}))
            self.assertFalse(self.wp.read_pn({'sender': 'WP', 'partner': 'MD2BBS', 'msg': LINE}))
            self.assertEqual(parse.call_count, wi.PN_DAY_PER_PARTNER)
            self.assertTrue(self.wp.read_pn({'sender': 'WP', 'partner': 'MD3BBS', 'msg': LINE}))       # another partner
            self.now[0] += 86400                                                        # next day
            self.assertTrue(self.wp.read_pn({'sender': 'WP', 'partner': 'MD2BBS', 'msg': LINE}))

    def test_bulletin_limits(self):
        for n in range(wi.BL_DAY_PER_ORIGIN):
            self.assertTrue(self.wp.read_bulletin(bl(bid=f'B{n}'), 'MD2BBS'))
        self.assertFalse(self.wp.read_bulletin(bl(bid='Bx'), 'MD2BBS'))                # one origin box: 10
        n = wi.BL_DAY_PER_ORIGIN
        box = 0
        while n < wi.BL_DAY:
            box += 1
            for _ in range(wi.BL_DAY_PER_ORIGIN):
                if n < wi.BL_DAY:
                    self.assertTrue(self.wp.read_bulletin(bl(origin=f'MD{box % 10}X{box // 10}Y'), 'MD2BBS'))
                    n += 1
        self.assertFalse(self.wp.read_bulletin(bl(origin='MD9NEW'), 'MD2BBS'))          # 50 in all
        self.assertEqual(self.wp.stats['bl'], wi.BL_DAY)

    def test_no_partner_no_read(self):
        self.assertFalse(self.wp.read_pn({'sender': 'WP', 'partner': '', 'msg': LINE}))
        self.assertFalse(self.wp.read_bulletin(bl(), ''))
        self.assertEqual(self.calls, [])

    def test_without_apply_only_counted(self):
        wp = wi.WpIn(clock=lambda: T0)
        self.assertTrue(wp.read_pn({'sender': 'WP', 'partner': 'MD2BBS', 'msg': LINE}))
        self.assertEqual(wp.stats['rows'], 1)

    def test_apply_error_never_stops(self):
        def bad(*_a):
            raise RuntimeError('db')
        wp = wi.WpIn(apply=bad, clock=lambda: T0)
        logging.disable(logging.NOTSET)
        with self.assertLogs('BBS', logging.ERROR):
            self.assertTrue(wp.read_pn({'sender': 'WP', 'partner': 'MD2BBS', 'msg': LINE}))

    def test_queries_never_answered(self):
        """ the reader has no way to send: a query is only counted (the WP server answers, T4) """
        self.wp.read_pn({'sender': 'WP', 'partner': 'MD2BBS', 'msg': b'MD8USR ?\r'})
        self.assertEqual((self.wp.stats['queries'], self.calls), (1, []))

    def test_origin_box(self):
        self.assertEqual(wi.origin_box(bl()['path']), 'MD3BBS')
        self.assertEqual(wi.origin_box([]), '')


class Wiring(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.dir = tempfile.mkdtemp(prefix='popt_t1_')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def box(self):
        box = object.__new__(BBS)
        box._pms_cfg = {'user': OWN}
        box._fwd_cfg = {'MD2BBS': {}}
        box.get_userDB = lambda: None
        return box

    def test_service_intake_reads_wp_pns(self):
        box = self.box()
        box._service_persist = True
        with mock.patch('cfg.constant.CFG_bbs_data_path', self.dir):
            svc = box.get_service_mail()
        msg = {'message_type': 'P', 'receiver': 'WP', 'recipient_bbs': OWN, 'bid_mid': 'W5_MD2BBS', 'msg': LINE,
               'sender': 'WP', 'sender_bbs': 'MD2BBS'}
        svc.take(msg, sm.service_kind(msg, OWN), 'MD2BBS')
        self.assertEqual(svc.run(), 1)
        self.assertEqual(box.get_wp_in().stats['pn'], 1)

    def intake(self, sender):
        """ SECURITY>BBS-96 MUSS 1: a PN to WP@<own> through the partner MD2BBS, written by sender """
        box = self.box()
        box._service_persist = True
        udb = mock.Mock()
        udb.wp_apply.return_value = {'taken': 1}
        box.get_userDB = lambda: udb
        with mock.patch('cfg.constant.CFG_bbs_data_path', self.dir):
            svc = box.get_service_mail()
            box.get_wp_out()
        msg = {'message_type': 'P', 'receiver': 'WP', 'recipient_bbs': OWN, 'bid_mid': f'W6_{len(sender)}', 'msg': LINE,
               'sender': sender, 'sender_bbs': 'MD3BBS'}
        svc.take(msg, sm.service_kind(msg, OWN), 'MD2BBS')
        svc.run()
        return box, udb

    def test_pn_of_a_user_to_wp_rank_b_never_w(self):
        """ KOORDINATION>BBS-203: read at rank B (never PRmail, never an origin), never counts for 'auto' """
        for sender in ('MD2USR', 'md2usr-7', 'WPX', ''):
            box, udb = self.intake(sender)
            rows, rank, partner, _now = udb.wp_apply.call_args[0]
            self.assertEqual((rank, partner), ('B', 'MD2BBS'), sender)
            stats = box.get_wp_in().stats
            self.assertEqual((stats['pn'], stats['bl'], stats['not_wp']), (0, 1, 1), sender)
            self.assertFalse(box.get_wp_out()._data.get('MD2BBS', {}).get('rx'), 'never counts for auto')

    def test_user_pns_under_the_bulletin_limit_of_their_box(self):
        wp = wi.WpIn(own_calls=[OWN], apply=lambda *a: {'taken': 1}, clock=lambda: T0 + 3600)
        rec = {'sender': 'MD2USR', 'sender_bbs': 'MD3BBS.#AB.DEU.EU', 'partner': 'MD2BBS', 'msg': LINE}
        got = [wp.read_pn(dict(rec)) for _ in range(wi.BL_DAY_PER_ORIGIN + 1)]
        self.assertEqual(got.count(True), wi.BL_DAY_PER_ORIGIN)
        self.assertFalse(got[-1])

    def test_pn_of_wp_of_the_partner_box_rank_w(self):
        for sender in ('WP', 'wp-1'):
            box, udb = self.intake(sender)
            rows, rank, partner, _now = udb.wp_apply.call_args[0]
            self.assertEqual((rank, partner), ('W', 'MD2BBS'), sender)
            self.assertTrue(box.get_wp_out()._data['MD2BBS']['rx'])

    def test_bulletin_only_from_a_configured_partner(self):
        box = self.box()
        self.assertTrue(box.note_wp_bulletin(bl(), 'MD2BBS-1'))
        self.assertFalse(box.note_wp_bulletin(bl(), 'MD9XXX'))
        self.assertEqual(box.get_wp_in().stats['bl'], 1)

    def test_user_db_apply_used_when_there(self):
        box = self.box()
        udb = mock.Mock()
        udb.wp_apply.return_value = {'taken': 1}
        box.get_userDB = lambda: udb
        box.note_wp_bulletin(bl(), 'MD2BBS')
        rows, rank, partner, _now = udb.wp_apply.call_args[0]
        self.assertEqual((rank, partner, rows[0]['call']), ('B', 'MD2BBS', 'MD5USR'))


class SessionHook(unittest.TestCase):
    """ the forward session reads a stored bulletin to WP (not a held one, not a PN, not another user) """

    def conn(self, **msg):
        from bbs.bbs_fwd_connection import BBSConnection
        c = object.__new__(BBSConnection)
        c._bbs = mock.Mock()
        c._dest_bbs_call = 'MD2BBS'
        c._logTag = 't '
        c._rx_msg_header = {'X1': {**bl(), 'flag': '$', **msg}}
        c._note_wp_bulletin('X1')
        return c._bbs.note_wp_bulletin

    def test_hook(self):
        self.assertEqual(self.conn().call_count, 1)
        self.assertEqual(self.conn(receiver='wp-1').call_count, 1)
        self.assertEqual(self.conn(flag='H').call_count, 0)
        self.assertEqual(self.conn(message_type='P').call_count, 0)
        self.assertEqual(self.conn(receiver='ALL').call_count, 0)


if __name__ == '__main__':
    unittest.main()
