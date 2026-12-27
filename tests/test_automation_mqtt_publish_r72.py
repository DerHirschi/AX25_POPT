import cli  # noqa: F401  (import order: avoids circular imports)
"""
R72 PRIO 107 step 6 (KOORDINATION, DEV-Plan-Wizard LISTEN_ABGLEICH_R72 #2 MUSS): the rule action mqtt_publish had no
executor - a rule with it did nothing. Now automation/manager.py publishes through the core's MqttService, only under
<prefix>/rule/<name> (sketch SKIZZE_MQTT_HA Q4), with the limits of the action var. Fakes only, no PoPT start.
"""
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from automation import rules as R
from automation.manager import AutomationManager, VAR_MAX_LEN
from automation.sensors import SensorStore
from mqtt_client.service import RULE_TEXT_MAX, MqttService
from test_automation_rules_s4d import Clock, FakeCfg


class FakeMqtt:
    def __init__(self, running=True):
        self.running = running
        self.sent = []

    def publish_rule(self, name, text):
        if not self.running:
            return False
        self.sent.append((name, text))
        return True


class ExecutorTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.conns = {}
        self.mqtt = FakeMqtt()
        ph = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=lambda text: None),
                             get_all_connections=lambda: self.conns)
        tmp = tempfile.mkdtemp(prefix='auto_mqtt_')
        self.addCleanup(shutil.rmtree, tmp, True)
        self.man = AutomationManager(get_port_handler=lambda: ph, store=SensorStore(clock=self.clock),
                                     clock=self.clock, cfg=FakeCfg(), data_dir=tmp, get_mqtt=lambda: self.mqtt)

    def run_states(self, act, states=(True, False, True, False)):
        self.man.set_user_rules([R.new_rule('link', {'type': 'alarm', 'alarm': 'conn'}, [act])])
        for value in states:
            if value:
                self.conns[1] = object()
            else:
                self.conns.clear()
            self.clock.t += 0.5
            self.man.tick()

    def test_on_and_off_texts(self):
        self.run_states({'type': 'mqtt_publish', 'name': 'link', 'on': 'up', 'off': 'down'})
        self.assertEqual(self.mqtt.sent, [('link', 'up'), ('link', 'down')] * 2)

    def test_defaults_on_only_without_off(self):
        self.run_states({'type': 'mqtt_publish', 'name': 'link'}, (True, False))
        self.assertEqual(self.mqtt.sent, [('link', 'ON')])
        self.mqtt.sent.clear()
        self.run_states({'type': 'mqtt_publish', 'name': 'link2', 'off': 'OFF'}, (True, False))
        self.assertEqual(self.mqtt.sent, [('link2', 'ON'), ('link2', 'OFF')])

    def test_same_text_sent_again(self):
        """ bug hunt R72: no 'same again' skip - a new broker (MQTT off / on, another broker) or a dropped queue
        entry would never get the state again """
        self.run_states({'type': 'mqtt_publish', 'name': 'link', 'on': 'x', 'off': 'x'})
        self.assertEqual(self.mqtt.sent, [('link', 'x')] * 4)

    def test_new_broker_gets_the_state_on_the_next_event(self):
        self.run_states({'type': 'mqtt_publish', 'name': 'link', 'on': 'up', 'off': 'up'}, (True,))
        self.mqtt = FakeMqtt()               # MQTT off and on with another broker: a new service, empty
        self.man._get_mqtt = lambda: self.mqtt
        self.run_states({'type': 'mqtt_publish', 'name': 'link', 'on': 'up', 'off': 'up'}, (False,))
        self.assertEqual(self.mqtt.sent, [('link', 'up')])

    def test_text_limited_like_var(self):
        self.run_states({'type': 'mqtt_publish', 'name': 'link', 'on': 'a\nb' + 'c' * 80}, (True,))
        (name, text), = self.mqtt.sent
        self.assertNotIn('\n', text)
        self.assertLessEqual(len(text), VAR_MAX_LEN)
        self.assertLessEqual(VAR_MAX_LEN, RULE_TEXT_MAX)

    def test_mqtt_not_running_tries_again_on_the_next_change(self):
        self.mqtt.running = False
        self.run_states({'type': 'mqtt_publish', 'name': 'link', 'on': 'up', 'off': 'down'}, (True,))
        self.assertEqual(self.mqtt.sent, [])
        self.mqtt.running = True
        self.run_states({'type': 'mqtt_publish', 'name': 'link', 'on': 'up', 'off': 'down'}, (False, True))
        self.assertEqual(self.mqtt.sent, [('link', 'down'), ('link', 'up')])

    def test_without_service_and_with_a_raising_one_the_tick_goes_on(self):
        self.man._get_mqtt = lambda: None
        self.run_states({'type': 'mqtt_publish', 'name': 'link'}, (True,))

        class Broken:
            def publish_rule(self, name, text):
                raise RuntimeError('x')
        self.man._get_mqtt = lambda: Broken()
        self.run_states({'type': 'mqtt_publish', 'name': 'link', 'on': 'y'}, (False, True))

    def test_validation_of_the_name(self):
        for name, ok in (('link', True), ('Door_1', True), ('a/b', False), ('#', False), ('', False),
                         ('x' * 17, False), ('1abc', False)):
            rule = R.new_rule('r', {'type': 'alarm', 'alarm': 'conn'}, [{'type': 'mqtt_publish', 'name': name}])
            errors = R.validate_rule(rule)[0]
            self.assertEqual(not errors, ok, (name, errors))


