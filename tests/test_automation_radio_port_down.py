"""
Bug hunt R42 (automation): a rule with a radio action while its port is down, and when it comes back.
Before: the beacon went to a port whose device was not running (the frame was dropped), the log said
'sent', the planner got 'ok' and the send brake counted a send, so after the port came back the rule could
not send for 600 s. Now: skipped ('not_sent'), the brake does not count it. Fakes only, no PoPT start.
"""
import unittest
from types import SimpleNamespace

from test_automation_rules_s4d import RadioBase, rule

from automation.rules import RuleEngine, SendBrake

BEACON = [{'type': 'beacon', 'beacon_id': '0:MD1XXX>BEACON'}]


class PortDownTest(RadioBase):
    def setUp(self):
        super().setUp()
        self.port = SimpleNamespace(device_is_running=False)
        self.ph.port_manager = SimpleNamespace(get_all_ports=lambda: {0: self.port})
        self.results = []

    def make(self, rules):
        man = super().make(rules)
        man.engine.on_result = lambda r, result, reason: self.results.append((result, reason))
        return man

    def test_beacon_on_a_down_port(self):
        self.make([rule('b', BEACON)])
        with self.assertLogs(level='WARNING') as logs:
            self.fire()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.results, [('skipped', 'not_sent')])
        self.assertIn('port 0 is down', '\n'.join(logs.output))
        self.port.device_is_running = True                  # the port is back
        self.fire()
        self.assertEqual(self.sent, [('beacon', 'BEACON')])  # at once: the brake did not count the try
        self.assertEqual(self.results[-1], ('ok', ''))

    def test_counter_check_brake_still_works(self):
        self.port.device_is_running = True
        self.make([rule('b', BEACON)])
        self.fire()
        self.fire()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.results, [('ok', ''), ('skipped', 'send_brake')])

    def test_aprs_only_running_ports(self):
        self.cfg.aprs['MD2XXX']['be_ports'] = [0, 1]
        self.ph.port_manager = SimpleNamespace(get_all_ports=lambda: {0: self.port,
                                                                      1: SimpleNamespace(device_is_running=True)})
        self.make([rule('a', [{'type': 'aprs_beacon', 'from_call': 'MD2XXX'}])])
        self.fire()
        self.assertEqual(self.aprs_ports, [[1]])

    def test_aprs_all_down(self):
        self.make([rule('a', [{'type': 'aprs_beacon', 'from_call': 'MD2XXX'}])])
        with self.assertLogs(level='WARNING'):
            self.fire()
        self.assertEqual(self.aprs_ports, [])
        self.assertEqual(self.results, [('skipped', 'not_sent')])

    def test_beacons_switched_off_do_not_count(self):
        self.port.device_is_running = True
        self.cfg.beacon_on = False
        self.make([rule('b', BEACON)])
        with self.assertLogs(level='WARNING'):
            self.fire()
        self.cfg.beacon_on = True
        self.fire()
        self.assertEqual(self.sent, [('beacon', 'BEACON')])

    def test_no_port_list_counts_as_up(self):
        del self.ph.port_manager
        self.make([rule('b', BEACON)])
        self.fire()
        self.assertEqual(self.sent, [('beacon', 'BEACON')])


class RefundTest(unittest.TestCase):
    def test_refund_only_the_last_allow(self):
        clock = SimpleNamespace(t=1000.0)
        brake = SendBrake(clock=lambda: clock.t)
        r = {'id': 'r'}
        self.assertTrue(brake.allow(r, 0)[0])
        clock.t += 700
        self.assertTrue(brake.allow(r, 0)[0])
        self.assertFalse(brake.refund(r, 1))               # another action: no
        self.assertTrue(brake.refund(r, 0))
        self.assertFalse(brake.refund(r, 0))               # only once
        self.assertEqual(brake.state()['last'], [['r', 0, 1000.0]])     # the send before stays counted
        self.assertEqual(len(brake.state()['global']), 1)

    def test_error_in_radio_action_does_not_count(self):
        def boom(act, ev, r):
            raise OSError('port gone')
        eng = RuleEngine([rule('b', BEACON)], executors={'beacon': boom})
        eng.fire('cli', 'GO')
        with self.assertLogs(level='ERROR'):
            eng.tick()
        self.assertEqual(eng.brake.state()['last'], [])


if __name__ == '__main__':
    unittest.main()
