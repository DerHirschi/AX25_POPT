"""
SECURITY>WEB-67 KANN 1: name and field patterns end in \\Z, not '$' - in Python '$' also matches before a
trailing '\\n', so 'abc\\n' passed a .match check (publish_rule would have made the topic 'rule/abc\\n').
"""
import unittest

from cfg import mqtt_cfg
from gui.settings import mqtt_model
from mqtt_client import commands, sent_store, service


class TrailingNewline(unittest.TestCase):
    def test_patterns(self):
        cases = ((service.RULE_NAME_RE, 'door'), (commands._RULE_NAME, 'door'),
                 (mqtt_cfg._HOST_RE, 'broker.example'), (mqtt_cfg._PREFIX_RE, 'popt/md1abc'),
                 (mqtt_cfg._CLIENT_ID_RE, 'popt_md1abc'), (mqtt_model._HOST_RE, 'broker.example'),
                 (mqtt_model._CLIENT_ID_RE, 'popt_md1abc'),
                 # RE-DOLLAR addendum (RE_MATCH_DOLLAR_R72): the GPIO pin of a command, the own discovery topic
                 (commands._PIN, '17'), (sent_store.OWN_TOPIC, 'homeassistant/sensor/popt_md1abc/port_rx/config'))
        for pattern, good in cases:
            with self.subTest(pattern=pattern.pattern):
                self.assertTrue(pattern.match(good))
                self.assertIsNone(pattern.match(good + '\n'))

    def test_publish_rule_refuses_the_name(self):
        published = []

        class Svc(service.MqttService):
            def __init__(self):     # only what publish_rule needs is faked below
                pass

        svc = Svc()
        svc.publish = lambda *a, **k: published.append(a) or True
        self.assertIs(svc.publish_rule('door\n', 'open'), False)
        self.assertIs(svc.publish_rule('door', 'open'), True)
        self.assertEqual(published, [('rule/door', 'open')])

    def test_own_topic_refuses_a_trailing_newline(self):
        topic = 'homeassistant/sensor/popt_md1abc/port_rx/config'
        self.assertTrue(sent_store.own_topic(topic))
        self.assertFalse(sent_store.own_topic(topic + '\n'))


if __name__ == '__main__':
    unittest.main()
