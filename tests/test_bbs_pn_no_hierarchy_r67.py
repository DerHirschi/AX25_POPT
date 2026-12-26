""" TESTBBS>KOORDINATION-124: a PN to '@ MD3BBS' without hierarchy, MD3BBS a direct partner: before it was an ERROR
'Regio-Error ... Maybe Bulletin as PN ?' and NO ROUTE; now it goes to the partner (as FBB). Invented calls only. """
import cli  # noqa: F401  (import order)
import logging
import unittest
from unittest import mock

from tests.log_assert import assert_no_logs
from tests.test_bbs_pn_route import box, part


def lookup(b, recipient_bbs, receiver='MD3USR', path=()):
    msg = {'mid': 7, 'receiver': receiver, 'recipient_bbs': recipient_bbs,
           'recipient_bbs_call': recipient_bbs.split('.')[0], 'bid_mid': 'X7_MD4BBS'}
    with mock.patch.object(b, '_path_and_heard', return_value=list(path)):
        return b._pn_lookup(msg)


class TestNoHierarchy(unittest.TestCase):
    def test_direct_partner_without_hierarchy(self):
        b = box({'MD2HUB': part(pn_fwd_h_out=['DEU']), 'MD3BBS': part()})
        with assert_no_logs(self, 'BBS', logging.WARNING):
            self.assertEqual(lookup(b, 'MD3BBS'), 'MD3BBS')

    def test_call_and_bbs_rules_without_hierarchy(self):
        b = box({'MD2HUB': part(pn_fwd_bbs_out=['MD6BBS']), 'MD7HUB': part(pn_fwd_call_out=['MD8USR'])})
        self.assertEqual(lookup(b, 'MD6BBS'), 'MD2HUB')
        self.assertEqual(lookup(b, 'MD9BBS', receiver='MD8USR'), 'MD7HUB')

    def test_unknown_without_hierarchy_no_route_no_error(self):
        b = box({'MD2HUB': part(pn_fwd_h_out=['DEU'])}, pms={'pn_auto_path': 0})
        with assert_no_logs(self, 'BBS', logging.ERROR):
            self.assertEqual(lookup(b, 'MD6BBS'), '')

    def test_partner_on_the_path_not_back(self):
        b = box({'MD3BBS': part()}, pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b, 'MD3BBS', path=['MD3BBS']), '')


if __name__ == '__main__':
    unittest.main()
