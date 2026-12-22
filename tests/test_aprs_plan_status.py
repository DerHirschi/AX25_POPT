"""
    PRIO 69 S3: APRSmain.plan_status() shows the APRS retention in the planner (display only).
"""
import unittest
from unittest import mock

from tests.aprs_fakes import CfgStore, ais_cfg, aprs_cfg_patch, make_aprs_main


class TestPlanStatus(unittest.TestCase):
    def test_entry_and_last_run(self):
        with aprs_cfg_patch():
            aprs, _handler = make_aprs_main()
            (entry,) = aprs.plan_status()
            self.assertEqual(entry['eid'], 'job:aprs_retention')
            self.assertEqual(entry['rule_text'], 'alle 60 min')
            self.assertTrue(entry['enabled'])
            self.assertEqual(entry['note'], '')
            self.assertEqual(entry['last'], [])
            self.assertEqual(entry['next_due'], aprs._runtime_purge_timer)
            due = aprs._runtime_purge_timer
            with mock.patch('ax25aprs.aprs_station.purge_runtime', return_value=3):
                aprs._runtime_tasks(now=due)
            (entry,) = aprs.plan_status()
            self.assertEqual(entry['last'], [dict(ts=due, result='ok', reason='3')])
            self.assertEqual(entry['next_due'], due + 3600)
            with mock.patch('ax25aprs.aprs_station.purge_runtime', side_effect=OSError('disk')):
                aprs._runtime_tasks(now=due + 3600)
            self.assertEqual(aprs.plan_status()[0]['last'][0]['result'], 'error')
            self.assertEqual(aprs.plan_status()[0]['last'][0]['reason'], 'OSError')

    def test_retention_off(self):
        with aprs_cfg_patch(CfgStore(ais=ais_cfg(aprs_node_keep_days=0))):
            aprs, _handler = make_aprs_main()
            (entry,) = aprs.plan_status()
            self.assertFalse(entry['enabled'])
            self.assertEqual(entry['note'], 'aus')


if __name__ == '__main__':
    unittest.main()
