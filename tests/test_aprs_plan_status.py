"""
    PRIO 69 S3: APRSmain.plan_status() shows the APRS retention in the planner (display only).
"""
import time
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
            self.assertAlmostEqual(entry['next_due'], time.time() + 3600, delta=5)     # wall clock for display
            due = aprs._runtime_purge_timer
            with mock.patch('ax25aprs.aprs_station.purge_runtime', return_value=3), \
                    mock.patch('ax25aprs.aprs_station.time.time', return_value=1_800_000_000.0):
                aprs._runtime_tasks(now=due)
            (entry,) = aprs.plan_status()
            self.assertEqual(entry['last'], [dict(ts=1_800_000_000.0, result='ok', reason='3')])
            self.assertEqual(aprs._runtime_purge_timer, due + 3600)
            with mock.patch('ax25aprs.aprs_station.purge_runtime', side_effect=OSError('disk')):
                aprs._runtime_tasks(now=due + 3600)
            self.assertEqual(aprs.plan_status()[0]['last'][0]['result'], 'error')
            self.assertEqual(aprs.plan_status()[0]['last'][0]['reason'], 'OSError')

    def test_clock_set_back_does_not_stop_the_timers(self):
        # SCHEDULER>APRS-6: wall clock 25 h back (Pi without RTC, NTP step): retention, sync and
        # watchdog still run on time (time.monotonic)
        with aprs_cfg_patch():
            aprs, _handler = make_aprs_main()
            back = time.time() - 25 * 3600
            mono = aprs._runtime_purge_timer
            with mock.patch('ax25aprs.aprs_station.purge_runtime', return_value=0) as purge, \
                    mock.patch('ax25aprs.aprs_station.time.time', return_value=back), \
                    mock.patch('ax25aprs.aprs_station.time.monotonic', return_value=mono):
                aprs._runtime_tasks()
                self.assertEqual(purge.call_count, 1)
                self.assertEqual(aprs.plan_status()[0]['next_due'], back + 3600)
            self.assertGreater(aprs._watchdog_last, time.monotonic())
            self.assertLess(aprs._watchdog_last, time.monotonic() + 3600)

    def test_retention_off(self):
        with aprs_cfg_patch(CfgStore(ais=ais_cfg(aprs_node_keep_days=0))):
            aprs, _handler = make_aprs_main()
            (entry,) = aprs.plan_status()
            self.assertFalse(entry['enabled'])
            self.assertEqual(entry['note'], 'aus')


if __name__ == '__main__':
    unittest.main()
