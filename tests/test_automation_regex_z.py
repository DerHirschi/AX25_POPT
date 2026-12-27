""" R73 (SECURITY WEB-67 via DEV-Web): the name patterns of the automation end on \\Z, not $.
In Python '$' also matches before a trailing '\\n', so 'door\\n' passed rules.validate_rule as a variable or
MQTT name. The store caught it (control characters), validate_rule alone did not. """
import unittest

from automation import rule_api, rules as R, rules_store as rs, sensors


def _rule(trigger=None, actions=None, rid='r'):
    return R.new_rule(rid, trigger or {'type': 'alarm', 'alarm': 'conn'},
                      actions or [{'type': 'var', 'name': 'door'}])


class TrailingNewline(unittest.TestCase):
    def test_var_and_mqtt_name(self):
        for kind in ('var', 'mqtt_publish'):
            self.assertEqual(R.validate_rule(_rule(actions=[{'type': kind, 'name': 'door'}]))[0], [], kind)
            errors = R.validate_rule(_rule(actions=[{'type': kind, 'name': 'door\n'}]))[0]
            self.assertTrue(errors, kind)

    def test_cli_trigger(self):
        self.assertEqual(R.validate_rule(_rule(trigger={'type': 'cli', 'command': 'lamp'}))[0], [])
        self.assertTrue(R.validate_rule(_rule(trigger={'type': 'cli', 'command': 'lamp\n'}))[0])

    def test_patterns(self):
        cases = ((R._VAR_NAME, 'door'), (R._HHMM, '12:30'), (rule_api._CLI_CMD, 'lamp'),
                 (rs._ID, 'night'), (sensors._MISSING_NAME, 'cpuTemp'))
        for pattern, good in cases:
            self.assertTrue(pattern.match(good), pattern.pattern)
            self.assertIsNone(pattern.match(good + '\n'), pattern.pattern)

    def test_store_id(self):
        self.assertFalse([e for e in rs.schema_errors(_rule(rid='night')) if e.startswith('id ')])
        self.assertTrue([e for e in rs.schema_errors(_rule(rid='night\n')) if e.startswith('id ')])


if __name__ == '__main__':
    unittest.main()
