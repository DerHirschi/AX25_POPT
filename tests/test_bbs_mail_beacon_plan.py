""" PRIO 69 S3 (SCHEDULER>BBS-5): BBS.plan_status() shows the MAIL beacon per port in the planner, display only. """
import unittest
from unittest.mock import MagicMock

from bbs import bbs_mail_beacon as mail_beacon
from bbs.bbs_main import BBS

TEXT = '%20\rMAIL\r$Q\r'          # interval 20 min


def _bbs(enabled=True, text=TEXT, send_if_empty=False):
    b = object.__new__(BBS)
    b._logTag = 't: '
    b._pms_cfg = {'mail_beacon': {'1': dict(enabled=enabled, text=text, send_if_empty=send_if_empty),
                                  '2': dict(enabled=False, text=text)}}
    b.is_port_quiet = MagicMock(return_value=False)
    b.send_mail_beacon = MagicMock(return_value=2)
    return b


class TestPlanStatus(unittest.TestCase):

    def test_off_gives_nothing(self):
        self.assertEqual(_bbs(enabled=False).plan_status(), [])
        b = _bbs()
        b._pms_cfg = {}
        self.assertEqual(b.plan_status(), [])

    def test_entry_and_next_due(self):
        b = _bbs()
        (entry,) = b.plan_status()
        self.assertEqual((entry['eid'], entry['title'], entry['port_ids'], entry['rule_text'], entry['enabled']),
                         ('mailbeacon:1', 'MAIL-Bake Port 1', (1,), 'alle 20 min', True))
        self.assertIsNone(entry['next_due'])            # before the first check
        self.assertEqual(entry['last'], [])
        b._mail_beacon_task(now=1000.0)
        self.assertEqual(b.plan_status()[0]['next_due'], 1000.0 + 20 * 60)

    def test_last_results(self):
        b = _bbs()
        b._mail_beacon_task(now=1000.0)
        b._mail_beacon_task(now=2200.0)                 # due: sent 2 frames
        self.assertEqual(b.plan_status()[0]['last'], [dict(ts=2200.0, result='ok', reason='')])
        b.send_mail_beacon.return_value = 0
        b._mail_beacon_task(now=3400.0)
        self.assertEqual(b.plan_status()[0]['last'], [dict(ts=3400.0, result='skipped', reason='no new mail')])
        b.is_port_quiet.return_value = True
        b._mail_beacon_task(now=4600.0)
        self.assertEqual(b.plan_status()[0]['last'], [dict(ts=4600.0, result='skipped', reason='DX mode')])
        b.is_port_quiet.return_value = False
        b.send_mail_beacon.side_effect = RuntimeError('x')
        with self.assertLogs('PoPT', level='ERROR'):
            b._mail_beacon_task(now=5800.0)
        self.assertEqual(b.plan_status()[0]['last'], [dict(ts=5800.0, result='error', reason='see log')])

    def test_never_raises(self):
        b = _bbs()
        b._mail_beacon_cfg = MagicMock(side_effect=RuntimeError('cfg'))
        self.assertEqual(b.plan_status(), [])
        b = _bbs(text=None)
        default = mail_beacon.parse_beacon_file(mail_beacon.DEFAULT_TEMPLATE)['interval']     # as the task uses it
        self.assertEqual(b.plan_status()[0]['rule_text'], f'alle {default} min')

    def test_minimum_interval(self):
        self.assertEqual(_bbs(text='%1\rMAIL\r').plan_status()[0]['rule_text'], 'alle 10 min')


class TestPercentZero(unittest.TestCase):
    """ E6 (CONVERSE>BBS-5): '%0' in the beacon text switches the beacon off like FBB """

    def test_off_in_task_and_plan(self):
        b = _bbs(text='%0\rMAIL\r$Q\r')
        for now in (1000.0, 1000.0 + 3600, 1000.0 + 7200):
            b._mail_beacon_task(now=now)
        b.send_mail_beacon.assert_not_called()
        (entry,) = b.plan_status()
        self.assertEqual((entry['rule_text'], entry['enabled'], entry['next_due']), ('aus (%0)', False, None))


if __name__ == '__main__':
    unittest.main()
