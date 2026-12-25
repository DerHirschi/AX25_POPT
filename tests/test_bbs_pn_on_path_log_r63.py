"""R63 (live log, KOORDINATION): 'No FWD to <box>. BBS already on Path !!??!!' was an ERROR for every PN that came
from that partner and does not go back - the normal case. Now INFO; an ERROR only when no way is left after it.
Invented calls (MD<n>xxx) only."""
import cli  # noqa: F401  (import order)
import logging
import unittest
from unittest import mock

from tests.log_assert import assert_no_logs
from tests.test_bbs_pn_route import box, part

MSG = {'mid': 7, 'receiver': 'MD5ABC', 'recipient_bbs': 'MD5BBS.#HH.DEU.EU', 'bid_mid': 'X7_MD3BBS'}


def lookup(b, path):
    with mock.patch.object(b, '_path_and_heard', return_value=list(path)):
        return b._pn_lookup(dict(MSG))


class TestOnPathLog(unittest.TestCase):
    def test_came_from_partner_other_way_no_error(self):
        b = box({'MD3BBS': part(pn_fwd_h_out=['DEU']), 'MD4HUB': part(pn_fwd_h_out=['DEU'])})
        with assert_no_logs(self, 'BBS', logging.WARNING):
            self.assertEqual(lookup(b, ['MD3BBS']), 'MD4HUB')
        with self.assertLogs('BBS', logging.INFO) as cm:
            lookup(b, ['MD3BBS'])
        line = [r for r in cm.output if 'MD3BBS' in r and 'No FWD' in r]
        self.assertEqual(len(line), 1, cm.output)
        self.assertTrue(line[0].startswith('INFO:'), line)
        self.assertNotIn('!!', line[0])

    def test_no_way_left_is_an_error(self):
        b = box({'MD3BBS': part(pn_fwd_h_out=['DEU'])}, pms={'pn_auto_path': 0})
        with self.assertLogs('BBS', logging.ERROR) as cm:
            self.assertEqual(lookup(b, ['MD3BBS']), '')
        self.assertEqual(len(cm.output), 1, cm.output)
        self.assertIn('MD3BBS', cm.output[0])
        self.assertIn('No FWD-Path found', cm.output[0])

    def test_no_way_without_on_path_stays_a_warning(self):
        b = box({'MD3BBS': part(pn_fwd=False)}, pms={'pn_auto_path': 0})
        with assert_no_logs(self, 'BBS', logging.ERROR):
            self.assertEqual(lookup(b, []), '')


if __name__ == '__main__':
    unittest.main()
