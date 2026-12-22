"""
Decision Koordination 22.12. (bug hunt R42): a radio action that could not send because its port is down is
not sent later; the sysop gets 'not sent, port down' in the monitor and through notify, at most once per
PORT_DOWN_MSG_EVERY per rule. Fakes only, no PoPT start.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from test_automation_rules_s4d import RadioBase, rule

from automation.manager import PORT_DOWN_MSG_EVERY
from cfg.string_tab_automation import STR_TABLE_AUTOMATION
from cfg.string_tab_planner import STR_TABLE_PLANNER
from schedule.plan_view import REASONS

BEACON = [{'type': 'beacon', 'beacon_id': '0:MD1XXX>BEACON'}]


class PortDownMsgTest(RadioBase):
    def setUp(self):
        super().setUp()
        self.port = SimpleNamespace(device_is_running=False)
        self.ph.port_manager = SimpleNamespace(get_all_ports=lambda: {0: self.port})
        pub = mock.patch('core.notify.publish')
        self.publish = pub.start()
        self.addCleanup(pub.stop)

    def monitor(self):
        return [c.args[0] for c in self.ph.api.sysmsg_to_gui.call_args_list]

    def test_message_once_per_rule_and_interval(self):
        self.make([rule('b', BEACON, name='Morgenbake'), rule('c', BEACON)])
        with self.assertLogs(level='WARNING'):
            for _ in range(3):
                self.fire()
                self.clock.t += 60
        self.assertEqual(self.mgr.port_down_msgs, 2)                 # b and c, once each
        self.assertEqual(len(self.monitor()), 2)
        self.assertTrue(any('Morgenbake' in t and '0' in t for t in self.monitor()))
        self.assertEqual([c.args[0] for c in self.publish.call_args_list], ['port_down', 'port_down'])
        self.assertEqual(sorted(c.kwargs['key'] for c in self.publish.call_args_list), ['rule:b', 'rule:c'])
        self.clock.t += PORT_DOWN_MSG_EVERY
        self.fire()
        self.assertEqual(self.mgr.port_down_msgs, 4)                 # after the interval again
        self.assertEqual(self.sent, [])                              # never sent later

    def test_no_resend_when_the_port_is_back(self):
        self.make([rule('b', BEACON)])
        with self.assertLogs(level='WARNING'):
            self.fire()
        self.port.device_is_running = True
        self.mgr.tick()
        self.mgr.tick()
        self.assertEqual(self.sent, [])                              # nothing sent by itself
        self.fire()
        self.assertEqual(self.sent, [('beacon', 'BEACON')])          # the next trigger sends

    def test_counter_check_no_message_when_up_or_other_skip(self):
        self.port.device_is_running = True
        self.make([rule('b', BEACON)])
        self.fire()
        self.cfg.beacon_on = False
        self.clock.t += 700
        with self.assertLogs(level='WARNING'):
            self.fire()                                              # skipped, but not for a down port
        self.assertEqual(self.mgr.port_down_msgs, 0)
        self.publish.assert_not_called()

    def test_aprs_partly_down_sends_without_message(self):
        self.cfg.aprs['MD2XXX']['be_ports'] = [0, 1]
        self.ph.port_manager = SimpleNamespace(get_all_ports=lambda: {0: self.port,
                                                                      1: SimpleNamespace(device_is_running=True)})
        self.make([rule('a', [{'type': 'aprs_beacon', 'from_call': 'MD2XXX'}])])
        self.fire()
        self.assertEqual((self.aprs_ports, self.mgr.port_down_msgs), ([[1]], 0))
        self.ph.port_manager = SimpleNamespace(get_all_ports=lambda: {0: self.port, 1: self.port})
        self.clock.t += 700
        with self.assertLogs(level='WARNING'):
            self.fire()
        self.assertEqual(self.mgr.port_down_msgs, 1)
        self.assertIn('0, 1', self.monitor()[0])


class TextsTest(unittest.TestCase):
    def test_eleven_languages(self):
        msg = STR_TABLE_AUTOMATION['auto_port_down_msg']
        self.assertEqual(len(msg), 11)
        for text in msg:
            self.assertEqual(text.format(rule='R', ports='0'), text.replace('{rule}', 'R').replace('{ports}', '0'))
        self.assertEqual(len(STR_TABLE_PLANNER['pl_rs_not_sent']), 11)
        self.assertIn('not_sent', REASONS)


if __name__ == '__main__':
    unittest.main()
