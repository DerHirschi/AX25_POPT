"""
KOORDINATION>BBS-265 (bbs_netx.md 2.1.1): which software speaks NETX is one list, NETX_SOFTWARE; every sender asks
netx_capable. A partner of other software, under the minimum version or without a SID gets no NETX mail; WP out
does not depend on NETX (WP on + netx off: the WP mail goes, no NETX mail). Invented calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order)
import datetime
import shutil
import tempfile
import unittest
from unittest import mock

from bbs import bbs_netx_software as ns
from bbs import bbs_wp_out as wo
from bbs.bbs_main import BBS
from bbs.bbs_partner_sid import PartnerSid

ON = {'netx': True, 'netx_routes': True, 'netx_links': True, 'regio': '#CD.DEU.EU'}
T0 = 1798416000.0


class Capable(unittest.TestCase):
    def test_list_is_popt_from_the_reader_version(self):
        self.assertEqual(ns.NETX_SOFTWARE, {'POPTBOX': {'netx': (2, 127, 99), 'wp': (2, 127, 101),
                                                        'udb': (2, 127, 103)}})       # R83 A6

    def test_feature_wp(self):
        """ 3.2.3 E1: the joined mail from 2.127.101; below, unreadable or missing: two mails """
        for ver, want in (('2.127.100', False), ('2.127.101', True), ('2.128.0', True), ('x', False), ('', False),
                          (None, False)):
            with self.subTest(ver=ver):
                self.assertIs(ns.netx_capable('PoPTBOX', ver, 'wp'), want)
        self.assertTrue(ns.netx_capable('PoPTBOX', '2.127.100'))            # NETX itself still from 2.127.99
        self.assertFalse(ns.netx_capable('PoPTBOX', '2.127.101', 'udb'))    # a feature not in the list
        with mock.patch.dict(ns.NETX_SOFTWARE, {'MD2SOFT': (1, 2)}):         # a bare tuple: NETX only
            self.assertTrue(ns.netx_capable('MD2SOFT', '1.2'))
            self.assertFalse(ns.netx_capable('MD2SOFT', '9.9', 'wp'))

    def test_capable(self):
        for soft, ver, want in (('PoPTBOX', '2.127.99', True), ('POPTBOX', '2.128.1', True),
                                ('poptbox', (2, 127, 99), True), ('PoPTBOX', '2.127.98', False),
                                ('PoPTBOX', '', False), ('PoPTBOX', None, False), ('FBB', '7.0.10', False),
                                ('BPQ', '6.0.24', False), ('', '2.127.99', False), (None, None, False)):
            with self.subTest(soft=soft, ver=ver):
                self.assertIs(ns.netx_capable(soft, ver), want)

    def test_extending_the_list_is_one_line(self):
        with mock.patch.dict(ns.NETX_SOFTWARE, {'MD2SOFT': (1, 2)}):
            self.assertTrue(ns.netx_capable('md2soft', '1.2'))
            self.assertFalse(ns.netx_capable('MD2SOFT', '1.1.9'))
        self.assertFalse(ns.netx_capable('MD2SOFT', '1.2'))                 # counter test: gone with the line

    def test_partner_without_sid(self):
        sid = PartnerSid(tempfile.gettempdir(), persist=False)
        self.assertFalse(ns.partner_capable(sid, 'MD2BBX'))
        self.assertFalse(ns.partner_capable(None, 'MD2BBX'))
        sid.note('MD2BBX', 'PoPTBOX', '2.127.99')
        self.assertTrue(ns.partner_capable(sid, 'MD2BBX'))


class Box(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        b = object.__new__(BBS)
        b._logTag = 't '
        b._pms_cfg = {'user': 'MD1OWN'}
        b._own_bbs_address = 'MD1OWN.#AB.DEU.EU'
        b._fwd_cfg = {'MD2BBX': dict(ON), 'MD3BBS': dict(ON), 'MD4BBS': dict(ON), 'MD5BBS': dict(ON)}
        sid = b._partner_sid = PartnerSid(self.dir, persist=False)
        sid.note('MD2BBX', 'PoPTBOX', '2.127.99')
        sid.note('MD3BBS', 'PoPTBOX', '2.127.96')       # older than the reader
        sid.note('MD4BBS', 'FBB', '7.0.10')             # other software, netx on
        # MD5BBS: no SID yet
        b.new_msg = mock.Mock(return_value=7)
        b.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        self.box = b

    def partners(self):
        return [c for c, _p in self.box._netx_partners()]

    def test_only_capable_partners(self):
        self.assertEqual(self.partners(), ['MD2BBX'])

    def test_extended_list_takes_the_other_software(self):
        with mock.patch.dict(ns.NETX_SOFTWARE, {'FBB': (7, 0)}):
            self.assertEqual(self.partners(), ['MD2BBX', 'MD4BBS'])
        self.assertEqual(self.partners(), ['MD2BBX'])

    def test_lower_minimum_takes_the_older_popt(self):
        with mock.patch.dict(ns.NETX_SOFTWARE, {'POPTBOX': (2, 127, 90)}):
            self.assertEqual(self.partners(), ['MD2BBX', 'MD3BBS'])

    def test_state_shows_capable_and_sid(self):
        state = {p['call']: p for p in self.box.netx_state()['partners']}
        self.assertEqual({c: (p['capable'], p['sid_known'], p['sendable']) for c, p in state.items()},
                         {'MD2BBX': (True, True, True), 'MD3BBS': (False, True, False),
                          'MD4BBS': (False, True, False), 'MD5BBS': (False, False, False)})

    def test_wp_goes_without_netx(self):
        """ BBS-265 1: WP on, NETX off -> the WP mail goes, no NETX mail (and none to the FBB box either) """
        self.box._fwd_cfg = {'MD2BBX': {'wp_out': 'on', 'regio': '#CD.DEU.EU'},
                             'MD4BBS': {'wp_out': 'on', 'regio': '#EF.DEU.EU'}}
        udb = mock.Mock()
        udb.wp_rows.side_effect = lambda cursor, limit: ([dict(call='MD5USR', haddr='MD1OWN.#AB.DEU.EU', zip='1',
                                                               name='Hans', qth='Ort',
                                                               changed_date=datetime.date(2026, 12, 27))],
                                                         cursor + 1)
        self.box.get_userDB = lambda: udb
        self.box._wp_out = wo.WpOut(self.dir, persist=False)
        self.assertEqual(self.partners(), [])
        self.assertEqual(self.box._wp_out_task(T0), 2)
        self.assertEqual(sorted(c[0][0]['receiver'] for c in self.box.new_msg.call_args_list), ['WP', 'WP'])
        self.assertFalse(any(c[0][0]['receiver'] == 'NETX' for c in self.box.new_msg.call_args_list))


if __name__ == '__main__':
    unittest.main()