class EditorAndStore(unittest.TestCase):
    """ gap audit R72: the planner's rules tab builds its form from rule_api.fields and stores through rules_store -
    neither knew mqtt_publish, so the action could not be made in the GUI and a stored one was refused """
    def test_form_fields(self):
        from automation import rule_api
        self.assertIn('mqtt_publish', rule_api.kinds()['action'])
        fields = {f['key']: f for f in rule_api.fields('mqtt_publish', 'action')}
        self.assertEqual(set(fields), {'name', 'on', 'off'})
        self.assertTrue(fields['name']['required'])
        self.assertEqual(fields['on']['default'], 'ON')
        self.assertIn('MQTT', rule_api.describe(R.new_rule('r', {'type': 'alarm', 'alarm': 'conn'},
                                                              [{'type': 'mqtt_publish', 'name': 'door'}])))

    def test_stored(self):
        from automation import rules_store as rs
        rule = R.new_rule('r', {'type': 'alarm', 'alarm': 'conn'},
                          [{'type': 'mqtt_publish', 'name': 'door', 'on': 'open', 'off': 'closed'}])
        self.assertEqual(rs.check_rule(rule), [])


class ServiceTest(unittest.TestCase):
    """ MqttService.publish_rule: only <prefix>/rule/<name>, retained; never a free topic """
    def setUp(self):
        self.svc = MqttService(lambda: {}, None)
        self.calls = []
        self.svc.publish = lambda sub, payload, retain=False, qos=0: self.calls.append((sub, payload, retain)) or True

    def test_topic_and_retain(self):
        self.assertTrue(self.svc.publish_rule('door', 'open'))
        self.assertEqual(self.calls, [('rule/door', 'open', True)])

    def test_refused(self):
        for name, text in (('a/b', 'x'), ('+', 'x'), ('#', 'x'), ('', 'x'), (None, 'x'), ('door', 'a\x00'),
                           ('door', 'x' * (RULE_TEXT_MAX + 1)), ('door', None), ('x' * 17, 'x')):
            self.assertFalse(self.svc.publish_rule(name, text), (name, text))
        self.assertEqual(self.calls, [])

    def test_off_without_a_link(self):
        self.assertFalse(MqttService(lambda: {}, None).publish_rule('door', 'open'))


if __name__ == '__main__':
    unittest.main()
