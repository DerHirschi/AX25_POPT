"""
R73 RE-DOLLAR, core/security: port_allow _ENTRY_RE, engine _MQTT_ARG_RE, own_calls _BASE_RE end in \\Z.
port_allow and own_calls strip first (no change for a plain entry); engine._mqtt_arg took 'busy\\n' as a text value
of an MQTT audit.
"""
import unittest

from re_dollar_helper import check_patterns

CASES = (
    ('core.security.port_allow', '_ENTRY_RE', 'MD1ABC-3'),
    ('core.security.engine', '_MQTT_ARG_RE', 'busy'),
    ('core.security.own_calls', '_BASE_RE', 'MD1ABC'),
)


class Patterns(unittest.TestCase):
    def test_trailing_newline(self):
        check_patterns(self, CASES)


class Behaviour(unittest.TestCase):
    def test_mqtt_arg(self):
        from core.security import engine
        self.assertTrue(engine._mqtt_arg('busy'))
        self.assertFalse(engine._mqtt_arg('busy\n'))

    def test_own_calls_inner_newline(self):
        from core.security import own_calls
        self.assertEqual(own_calls.split_call(' md2saw-7 '), ('MD2SAW', 7))
        self.assertIsNone(own_calls.split_call('MD2\n-7'))

    def test_port_allow_still_strips(self):
        from core.security import port_allow
        self.assertEqual(port_allow.norm_entry('md7abc-03\n'), 'MD7ABC-3')     # strip() first, as before


if __name__ == '__main__':
    unittest.main()
