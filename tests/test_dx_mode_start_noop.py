"""
KOORDINATION>CORE-31 (R43): DxMode.start() on ports that are already in the mode sent a dx_mode event with
ports=[] and by=<caller> (and a second log line and sysop message). Now such a start changes nothing visible:
no event, no message; new ports still give one event with exactly those ports.
"""
import unittest

from tests.test_dx_mode import _Base


class TestStartNoop(_Base):

    def test_no_event_without_new_ports(self):
        dx = self.dx()
        events = []
        dx.add_dx_mode_listener(events.append)
        self.assertTrue(dx.start([1], by='hand'))
        self.assertEqual([(e['on'], e['ports']) for e in events], [(True, [1])])
        n_msg = len(self.notified)
        self.assertTrue(dx.start([1], by='rule:7'))            # already on: still True, nothing else
        self.assertEqual(len(events), 1)
        self.assertEqual(len(self.notified), n_msg)
        self.assertTrue(dx.is_active(1))
        # counter-check: a new port is one event with only that port, by the caller
        self.assertTrue(dx.start([1, 2], by='rule:7'))
        self.assertEqual([(e['ports'], e['by']) for e in events[1:]], [([2], 'rule:7')])
        self.assertEqual(len(self.notified), n_msg + 1)

    def test_takeover_still_ends_alarm_tail(self):
        dx = self.dx()
        self.assertTrue(dx.start([1], by='dx_alarm'))
        self.assertTrue(dx._by_alarm)
        self.assertTrue(dx.start([1], by='hand'))              # no event, but taken over by hand
        self.assertFalse(dx._by_alarm)


if __name__ == '__main__':
    unittest.main()
